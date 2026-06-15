"""
FastAPI service for the Maintenance Wizard.
Endpoints: /auth/login, /query, /fleet, /alerts, /equipment/{tag}, /upload,
/feedback (engineer+), / (served UI), /ws/chat (streaming). Stateless hmac tokens; 4 roles.
"""
from __future__ import annotations
import base64, hashlib, hmac, io, json, time

from fastapi import FastAPI, Depends, HTTPException, UploadFile, File, Header, WebSocket
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel
import pandas as pd

import config
from src.engine import Engine, ensure_workspace
from src.ingest import map_columns

# ---------------- auth (stdlib hmac tokens; swap for JWT/bcrypt in prod) ----------------
ROLES = {"operator": 1, "engineer": 2, "supervisor": 3, "admin": 4}
_h = lambda p: hashlib.sha256(p.encode()).hexdigest()
USERS = {  # demo accounts (documented in README)
    "operator@plant.io":   (_h("operator123"),   "operator"),
    "engineer@plant.io":   (_h("engineer123"),   "engineer"),
    "supervisor@plant.io": (_h("supervisor123"), "supervisor"),
    "admin@plant.io":      (_h("admin123"),      "admin"),
}
SECRET = config.AUTH_SECRET.encode()


def make_token(sub, role, ttl=86400):
    payload = base64.urlsafe_b64encode(json.dumps(
        {"sub": sub, "role": role, "exp": int(time.time()) + ttl}).encode()).decode()
    sig = hmac.new(SECRET, payload.encode(), hashlib.sha256).hexdigest()[:32]
    return f"{payload}.{sig}"


def verify_token(token):
    try:
        payload, sig = token.split(".")
        if not hmac.compare_digest(hmac.new(SECRET, payload.encode(), hashlib.sha256).hexdigest()[:32], sig):
            return None
        data = json.loads(base64.urlsafe_b64decode(payload))
        return None if data["exp"] < time.time() else data
    except Exception:
        return None


def current_user(authorization: str = Header(None)):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "Not authenticated")
    data = verify_token(authorization[7:])
    if not data:
        raise HTTPException(401, "Invalid or expired token")
    return data


def require(min_role):
    def dep(user=Depends(current_user)):
        if ROLES.get(user["role"], 0) < ROLES[min_role]:
            raise HTTPException(403, f"Requires {min_role} role or higher")
        return user
    return dep


# ---------------- app ----------------
app = FastAPI(title="Maintenance Wizard", version="1.0")
ensure_workspace()                      # seed the writable workspace from demo data on first run
ENGINE = Engine()                       # analyses the live workspace
ENGINE.seed_files(origin="demo")        # register workspace files into the repository
SESSIONS: dict[str, dict] = {}          # thread_id -> multi-turn session (focus carry)


class Login(BaseModel):
    email: str; password: str

class Q(BaseModel):
    query: str; thread_id: str = "default"

class FB(BaseModel):
    text: str; tag: str | None = None; outcome: str | None = None


@app.post("/auth/login")
def login(b: Login):
    u = USERS.get(b.email)
    if not u or u[0] != _h(b.password):
        raise HTTPException(401, "Invalid credentials")
    return {"token": make_token(b.email, u[1]), "role": u[1], "email": b.email}


@app.post("/query")
def query(b: Q, user=Depends(current_user)):
    sess = SESSIONS.setdefault(b.thread_id, {})
    r = ENGINE.answer(b.query, sess)
    r.pop("session", None)
    return r


@app.get("/fleet")
def fleet(user=Depends(current_user)):
    return {"fleet": ENGINE.fleet()}


@app.get("/alerts")
def alerts(user=Depends(current_user)):
    return {"alerts": ENGINE.alerts()}


@app.get("/stats")
def stats(user=Depends(current_user)):
    return ENGINE.stats()


@app.get("/recommendations")
def recommendations(user=Depends(current_user)):
    return {"items": ENGINE.recommendations()}


@app.get("/audit")
def audit(user=Depends(current_user)):
    return ENGINE.audit()


@app.get("/equipment/{tag}")
def equipment(tag: str, user=Depends(current_user)):
    d = ENGINE.equipment_detail(tag)
    if not d:
        raise HTTPException(404, "Unknown equipment")
    return d


@app.post("/feedback")
def feedback(b: FB, user=Depends(require("engineer"))):
    ENGINE.feedback(b.tag, b.text, b.outcome)
    return {"ok": True, "logged_by": user["sub"]}


@app.post("/upload")
async def upload(file: UploadFile = File(...), user=Depends(current_user)):
    data = await file.read()
    res = ENGINE.ingest_upload(file.filename, data, uploader_email=user.get("sub"))
    res["column_mapping"] = res.get("mapping", {})
    res["rows"] = res.get("records")
    res["ok"] = "error" not in res
    return res


@app.post("/demo/clear")
def demo_clear(user=Depends(require("engineer"))):
    return ENGINE.clear_demo()


@app.post("/demo/restore")
def demo_restore(user=Depends(require("engineer"))):
    return ENGINE.restore_demo()


# ---------------- file repository ----------------
@app.get("/files")
def files(user=Depends(current_user)):
    return {"files": ENGINE.list_files()}


@app.get("/files/{fid}/preview")
def file_preview(fid: int, user=Depends(current_user)):
    p = ENGINE.file_preview(fid)
    if not p:
        raise HTTPException(404, "File not found")
    return p


@app.get("/files/{fid}/download")
def file_download(fid: int, user=Depends(current_user)):
    res = ENGINE.file_bytes(fid)
    if not res:
        raise HTTPException(404, "File not found")
    name, mime, data = res
    return Response(content=data, media_type=mime or "application/octet-stream",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.post("/files/{fid}/reingest")
def file_reingest(fid: int, user=Depends(require("engineer"))):
    row = ENGINE.reingest_file(fid)
    if not row:
        raise HTTPException(404, "File not found")
    return row


@app.delete("/files/{fid}")
def file_delete(fid: int, user=Depends(require("engineer"))):
    if not ENGINE.delete_file(fid):
        raise HTTPException(404, "File not found")
    return {"ok": True}


@app.websocket("/ws/chat")
async def ws_chat(ws: WebSocket):
    await ws.accept()
    try:
        while True:
            msg = json.loads(await ws.receive_text())
            sess = SESSIONS.setdefault(msg.get("thread_id", "default"), {})
            answer = ENGINE.answer(msg.get("query", ""), sess).get("answer", "")
            for line in answer.split("\n"):                # stream line-by-line
                await ws.send_text(json.dumps({"delta": line + "\n"}))
            await ws.send_text(json.dumps({"done": True}))
    except Exception:
        return


@app.get("/", response_class=HTMLResponse)
def index():
    return (config.BASE / "web" / "index.html").read_text(encoding="utf-8")
