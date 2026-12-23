"""Local single-origin preview, isolated from any configured deployment database."""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIST = ROOT.parent / "client" / "dist"
if not (DIST / "index.html").is_file():
    raise SystemExit("Build the frontend first: npm run build --prefix client")

os.environ.update(
    ENV="development",
    DATABASE_URL="sqlite:///" + (ROOT / "preview.db").as_posix(),
    CLIENT_ORIGIN="http://127.0.0.1:8173",
    SEED_DEMO_ON_BOOT="1",
    ENABLE_WORKFLOWS="1",
    REDIS_URL="",
    PYTHON_DOTENV_DISABLED="1",
)
from fastapi import HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
import uvicorn
from app.main import app

app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
app.mount("/assets", StaticFiles(directory=DIST / "assets"))


@app.get("/{path:path}", include_in_schema=False)
def frontend(path: str):
    if path in ("manifest.json", "ishifi-logo.svg", "sw.js", "sw-advanced.js"):
        return FileResponse(DIST / path)
    if path.startswith(("api/", "graphql/")):
        raise HTTPException(404, "Unknown endpoint")
    return FileResponse(DIST / "index.html", headers={"Cache-Control": "no-cache"})


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8173)
