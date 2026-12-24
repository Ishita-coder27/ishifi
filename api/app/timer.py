"""Authenticated delivery from Neon's scheduler. No credential for the vault."""
import base64
import gzip
import hashlib
import hmac
import io
import logging
import os
import subprocess
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from sqlalchemy import inspect
from sqlalchemy.schema import CreateIndex, CreateTable

from .database import Base, engine
from .workflows import tick

router = APIRouter()


def archive():
    """Consistent logical export of the app tables into a psql script."""
    buffer = io.BytesIO()
    tables = Base.metadata.sorted_tables
    with engine.connect().execution_options(isolation_level="REPEATABLE READ") as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        inspector = inspect(conn)
        if set(inspector.get_table_names(schema="public")) != {t.name for t in tables}:
            raise RuntimeError("Unexpected tables")
        with gzip.GzipFile(fileobj=buffer, mode="wb") as out:
            out.write(b"BEGIN;\nSET LOCAL search_path = public;\nSET LOCAL client_encoding = 'UTF8';\n")
            for t in tables:
                columns = [c["name"] for c in inspector.get_columns(t.name, schema="public")]
                if columns != list(t.columns.keys()):
                    raise RuntimeError("Unexpected columns")
                out.write((str(CreateTable(t).compile(conn)) + ";\n").encode())
                name = conn.dialect.identifier_preparer.format_table(t)
                out.write(f"COPY {name} FROM stdin;\n".encode())
                with conn.connection.driver_connection.cursor() as cursor:
                    with cursor.copy(f"COPY {name} TO STDOUT") as rows:
                        for block in rows:
                            out.write(block)
                            if buffer.tell() > 3900000:
                                raise ValueError("Backup too large")
                out.write(b"\\.\n")
                if t.autoincrement_column is not None:
                    out.write((f"SELECT setval(pg_get_serial_sequence('{name}', 'id'), "
                               f"coalesce(max(id),1), count(*)>0) FROM {name};\n").encode())
                for index in t.indexes:
                    out.write((str(CreateIndex(index).compile(conn)) + ";\n").encode())
            out.write(b"COMMIT;\n")
    encrypted = subprocess.run(
        ["openssl","cms","-encrypt","-binary","-outform","DER","-aes-256-gcm",
         "-recip",str(Path(__file__).with_name("recipient.pem")),
         "-keyopt","rsa_padding_mode:oaep","-keyopt","rsa_oaep_md:sha256"],
        input=buffer.getvalue(), capture_output=True, timeout=60, check=True,
    ).stdout
    if not 0 < len(encrypted) <= 4000000:
        raise ValueError("Archive size")
    return {"archive": base64.b64encode(encrypted).decode(),
            "digest": hashlib.sha256(encrypted).hexdigest(), "tables": len(tables)}


@router.post("/api/internal/scheduled-check", include_in_schema=False)
def scheduled(request: Request):
    key = os.getenv("TIMER_KEY")
    stamp = request.headers.get("x-timer-time", "")
    mode = request.headers.get("x-timer-mode", "")
    signature = request.headers.get("x-timer-signature", "")
    if (not key or mode not in ("archive", "reports") or len(stamp) != 10
            or not stamp.isascii() or not stamp.isdigit() or abs(time.time()-int(stamp)) > 300):
        raise HTTPException(403)
    expected = hmac.new(key.encode(), f"ishifi-v1:{stamp}:{mode}".encode(), "sha256").hexdigest()
    if not hmac.compare_digest(signature.encode(), expected.encode()):
        raise HTTPException(403)
    count, failures = tick(runner="timer")
    result = {"ok": True, "reports": count, "release": os.getenv("RENDER_GIT_COMMIT","local")[:8]}
    if mode == "archive":
        try:
            result.update(archive())
        except Exception as exc:
            logging.error("Archive failed (%s)", type(exc).__name__)
            raise HTTPException(503) from None
    if failures:
        logging.warning("Scheduled reports require retry")
    logging.info("Timer completed %s", mode)
    return result
