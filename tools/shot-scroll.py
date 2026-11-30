"""按滚动位置抓视口截图，用于逐段检查排版。"""
import base64
import json
import subprocess
import sys
import time

import requests
import websocket

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"


def main():
    url, out_prefix, width, height = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
    offsets = [int(x) for x in sys.argv[5].split(",")]
    port = 9334
    proc = subprocess.Popen(
        [CHROME, "--headless=new", "--disable-gpu", "--no-sandbox", "--no-first-run",
         "--hide-scrollbars", "--remote-debugging-port=%d" % port,
         "--user-data-dir=%s.profile" % out_prefix, "about:blank"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        ws_url = None
        for _ in range(80):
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
            print("ERROR: CDP 不可用")
            return 2
        ws = websocket.create_connection(ws_url, timeout=40)
        mid = [0]

        def call(m, p=None):
            mid[0] += 1
            ws.send(json.dumps({"id": mid[0], "method": m, "params": p or {}}))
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
        # 预热滚动，触发所有 reveal
        call("Runtime.evaluate", {"expression": "window.scrollTo(0,document.body.scrollHeight)"})
        time.sleep(1.5)

        for off in offsets:
            call("Runtime.evaluate", {"expression": "window.scrollTo(0,%d)" % off})
            time.sleep(0.9)
            res = call("Page.captureScreenshot", {"format": "png"})
            fp = "%s_%d.png" % (out_prefix, off)
            with open(fp, "wb") as f:
                f.write(base64.b64decode(res["data"]))
            print("OK", fp)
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
