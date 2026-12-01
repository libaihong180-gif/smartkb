#!/usr/bin/env python3
"""SmartKB 一键启动入口。

用法：
    python run.py

优先使用 FastAPI（需 pip install -r requirements.txt）；
未安装时自动降级到标准库服务器，功能完全一致，零依赖可跑。
"""
from __future__ import annotations

import socket
import sys
import webbrowser
from threading import Timer

from app import config


def pick_port(start: int, tries: int = 100) -> int:
    """自动探测可用端口，避免与本机 Nacos / 其他服务冲突。"""
    for port in range(start, start + tries):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise OSError(f"{start}~{start + tries - 1} 端口均不可用")

try:
    import fastapi  # noqa: F401
    import uvicorn  # noqa: F401

    HAS_FASTAPI = True
except ImportError:
    HAS_FASTAPI = False


def main() -> None:
    config.PORT = pick_port(config.PORT)
    mode = "FastAPI" if HAS_FASTAPI else "标准库（零依赖）"
    print("=" * 56)
    print("  SmartKB · 企业级 RAG 知识库问答系统")
    print(f"  运行模式：{mode}")
    print(f"  访问地址：http://127.0.0.1:{config.PORT}")
    print("=" * 56)

    if HAS_FASTAPI:
        import uvicorn

        Timer(1.0, lambda: webbrowser.open(f"http://127.0.0.1:{config.PORT}")).start()
        uvicorn.run("app.api:app", host=config.HOST, port=config.PORT, log_level="warning")
    else:
        from app.fallback_server import run

        Timer(1.0, lambda: webbrowser.open(f"http://127.0.0.1:{config.PORT}")).start()
        run()


if __name__ == "__main__":
    try:
        main()
    except OSError as e:
        print(f"\n启动失败：{e}")
        print(f"端口 {config.PORT} 可能被占用，换个端口：KB_PORT=9000 python run.py")
        sys.exit(1)
