"""自动生成 4 张作品截图（真实交互后截图）。

用法：先启动服务，再 python docs/capture_screenshots.py
"""
import os
import subprocess
import time
import urllib.request

import websocket

URL = "http://127.0.0.1:18100/"
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
PORT = 9334
OUT = os.path.join(os.path.dirname(__file__), "..", "docs", "screenshots")


def cdp_http(path):
    with urllib.request.urlopen(f"http://127.0.0.1:{PORT}{path}", timeout=5) as r:
        return json.loads(r.read().decode())


import json


def main():
    os.makedirs(OUT, exist_ok=True)
    proc = subprocess.Popen(
        [EDGE, "--headless=new", "--disable-gpu", "--no-sandbox",
         f"--remote-debugging-port={PORT}", "--remote-allow-origins=*",
         "--user-data-dir=" + os.path.join(os.environ.get("TEMP", "/tmp"), "smartkb_shot"),
         "--window-size=1440,900", "about:blank"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        tabs = None
        for _ in range(30):
            try:
                tabs = cdp_http("/json/list")
                break
            except Exception:
                time.sleep(0.3)
        ws = websocket.create_connection(
            next(t["webSocketDebuggerUrl"] for t in tabs if t["type"] == "page"),
            timeout=30,
        )
        seq = [0]

        def cmd(method, params=None):
            seq[0] += 1
            mid = seq[0]
            ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
            while True:
                msg = json.loads(ws.recv())
                if msg.get("id") == mid:
                    return msg.get("result", {})

        def js(expr):
            r = cmd("Runtime.evaluate", {
                "expression": expr, "returnByValue": True, "awaitPromise": True,
            })
            return r.get("result", {}).get("value")

        def shot(name):
            r = cmd("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": False})
            data = base64.b64decode(r["data"])
            path = os.path.join(OUT, name)
            with open(path, "wb") as f:
                f.write(data)
            print(f"  saved {name} ({len(data)} bytes)")

        import base64
        cmd("Page.enable")
        cmd("Runtime.enable")
        cmd("Page.navigate", {"url": URL})
        time.sleep(2.5)

        # --- 1. 问答页：真实提问，等待答案流式完成 ---
        print("capture chat.png")
        js("document.getElementById('input').value='私有化部署需要什么配置？'")
        js("document.getElementById('sendBtn').click()")
        time.sleep(4)
        shot("chat.png")

        # --- 2. 知识库页 ---
        print("capture kb.png")
        js("document.querySelector('[data-page=\"kb\"]').click()")
        time.sleep(1.2)
        shot("kb.png")

        # --- 3. 检索调试页 ---
        print("capture debug.png")
        js("document.querySelector('[data-page=\"debug\"]').click()")
        time.sleep(1.0)
        js("document.getElementById('debugBtn').click()")
        time.sleep(1.2)
        shot("debug.png")

        # --- 4. 数据看板页 ---
        print("capture stats.png")
        js("document.querySelector('[data-page=\"stats\"]').click()")
        time.sleep(1.0)
        shot("stats.png")

        ws.close()
        print("done")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()


if __name__ == "__main__":
    main()
