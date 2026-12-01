"""FastAPI 路由（有 FastAPI 时使用，接口风格更规范）。"""
from __future__ import annotations

import json
import time
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import config, db, models, retriever, service

app = FastAPI(title="SmartKB API", version="1.1.0")


@app.on_event("startup")
def _startup() -> None:
    service.bootstrap()


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {"ok": True, "service": "SmartKB", "version": "1.1.0"}


@app.get("/api/models")
def get_models():
    """模型预设列表（不含密钥）。"""
    return {"items": models.list_presets()}


@app.post("/api/models/test")
async def test_model(req: Request):
    """真实连通性测试；API Key 只存在于本次请求内存。"""
    body = await req.json()
    return models.test_connection(
        api_key=body.get("api_key", ""),
        base_url=body.get("base_url", ""),
        model=body.get("model", ""),
    )


@app.get("/api/kbs")
def get_kbs():
    return {"items": db.list_kbs()}


@app.post("/api/kbs")
async def post_kb(req: Request):
    body = await req.json()
    return {"item": db.create_kb(body.get("name", "未命名知识库"), body.get("description", ""), body.get("icon", "📚"))}


@app.delete("/api/kbs/{kid}")
def del_kb(kid: int):
    retriever.invalidate(kid)
    return {"ok": db.delete_kb(kid)}


@app.get("/api/docs")
def get_all_docs():
    return {"items": db.list_docs()}


@app.get("/api/kbs/{kid}/docs")
def get_docs(kid: int):
    return {"items": db.list_docs(kid)}


@app.post("/api/kbs/{kid}/docs")
async def post_doc(kid: int, req: Request):
    body = await req.json()
    content = body.get("content", "")
    if not content.strip():
        return JSONResponse({"error": "文档内容不能为空"}, status_code=400)
    chunks = retriever.chunk_text(content)
    doc_id = db.add_document(kid, body.get("filename", "未命名文档.txt"), content, chunks)
    retriever.invalidate(kid)
    return {"ok": True, "doc_id": doc_id, "chunk_count": len(chunks)}


@app.delete("/api/docs/{doc_id}")
def del_doc(doc_id: int):
    retriever.invalidate()
    return {"ok": db.delete_document(doc_id)}


@app.post("/api/seed")
def seed():
    return {"ok": True, **service.seed_demo()}


@app.get("/api/stats")
def get_stats():
    return db.stats()


@app.post("/api/search")
async def search(req: Request):
    body = await req.json()
    kid = body.get("kb_id") or None
    chunks = db.all_chunks(kid)
    doc_ids = body.get("doc_ids") or None
    if doc_ids:
        wanted = set(int(i) for i in doc_ids)
        chunks = [c for c in chunks if c["doc_id"] in wanted]
    index = retriever.get_index(kid, chunks)
    return index.debug(body.get("query", ""), body.get("top_k", 5))


@app.get("/api/sessions")
def get_sessions():
    return {"items": db.list_sessions()}


@app.get("/api/sessions/{sid}/messages")
def get_messages(sid: int):
    return {"items": db.list_messages(sid)}


@app.delete("/api/sessions/{sid}")
def del_session(sid: int):
    return {"ok": db.delete_session(sid)}


@app.post("/api/chat")
async def chat(req: Request):
    body = await req.json()
    query = body.get("query", "").strip()
    if not query:
        return JSONResponse({"error": "问题不能为空"}, status_code=400)
    sid, stream = service.ask(
        body.get("kb_id") or None,
        query,
        body.get("session_id") or None,
        llm=body.get("llm") or None,
        doc_ids=body.get("doc_ids") or None,
    )

    def generate():
        yield f"event: meta\ndata: {json.dumps({'session_id': sid})}\n\n"
        for event in stream:
            yield event

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# 静态前端放在最后挂载
app.mount("/", StaticFiles(directory=str(config.WEB_DIR), html=True), name="web")
