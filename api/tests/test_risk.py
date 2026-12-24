import os
import subprocess
import secrets
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

temp = tempfile.TemporaryDirectory()
test_url = os.getenv("TEST_POSTGRES_URL")
if test_url:
    from urllib.parse import urlsplit
    parsed = urlsplit(test_url)
    if (parsed.scheme != "postgresql" or parsed.hostname != "127.0.0.1"
            or parsed.path != "/ishifi_test" or parsed.query):
        raise RuntimeError("Only use a fresh loopback ishifi_test database")
os.environ.update(
    DATABASE_URL=test_url or "sqlite:///" + (Path(temp.name) / "test.db").as_posix(),
    SEED_DEMO_ON_BOOT="0",
    ENABLE_WORKFLOWS="0",
    ENV="development",
    REDIS_URL="",
    JWT_ACCESS_SECRET=secrets.token_urlsafe(48),
    JWT_REFRESH_SECRET=secrets.token_urlsafe(48),
    PYTHON_DOTENV_DISABLED="1",
)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pyotp
from app.database import engine
from app.main import app
from app.ocr import extract_amount
from app.workflows import tick
from fastapi.testclient import TestClient

today = date.today()
day = today.isoformat()
p = {
    "as_of": day,
    "opening": 25000,
    "salary": 75000,
    "payday": 1,
    "daily": 500,
    "delay": 7,
    "cushion": 5000,
    "payments": [
        {"label": "rent", "day": 2, "amount": 15000},
        {"label": "SIP", "day": 5, "amount": 8000, "flexible": True},
    ],
}


class TestRisk(unittest.TestCase):
    def setUp(self):
        self.c = TestClient(app)
        self.creds = {
            "name": "Test",
            "email": self._testMethodName + "@example.com",
            "password": "localTest1234",
        }
        u = self.c.post("/api/auth/signup", json=self.creds)
        self.assertEqual(u.status_code, 201, u.text)
        self.auth(u.json())

    def auth(self, v):
        self.c.headers["Authorization"] = "Bearer " + v["accessToken"]

    def post(self, url, payload=None, **kwargs):
        r = self.c.post("/api/" + url, json=payload, **kwargs)
        self.assertTrue(r.is_success, (url, r.text))
        return r.json()

    def snapshot(self):
        return self.c.get("/api/risk").json()

    def upload(self, text, kind="statement", **kwargs):
        return self.post("risk/upload", data={"kind": kind, "text": text, **kwargs})

    def test_empty(self):
        self.assertIsNone(self.c.get("/api/analytics/score").json()["score"])
        self.assertIsNone(self.c.get("/api/tier3/financial-health").json()["overall_score"])
        self.assertEqual(self.c.get("/api/risk/alerts").json(), [])
        self.assertEqual(self.c.get("/api/risk").status_code, 200)

    def test_storage_and_demo(self):
        from app.seed_demo import run_seed

        health = self.c.get("/api/health").json()
        self.assertEqual(health["database"], "postgresql" if test_url else "sqlite")
        run_seed()
        self.auth(self.post("auth/login", {"email": "demo@aurum.app", "password": "demo1234"}))
        self.post("transactions", dict(type="expense", date=day, category="food",
                                       amount=18.20, note="preserved demo purchase"))
        run_seed()
        entries = self.c.get("/api/transactions", params={"search": "preserved demo purchase"})
        self.assertEqual(entries.json()["total"], 1)
        self.assertEqual(self.c.delete("/api/users/me").status_code, 403)
        self.assertEqual(self.c.get("/api/dashboard").status_code, 200)
        self.assertEqual(self.c.get("/api/risk").status_code, 200)

    def test_fresh_api_process(self):
        import json

        entry = dict(type="expense", date=day, category="food", amount=123.45)
        headers = {"Idempotency-Key": "restart-test"}
        self.post("transactions", entry, headers=headers)
        self.assertEqual(self.c.put("/api/risk/plan", json=p).status_code, 200)
        self.post("risk/flows", {"trigger": "daily", "tasks": ["refunds"], "name": "Check"})
        tick()
        engine.dispose()
        saved = self.snapshot()["plan"]
        self.assertEqual(saved["opening"], str(p["opening"]))
        # Share only the database and signing keys with a fresh application.
        subprocess.run(
            [sys.executable, "-B", str(Path(__file__).with_name("restart_probe.py"))],
            input=json.dumps(dict(creds=self.creds, entry=entry, headers=headers,
                                  auth=self.c.headers["Authorization"], plan=saved)),
            text=True, timeout=120, check=True,
        )
        self.assertEqual(self.post("auth/refresh")["user"]["email"], self.creds["email"])
        self.assertEqual(self.c.delete("/api/users/me").status_code, 200)
        self.assertEqual(self.c.get("/api/users/me").status_code, 401)

    def test_account_replacement(self):
        from app.database import SessionLocal
        from app.models import User
        from app.security import hash_password
        from sqlalchemy import select

        # Simulate a replacement database reusing the same ID and version.
        with SessionLocal() as db:
            user = db.scalar(select(User).where(User.email == self.creds["email"]))
            user.password_hash = hash_password("newTest1234")
            db.commit()
        self.assertEqual(self.c.get("/api/users/me").status_code, 401)
        self.assertEqual(self.c.post("/api/auth/refresh").status_code, 401)

    def test_finance(self):
        tx = [
            dict(type=t, date=day + "T12:00:00", category="other", amount=a)
            for t, a in [("income", 75000), ("expense", 60000)]
        ]
        self.assertEqual(self.post("users/me/import", {"transactions": tx})["imported"], 2)
        self.assertEqual(self.post("users/me/import", {"transactions": tx})["imported"], 0)
        self.post("goals", {"name": "Savings", "target": 90000})
        for cost, cycle in [(2343, "monthly"), (1499, "yearly")]:
            self.post(
                "subscriptions",
                {"name": "Demo", "amount": cost, "cycle": cycle, "nextRenewal": day + "T12:00:00"},
            )
        a = self.c.get("/api/tier3/full-analysis").json()["analysis"]
        self.assertEqual(next(iter(a["goal_predictions"].values()))["months_to_achievement"], 6)
        self.assertIn("29615", str(a["recommendations"]))
        self.assertEqual(
            a["financial_health"]["overall_score"],
            self.c.get("/api/analytics/score").json()["score"],
        )
        self.assertEqual(self.c.get("/api/dashboard").json()["monthSpent"], 60000)
        self.assertEqual(self.c.get("/api/analytics/daily").json()["days"][0]["income"], 75000)
        self.assertEqual(self.c.get("/api/analytics/heatmap").status_code, 200)
        self.assertEqual(self.c.get("/api/ai/full-analysis").status_code, 200)

    def test_mfa(self):
        setup = self.post("auth/2fa/setup")
        code = pyotp.TOTP(setup["secret"]).now()
        self.post("auth/2fa/enable", {"code": code})
        self.assertEqual(self.c.get("/api/users/me").status_code, 401)
        result = self.post("auth/login", self.creds)
        self.assertNotIn("accessToken", result)
        self.auth(self.post("auth/login", {**self.creds, "code": code}))
        self.assertEqual(self.c.get("/api/users/me").status_code, 200)
        recovery = {**self.creds, "code": setup["backup_codes"][0]}
        self.auth(self.post("auth/login", recovery))
        self.assertEqual(self.c.post("/api/auth/login", json=recovery).status_code, 401)

    def test_risk(self):
        r = self.post("risk/scenarios", p)
        self.assertEqual((r["first"], r["low"], r["end"], r["delayLimit"]), (5, -1500, 62000, 4))
        self.assertEqual(self.post("risk/scenarios", {**p, "defer": 4})["low"], 6500)
        self.assertEqual(self.post("risk/scenarios", {**p, "delay": 0})["low"], 62000)
        self.assertEqual(self.post("risk/scenarios", p)["simulation"], r["simulation"])
        self.assertEqual(self.c.put("/api/risk/plan", json=p).status_code, 200)
        self.assertEqual(self.c.get("/api/risk/cashflow").json()["low"], -1500)
        loan = {"label": "loan", "principal": 12000, "payment": 1000, "day": 1, "apr": 0}
        debt = self.post("risk/scenarios", {**p, "debts": [loan]})["debt"]
        self.assertEqual(debt["avalanche"]["months"], 12)

    def test_reconcile(self):
        raw = "Date,Description,Amount,Reference\n" + day + ",Book Shop,-1416,T1"
        self.upload(raw, opening="2000", closing="584")
        self.assertTrue(self.upload(raw, opening="2000", closing="584")["replayed"])
        a = self.snapshot()["lines"][0]
        receipt = "Book Shop\nSubtotal ₹1200\nGST ₹216\nTotal ₹1416\n" + day
        self.assertEqual(extract_amount(receipt), 1416)
        self.upload(receipt, "receipt")
        self.assertEqual(self.snapshot()["receipts"][0]["line"], a["id"])
        route = "risk/lines/" + str(a["id"])
        self.post(route, {"action": "create", "revision": a["revision"]})
        self.assertEqual(
            self.c.post("/api/" + route, json={"action": "create", "revision": 1}).status_code, 409
        )
        self.post("risk/refunds", {"purchase": a["id"], "promised": 1416, "due": day})
        for amount, left in [(500, 916), (916, 0)]:
            self.upload("Date,Description,Amount\n" + day + ",Book Shop refund," + str(amount))
            self.assertEqual(self.snapshot()["refunds"][0]["remaining"], left)
        self.assertEqual(self.snapshot()["refunds"][0]["status"], "Closed")
        other = self.post("auth/signup", {**self.creds, "email": "different@example.com"})
        self.auth(other)
        self.assertEqual(self.snapshot()["lines"], [])
        self.assertEqual(
            self.c.post("/api/" + route, json={"action": "unlink", "revision": 2}).status_code, 404
        )

    def test_automation(self):
        body = self.post(
            "risk/interpret",
            {"text": "every Friday check unusual transactions, cash flow and pending refunds"},
        )
        self.assertEqual(body["trigger"], "friday")
        self.assertIn("refunds", body["tasks"])
        f = self.post(
            "risk/flows", {"trigger": "daily", "tasks": self.snapshot()["tasks"], "name": "Check"}
        )
        self.assertEqual(tick(runner="independent")[1], 0)
        self.assertEqual(tick(), (0, 0))
        self.assertEqual([r["runner"] for r in self.snapshot()["runs"]], ["independent"])
        self.post("risk/flows/" + str(f["id"]) + "/run")
        self.assertEqual(len(self.snapshot()["runs"]), 2)
        self.assertTrue(all(r["state"] == "Pass" for r in self.post("risk/drill")))

    def test_balance_and_replay(self):
        text = f"Date,Description,Amount,Reference\n{day},Shop,-50,X99"
        batch = self.upload(text, opening=100, closing=85)
        line = self.snapshot()["lines"][0]
        route = "risk/lines/" + str(line["id"])
        self.assertEqual(
            self.c.post("/api/" + route, json={"action": "create", "revision": 1}).status_code, 409
        )
        self.post("risk/batches/" + str(batch["id"]), {"opening": 100, "closing": 50})
        self.post(route, {"action": "create", "revision": 1})
        self.assertTrue(self.upload(text)["replayed"])
        self.assertEqual(len(self.snapshot()["lines"]), 1)
        entry = dict(type="expense", date=day, category="food", amount=99)
        headers = {"Idempotency-Key": "my-test-id"}
        self.post("transactions", entry, headers=headers)
        self.assertEqual(
            self.c.post("/api/transactions", json=entry, headers=headers).status_code, 409
        )
        self.assertEqual(self.c.get("/api/users/me/stats").json()["txCount"], 2)

    def test_receipt_first_and_pdf(self):
        import io

        from reportlab.pdfgen.canvas import Canvas

        data = io.BytesIO()
        c = Canvas(data)
        for i, v in enumerate(["Book Shop", day, "Subtotal 1200", "Tax 216", "Total 1416"]):
            c.drawString(30, 700 - i * 20, v)
        c.save()
        self.post(
            "risk/upload",
            files={"file": ("bill.pdf", data.getvalue(), "application/pdf")},
            data={"kind": "receipt"},
        )
        self.assertIsNone(self.snapshot()["receipts"][0]["line"])
        self.upload(f"Date,Description,Debit,Credit\n{day},Book Shop,1416,")
        self.assertIsNotNone(self.snapshot()["receipts"][0]["line"])

    def test_months_and_alerts(self):
        from app.finance import month

        base = today.replace(day=1)
        tx = []
        for n in range(6, 0, -1):
            date_string = month(base, -n).isoformat()
            tx.extend(
                [
                    dict(date=date_string, type="income", amount=1000, category="salary"),
                    dict(
                        date=date_string, type="expense", amount=200, category="rent", note="Flat"
                    ),
                    dict(
                        date=date_string, type="expense", amount=100, category="food", note="Cafe"
                    ),
                ]
            )
        tx.extend([dict(date=day, type="expense", amount=40, category="food", note="Lunch")] * 2)
        self.post("users/me/import", {"transactions": tx})
        data = self.snapshot()
        self.assertEqual(data["history"]["salary"], 1000)
        self.assertEqual(data["history"]["payments"][0]["label"], "Flat")
        self.assertEqual(data["performance"]["mae"], 0)
        alert = next(
            a for a in self.c.get("/api/risk/alerts").json() if a["kind"] == "Possible duplicate"
        )
        self.post("risk/reviews/" + alert["key"] + "/expected")
        self.assertEqual(self.snapshot()["performance"]["dismissed"], 100)
        self.assertEqual(self.c.get("/api/ai/full-analysis").status_code, 200)
        self.assertEqual(self.c.get("/api/tier3/full-analysis").status_code, 200)

    def test_cash_safeguards(self):
        due = self.post(
            "risk/scenarios",
            {
                **p,
                "delay": 0,
                "confirmed": True,
                "as_of": "2024-01-30",
                "horizon": 60,
                "payments": [
                    {"amount": 100, "label": "Lease", "day": 1, "repeats": True, "paid": True}
                ],
            },
        )
        self.assertIsNone(due["spendable"])
        self.assertEqual(
            [
                row["date"]
                for row in due["days"]
                if any(e["name"] == "Lease" for e in row["events"])
            ],
            ["2024-02-29"],
        )
        self.assertEqual(self.post("risk/scenarios", {**p, "delay": 31})["end"], -13000)
        self.assertEqual(
            self.post("risk/scenarios", {**p, "delay": 0, "volatility": 0})["simulation"]["below"],
            0,
        )

    def test_amounts(self):
        self.assertEqual(
            self.c.post(
                "/api/transactions",
                json={"type": "income", "amount": 1.333, "date": day, "category": "salary"},
            ).status_code,
            422,
        )
        self.assertEqual(
            self.c.post(
                "/api/risk/upload",
                data={"kind": "statement", "text": "date,description,amount\n" + day + ",A,-1.005"},
            ).status_code,
            422,
        )
        self.assertEqual(self.snapshot()["lines"], [])


def tearDownModule():
    engine.dispose()
    temp.cleanup()
