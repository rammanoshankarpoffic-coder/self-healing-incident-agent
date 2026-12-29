import asyncio
import json
import subprocess
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

import pytest

from src.web.server import create_server

EDGE_PATH = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")


async def _cdp_session(ws_url: str, base_url: str) -> dict:
    import websockets

    async with websockets.connect(ws_url, max_size=4_000_000) as ws:
        msg_id = 0

        async def send(method: str, params: dict | None = None):
            nonlocal msg_id
            msg_id += 1
            cid = msg_id
            await ws.send(json.dumps({"id": cid, "method": method, "params": params or {}}))
            while True:
                raw = await asyncio.wait_for(ws.recv(), timeout=15)
                data = json.loads(raw)
                if data.get("id") == cid:
                    if "error" in data:
                        raise RuntimeError(data["error"])
                    return data.get("result", {})

        await send("Page.enable")
        await send("Runtime.enable")
        await send("Page.navigate", {"url": base_url})

        async def eval_js(expr: str):
            res = await send("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True})
            return res.get("result", {}).get("value")

        for _ in range(40):
            ready = await eval_js("document.readyState")
            has_content = await eval_js("document.getElementById('view-root') && document.getElementById('view-root').innerText.length > 40")
            if ready == "complete" and has_content:
                break
            await asyncio.sleep(0.25)

        title = await eval_js("document.title")
        overview_text = await eval_js("document.getElementById('view-root').innerText")

        # Navigate across views
        views = ["new", "active", "history", "reports", "evidence", "hypotheses", "graph", "health", "models"]
        visited = {}
        for v in views:
            await eval_js(f"document.querySelector('[data-view=\"{v}\"]').click()")
            await asyncio.sleep(0.35)
            txt = await eval_js("document.getElementById('view-root').innerText")
            visited[v] = len(txt or "")

        # Theme toggle
        t1 = await eval_js("document.documentElement.getAttribute('data-theme')")
        await eval_js("document.getElementById('theme-toggle').click()")
        t2 = await eval_js("document.documentElement.getAttribute('data-theme')")

        # Graph SVG check
        await eval_js("document.querySelector('[data-view=\"graph\"]').click()")
        await asyncio.sleep(0.3)
        svg_count = await eval_js("document.querySelectorAll('#view-root svg').length")

        # Mobile responsive sidebar toggle
        await send("Emulation.setDeviceMetricsOverride", {"width": 375, "height": 812, "deviceScaleFactor": 1, "mobile": True})
        await eval_js("document.getElementById('menu-toggle').click()")
        sidebar_open = await eval_js("document.getElementById('sidebar').classList.contains('open')")

        return {
            "title": title,
            "overview_len": len(overview_text or ""),
            "visited": visited,
            "theme_before": t1,
            "theme_after": t2,
            "svg_count": svg_count,
            "sidebar_open": sidebar_open,
        }


@pytest.mark.skipif(not EDGE_PATH.exists(), reason="Microsoft Edge not installed")
def test_real_headless_edge_ui_navigation():
    srv = create_server("127.0.0.1", 0)
    http_port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()

    dbg_port = 9229
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as user_dir:
        proc = subprocess.Popen(
            [
                str(EDGE_PATH),
                "--headless=new",
                "--disable-gpu",
                "--remote-allow-origins=*",
                f"--remote-debugging-port={dbg_port}",
                f"--user-data-dir={user_dir}",
                f"http://127.0.0.1:{http_port}/",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            ws_url = None
            for _ in range(30):
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{dbg_port}/json/list") as r:
                        targets = [tg for tg in json.loads(r.read().decode("utf-8")) if tg.get("type") == "page"]
                        if targets and targets[0].get("webSocketDebuggerUrl"):
                            ws_url = targets[0]["webSocketDebuggerUrl"]
                            break
                except Exception:
                    time.sleep(0.25)
            assert ws_url, "Failed to connect to headless Edge CDP"
            res = asyncio.run(_cdp_session(ws_url, f"http://127.0.0.1:{http_port}/"))
            assert "IncidentIQ" in res["title"]
            assert res["overview_len"] > 50
            assert all(length > 20 for length in res["visited"].values()), res["visited"]
            assert res["theme_before"] == "light" and res["theme_after"] == "dark"
            assert res["svg_count"] >= 1
            assert res["sidebar_open"] is True
        finally:
            proc.terminate()
            proc.wait(timeout=5)
            srv.shutdown()
            srv.server_close()
