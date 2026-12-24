"""Second API process for the persistence integration test."""
import json
import sys
from pathlib import Path


def check():
    args = json.load(sys.stdin)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from app.main import app
    from app.workflows import tick
    from fastapi.testclient import TestClient

    with TestClient(app) as client:
        client.headers["Authorization"] = args["auth"]
        assert client.get("/api/users/me").json()["user"]["email"] == args["creds"]["email"]
        login = client.post("/api/auth/login", json=args["creds"])
        client.headers["Authorization"] = "Bearer " + login.json()["accessToken"]
        retry = client.post("/api/transactions", json=args["entry"], headers=args["headers"])
        assert retry.status_code == 409
        tx = client.get("/api/transactions").json()
        assert tx["total"] == 1 and tx["items"][0]["amount"] == args["entry"]["amount"]
        tick()
        risk = client.get("/api/risk").json()
        assert risk["plan"] == args["plan"]
        assert len(risk["flows"]) == 1 and len(risk["runs"]) == 1


if __name__ == "__main__":
    check()
