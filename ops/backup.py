"""Export a consistent snapshot, rehearse a restore and store only encrypted bytes."""
import hashlib
import os
from pathlib import Path
import subprocess
import time

import certifi
import psycopg
from psycopg import sql

HERE = Path(__file__).resolve().parent
IMAGE = "postgres:18"
SANDBOX = "ishifi-restore-check"
LIMIT = 25 * 1024 * 1024


def run(*args, data=None, env=None):
    # Do not expose SQL, data, hosts or connection details in public build logs.
    return subprocess.run(args, input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          env=env, check=True, timeout=240).stdout


def connect(secret):
    return psycopg.connect(os.environ.pop(secret), sslmode="verify-full",
                           sslrootcert=certifi.where(), channel_binding="require",
                           connect_timeout=15)


def export():
    with connect("BACKUP_DATABASE_URL") as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        snapshot = db.execute("SELECT pg_export_snapshot()").fetchone()[0]
        names = [r[0] for r in db.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename"
        )]
        if not {"users", "transactions", "risk_workflows", "workflow_runs"} <= set(names):
            raise ValueError("Missing application tables")
        counts = {}
        for name in names:
            query = sql.SQL("SELECT count(*) FROM public.{}").format(sql.Identifier(name))
            counts[query.as_string(db)] = db.execute(query).fetchone()[0]
        # The container only receives the read-only source connection.
        pg = dict(PGHOST=db.info.host, PGDATABASE=db.info.dbname, PGUSER=db.info.user,
                  PGPASSWORD=db.info.password, PGSSLMODE="verify-full",
                  PGSSLROOTCERT="/trusted.pem", PGCHANNELBINDING="require")
        flags = [arg for k in pg for arg in ("-e", k)]
        archive = run("docker", "run", "--rm", *flags, "-v", certifi.where()+":/trusted.pem:ro",
                      IMAGE, "pg_dump", "-Fc", "--no-acl", "--no-owner", "--schema=public",
                      "--snapshot", snapshot, env={"PATH":os.environ["PATH"], "HOME":os.environ["HOME"], **pg})
    if not archive.startswith(b"PGDMP") or len(archive) > LIMIT:
        raise ValueError("Archive size or format")
    return archive, counts


def rehearse(archive, counts):
    run("docker", "run", "--rm", "--network=none", "--name", SANDBOX,
        "-e", "POSTGRES_HOST_AUTH_METHOD=trust", "-d", IMAGE)
    try:
        for _ in range(60):
            try:
                run("docker", "exec", SANDBOX, "pg_isready", "-h", "127.0.0.1", "-U", "postgres")
                break
            except subprocess.CalledProcessError:
                time.sleep(1)
        else:
            raise TimeoutError()
        # The export can include CREATE SCHEMA public. Clean only the isolated
        # one-use database created above, which has no network access.
        run("docker", "exec", "-i", SANDBOX, "pg_restore", "--clean", "--if-exists",
            "--exit-on-error", "--no-owner",
            "--no-acl", "-U", "postgres", "-d", "postgres", data=archive)
        rows = run("docker", "exec", "-i", SANDBOX, "psql", "-XAtq", "-v", "ON_ERROR_STOP=1",
                   "-U", "postgres", data=(";\n".join(counts)+";\n").encode())
        if list(map(int, rows.splitlines())) != list(counts.values()):
            raise ValueError("Row counts differ")
    finally:
        run("docker", "stop", "-t", "3", SANDBOX)


def save(payload, table_count):
    if len(payload) > LIMIT:
        raise ValueError("Encrypted archive too large")
    digest = hashlib.sha256(payload).hexdigest()
    with connect("ARCHIVE_DATABASE_URL") as vault:
        row = vault.execute("""
            INSERT INTO daily_backups(slot,checksum,payload,table_count)
            VALUES (mod(floor(extract(epoch FROM now())/86400)::int,14),%s,%s,%s)
            ON CONFLICT(slot) DO UPDATE SET taken_at=now(), checksum=excluded.checksum,
                payload=excluded.payload, table_count=excluded.table_count
            RETURNING encode(sha256(payload),'hex')
        """, (digest, payload, table_count)).fetchone()
        if row != (digest,):
            raise ValueError("Storage verification failed")


if __name__ == "__main__":
    stage = "export"
    try:
        archive, counts = export()
        stage = "restore drill"
        rehearse(archive, counts)
        stage = "encryption"
        payload = run("openssl", "cms", "-encrypt", "-binary", "-outform", "DER",
                      "-aes-256-gcm", "-recip", str(HERE/"recipient.pem"),
                      "-keyopt", "rsa_padding_mode:oaep", "-keyopt", "rsa_oaep_md:sha256",
                      data=archive)
        stage = "archive storage"
        save(payload, len(counts))
        print(f"Restored and checked {len(counts)} tables. Encrypted backup stored and verified.")
    except Exception as exc:
        if isinstance(exc, subprocess.CalledProcessError):
            for label in ("already exists", "permission denied", "does not exist",
                          "could not connect", "unsupported version", "invalid input",
                          "No such container", "could not execute query", "unrecognized"):
                if label.encode() in (exc.stderr or b""):
                    print(f"Diagnostic: {label}")
        raise SystemExit(f"Backup failed during {stage} ({type(exc).__name__})") from None
