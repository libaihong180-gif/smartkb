"""零依赖降级服务器：无需 pip install 任何包即可完整体验。

用标准库 http.server 实现与 FastAPI 版完全一致的 API 契约，
方便在没有外网 / 没有安装依赖的机器上直接演示。
"""
from __future__ import annotations

import json
import mimetypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

from . import config, db, models, retriever, service


class Handler(BaseHTTPRequestHandler):
    server_version = "SmartKB/1.0"

    def log_message(self, fmt: str, *args) -> None:
        print(f"[{self.log_date_time_string()}] {fmt % args}")

    # ---------- 响应工具 ----------
    def _json(self, obj, status: int = 200) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _sse_start(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception:
            return {}

    def _static(self, path: str) -> None:
        rel = unquote(path).lstrip("/") or "index.html"
        fp = (config.WEB_DIR / rel).resolve()
        if not str(fp).startswith(str(config.WEB_DIR.resolve())) or not fp.is_file():
            fp = config.WEB_DIR / "index.html"
        ctype = mimetypes.guess_type(str(fp))[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript",):
            ctype += "; charset=utf-8"
        body = fp.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    # ---------- 路由 ----------
    def do_GET(self) -> None:
        p = urlparse(self.path)
        path, qs = p.path, p.query
        try:
            if path == "/api/health":
                return self._json({"ok": True, "service": "SmartKB", "version": "1.1.0"})
            if path == "/api/models":
                return self._json({"items": models.list_presets()})
            if path == "/api/kbs":
                return self._json({"items": db.list_kbs()})
            if path == "/api/docs":
                return self._json({"items": db.list_docs()})
            if path.startswith("/api/kbs/") and path.endswith("/docs"):
                kid = int(path.split("/")[3])
                return self._json({"items": db.list_docs(kid)})
            if path == "/api/stats":
                return self._json(db.stats())
            if path == "/api/sessions":
                return self._json({"items": db.list_sessions()})
            if path.startswith("/api/sessions/") and path.endswith("/messages"):
                sid = int(path.split("/")[3])
                return self._json({"items": db.list_messages(sid)})
            return self._static(path)
        except Exception as e:
            return self._json({"error": str(e)}, 500)

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        try:
            body = self._body()
            if path == "/api/kbs":
                return self._json({"item": db.create_kb(
                    body.get("name", "未命名知识库"),
                    body.get("description", ""),
                    body.get("icon", "📚"),
                )})
            if path.startswith("/api/kbs/") and path.endswith("/docs"):
                kid = int(path.split("/")[3])
                content = body.get("content", "")
                if not content.strip():
                    return self._json({"error": "文档内容不能为空"}, 400)
                chunks = retriever.chunk_text(content)
                doc_id = db.add_document(kid, body.get("filename", "未命名文档.txt"), content, chunks)
                retriever.invalidate(kid)
                return self._json({"ok": True, "doc_id": doc_id, "chunk_count": len(chunks)})
            if path == "/api/seed":
                return self._json({"ok": True, **service.seed_demo()})
            if path == "/api/models/test":
                return self._json(models.test_connection(
                    api_key=body.get("api_key", ""),
                    base_url=body.get("base_url", ""),
                    model=body.get("model", ""),
                ))
            if path == "/api/search":
                kid = body.get("kb_id") or None
                chunks = db.all_chunks(kid)
                doc_ids = body.get("doc_ids") or None
                if doc_ids:
                    wanted = set(int(i) for i in doc_ids)
                    chunks = [c for c in chunks if c["doc_id"] in wanted]
                index = retriever.get_index(kid, chunks)
                return self._json(index.debug(body.get("query", ""), body.get("top_k", 5)))
            if path == "/api/chat":
                query = body.get("query", "").strip()
                if not query:
                    return self._json({"error": "问题不能为空"}, 400)
                sid, stream = service.ask(
                    body.get("kb_id") or None,
                    query,
                    body.get("session_id") or None,
                    llm=body.get("llm") or None,
                    doc_ids=body.get("doc_ids") or None,
                )
                self._sse_start()
                self.wfile.write(
                    ('event: meta\ndata: ' + json.dumps({"session_id": sid}) + '\n\n').encode("utf-8")
                )
                self.wfile.flush()
                for event in stream:
                    self.wfile.write(event.encode("utf-8"))
                    self.wfile.flush()
                return
            return self._json({"error": "not found"}, 404)
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as e:
            return self._json({"error": str(e)}, 500)

    def do_DELETE(self) -> None:
        path = urlparse(self.path).path
        try:
            if path.startswith("/api/kbs/"):
                kid = int(path.split("/")[3])
                retriever.invalidate(kid)
                return self._json({"ok": db.delete_kb(kid)})
            if path.startswith("/api/docs/"):
                retriever.invalidate()
                return self._json({"ok": db.delete_document(int(path.split("/")[3]))})
            if path.startswith("/api/sessions/"):
                return self._json({"ok": db.delete_session(int(path.split("/")[3]))})
            return self._json({"error": "not found"}, 404)
        except Exception as e:
            return self._json({"error": str(e)}, 500)


def run() -> None:
    service.bootstrap()
    httpd = ThreadingHTTPServer((config.HOST, config.PORT), Handler)
    print(f"SmartKB 已启动（标准库模式）：http://127.0.0.1:{config.PORT}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
        httpd.shutdown()
