"""
CDP 截图工具：可靠地截取整页或指定视口，绕过 chrome --screenshot 的进程状态问题。
用法：python shot.py <url> <out.png> [width] [height] [full]
"""
import base64
import json
import subprocess
import sys
import time

import requests
import websocket

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"


def main():
    url = sys.argv[1]
    out = sys.argv[2]
    width = int(sys.argv[3]) if len(sys.argv) > 3 else 1440
    height = int(sys.argv[4]) if len(sys.argv) > 4 else 2400
    full = len(sys.argv) > 5 and sys.argv[5] == "full"
    port = 9333

    proc = subprocess.Popen(
        [CHROME, "--headless=new", "--disable-gpu", "--no-sandbox", "--no-first-run",
         "--hide-scrollbars", "--remote-debugging-port=%d" % port,
         "--user-data-dir=%s" % (out + ".profile"), "about:blank"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        ws_url = None
        for _ in range(60):
            try:
                tabs = requests.get("http://127.0.0.1:%d/json/list" % port, timeout=1).json()
                pages = [t for t in tabs if t.get("type") == "page"]
                if pages:
                    ws_url = pages[0]["webSocketDebuggerUrl"]
                    break
            except Exception:
                pass
            time.sleep(0.25)
        if not ws_url:
            print("ERROR: 无法连接 CDP")
            return 2

        ws = websocket.create_connection(ws_url, timeout=40)
        mid = [0]

        def call(method, params=None):
            mid[0] += 1
            ws.send(json.dumps({"id": mid[0], "method": method, "params": params or {}}))
            while True:
                msg = json.loads(ws.recv())
                if msg.get("id") == mid[0]:
                    if "error" in msg:
                        raise RuntimeError(msg["error"])
                    return msg.get("result", {})

        call("Page.enable")
        call("Emulation.setDeviceMetricsOverride",
             {"width": width, "height": height, "deviceScaleFactor": 1, "mobile": False})
        call("Page.navigate", {"url": url})
        time.sleep(3.5)
        # 触发滚动，让 IntersectionObserver 的 reveal 全部进入
        call("Runtime.evaluate", {"expression":
              "window.scrollTo(0, document.body.scrollHeight); 'ok'", "returnByValue": True})
        time.sleep(1.2)
        call("Runtime.evaluate", {"expression": "window.scrollTo(0,0); 'ok'", "returnByValue": True})
        time.sleep(0.8)

        params = {"format": "png"}
        if full:
            metrics = call("Page.getLayoutMetrics")
            ch = metrics["contentSize"]["height"]
            params["captureBeyondViewport"] = True
            params["clip"] = {"x": 0, "y": 0, "width": width, "height": min(ch, 20000), "scale": 1}
        res = call("Page.captureScreenshot", params)
        with open(out, "wb") as f:
            f.write(base64.b64decode(res["data"]))
        print("OK ->", out)
        ws.close()
        return 0
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()


if __name__ == "__main__":
    sys.exit(main())
