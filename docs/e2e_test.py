"""端到端交互测试：通过 Edge DevTools Protocol 真实操作页面。

这是开发/验收脚本，不属于作品运行依赖。运行前需保证服务在 18100 端口。
用法：python docs/e2e_test.py
"""
import base64
import json
import os
import subprocess
import sys
import time
import urllib.request

import websocket

URL = "http://127.0.0.1:18100/"
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
PORT = 9333


def cdp_http(path):
    with urllib.request.urlopen(f"http://127.0.0.1:{PORT}{path}", timeout=5) as r:
        return json.loads(r.read().decode())


def main():
    proc = subprocess.Popen(
        [EDGE, "--headless=new", "--disable-gpu", "--no-sandbox",
         f"--remote-debugging-port={PORT}", "--remote-allow-origins=*",
         "--user-data-dir=" + os.path.join(os.environ.get("TEMP", "/tmp"), "smartkb_e2e"),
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
        if not tabs:
            raise RuntimeError("Edge CDP 未启动")
        ws_url = next(t["webSocketDebuggerUrl"] for t in tabs if t["type"] == "page")
        ws = websocket.create_connection(ws_url, timeout=20)
        seq = [0]

        def cmd(method, params=None, wait=True):
            seq[0] += 1
            mid = seq[0]
            ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
            if not wait:
                return None
            while True:
                msg = json.loads(ws.recv())
                if msg.get("id") == mid:
                    if "error" in msg:
                        raise RuntimeError(f"{method}: {msg['error']}")
                    return msg.get("result", {})

        def js(expr):
            r = cmd("Runtime.evaluate", {
                "expression": expr,
                "returnByValue": True,
                "awaitPromise": True,
            })
            if "exceptionDetails" in r:
                raise RuntimeError(str(r["exceptionDetails"]))
            return r.get("result", {}).get("value")

        cmd("Page.enable")
        cmd("Runtime.enable")
        cmd("Page.navigate", {"url": URL})
        time.sleep(2.5)

        results = []

        # 1. 健康检查 & 页面加载
        v = js("document.querySelectorAll('.nav-item').length")
        results.append(("导航项渲染", v == 4, f"{v} 项"))
        v = js("document.querySelectorAll('.sug').length")
        results.append(("推荐问题渲染", v == 4, f"{v} 个"))

        # 2. 模型配置弹窗
        js("document.getElementById('modelBtn').click()")
        time.sleep(0.3)
        v = js("document.getElementById('modalMask').classList.contains('show')")
        results.append(("模型配置弹窗打开", v is True, str(v)))
        v = js("document.querySelectorAll('#mProvider option').length")
        results.append(("模型预设数量", v == 5, f"{v} 个"))
        js("document.getElementById('mTest').click()")
        time.sleep(1.0)
        v = js("document.getElementById('mTestResult').textContent")
        results.append(("连通性测试反馈", "API Key" in str(v), str(v)[:50]))
        js("document.getElementById('modalClose').click()")
        time.sleep(0.2)

        # 3. 文档选择弹窗
        js("document.getElementById('filterEdit').click()")
        time.sleep(0.6)
        v = js("document.querySelectorAll('.doc-check').length")
        results.append(("文档选择列表", v == 4, f"{v} 篇"))
        js("document.querySelector('.doc-check input').click()")
        js("document.getElementById('mOk').click()")
        time.sleep(0.3)
        v = js("document.getElementById('filterValue').textContent")
        results.append(("文档过滤生效", "已选 1 篇" in str(v), str(v)))
        # 清空过滤
        js("document.getElementById('filterEdit').click()")
        time.sleep(0.3)
        js("document.getElementById('modalFoot').firstElementChild.click()")
        js("document.getElementById('mOk').click()")
        time.sleep(0.2)

        # 4. 问答流程（真实 SSE）
        js("document.getElementById('input').value = '私有化部署需要什么配置？'")
        js("document.getElementById('sendBtn').click()")
        time.sleep(3.0)
        v = js("document.querySelectorAll('.msg').length")
        results.append(("问答消息渲染", v >= 2, f"{v} 条消息"))
        v = js("document.querySelectorAll('.source-card').length")
        results.append(("引用来源面板", v >= 1, f"{v} 条来源"))
        v = js("document.querySelector('.msg.assistant .bubble').textContent.length")
        results.append(("答案内容生成", v > 50, f"{v} 字符"))
        v = js("document.querySelectorAll('.cite').length")
        results.append(("引用标记渲染", v >= 1, f"{v} 个标记"))

        # 5. 四个页面切换
        for i, (page, check) in enumerate([
            ("kb", ".kb-card"), ("debug", ".dbg-row"),
            ("stats", ".stat-card"), ("chat", "#messages"),
        ]):
            js(f"document.querySelector('[data-page=\"{page}\"]').click()")
            time.sleep(0.8)
            v = js(f"document.querySelectorAll('{check}').length")
            results.append((f"页面切换-{page}", v >= 1, f"{v} 个元素"))

        # 输出
        print("\n" + "=" * 60)
        print("SmartKB 端到端交互测试结果")
        print("=" * 60)
        passed = 0
        for name, ok, detail in results:
            flag = "✅" if ok else "❌"
            print(f"{flag} {name:<24} {detail}")
            passed += ok
        print("=" * 60)
        print(f"通过 {passed}/{len(results)}")
        ws.close()
        return 0 if passed == len(results) else 1
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()


if __name__ == "__main__":
    sys.exit(main())
