#!/usr/bin/env python3
"""Zero-dependency headless Chrome/Edge UI audit and screenshot refresh tool.

Usage:
    python scripts/ui_check.py --audit
    python scripts/ui_check.py --audit --only 480x272,320x480
    python scripts/ui_check.py --refresh --only unloaded
    python scripts/ui_check.py --refresh
"""

import argparse
import base64
import http.server
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CHROME_CANDIDATES = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
)

AUDIT_CASES = (
    ("320x480_unloaded", "w=320&h=480&lanes=8&scenario=unloaded"),
    ("320x480_loaded_18pt", "w=320&h=480&lanes=8&scenario=loaded&pt=18"),
    ("320x480_error", "w=320&h=480&lanes=8&scenario=error"),
    ("320x480_detail_loaded_18pt", "w=320&h=480&lane=lane2&pt=18"),
    ("320x480_spoolman", "w=320&h=480&lane=lane2&spoolman=1"),
    ("320x480_edit", "w=320&h=480&lane=lane2&edit=1"),
    ("320x480_tools_lane", "w=320&h=480&settings=tools&tool=lane"),
    ("480x272_unloaded", "w=480&h=272&lanes=8&scenario=unloaded"),
    ("480x272_unloaded_18pt", "w=480&h=272&lanes=8&scenario=unloaded&pt=18"),
    ("480x272_loaded", "w=480&h=272&lanes=8&scenario=loaded"),
    ("480x272_loaded_18pt", "w=480&h=272&lanes=8&scenario=loaded&pt=18"),
    ("480x272_printing", "w=480&h=272&lanes=8&scenario=printing"),
    ("480x272_error", "w=480&h=272&lanes=8&scenario=error"),
    ("480x272_bypass", "w=480&h=272&lanes=8&scenario=bypass"),
    ("480x272_hybrid", "w=480&h=272&scenario=hybrid"),
    ("480x272_hybrid_16pt", "w=480&h=272&scenario=hybrid&pt=16"),
    ("480x272_settings_18pt", "w=480&h=272&settings=1&pt=18"),
    ("480x272_detail_loaded_18pt", "w=480&h=272&lane=lane2&pt=18"),
    ("480x272_detail_hybrid_mmu", "w=480&h=272&scenario=hybrid&lane=lane2"),
    ("480x272_spoolman", "w=480&h=272&lane=lane2&spoolman=1"),
    ("480x272_edit", "w=480&h=272&lane=lane2&edit=1"),
    ("480x272_tools_util", "w=480&h=272&settings=tools&tool=utilities"),
    ("480x320_unloaded_16pt", "w=480&h=320&lanes=8&scenario=unloaded&pt=16"),
    ("480x320_loaded_18pt", "w=480&h=320&lanes=8&scenario=loaded&pt=18"),
    ("480x480_unloaded", "w=480&h=480&lanes=8&scenario=unloaded"),
    ("480x800_unloaded", "w=480&h=800&lanes=8&scenario=unloaded"),
    ("800x480_unloaded", "w=800&h=480&lanes=8&scenario=unloaded"),
    ("800x480_loaded_18pt", "w=800&h=480&lanes=8&scenario=loaded&pt=18"),
    ("800x480_printing", "w=800&h=480&lanes=8&scenario=printing"),
    ("800x480_toolchanger", "w=800&h=480&scenario=toolchanger"),
    ("800x480_hybrid", "w=800&h=480&scenario=hybrid"),
    ("800x480_hybrid_18pt", "w=800&h=480&scenario=hybrid&pt=18"),
    ("800x480_multi_mmu", "w=800&h=480&scenario=multi_mmu"),
    ("800x480_mega", "w=800&h=480&scenario=mega"),
    ("800x480_mega_18pt", "w=800&h=480&scenario=mega&pt=18"),
    ("800x480_detail_18pt", "w=800&h=480&lane=lane2&pt=18"),
    ("800x480_spoolman_18pt", "w=800&h=480&lane=lane2&spoolman=1&pt=18"),
    ("800x480_edit_18pt", "w=800&h=480&lane=lane2&edit=1&pt=18"),
    ("800x480_tools_diag_18pt", "w=800&h=480&settings=tools&tool=diagnostics&pt=18"),
    ("1024x600_loaded", "w=1024&h=600&lanes=8&scenario=loaded"),
    ("1280x400_unloaded_18pt", "w=1280&h=400&lanes=8&scenario=unloaded&pt=18"),
)

# Canonical gallery shots referenced in README.md (all 39).
# Entries: (filename, query) or (filename, query, click_js, selector).
SCREENSHOT_MANIFEST = (
    ("overview-800x480-ams.png", "w=800&h=480&lanes=4&scenario=loaded"),
    ("overview-800x480-grid.png", "w=800&h=480&lanes=4&layout=grid&pt=16&scenario=loaded"),
    ("overview-800x480-zbolt.png", "w=800&h=480&lanes=8&theme=z-bolt&scenario=loaded"),
    ("printing-800x480.png", "w=800&h=480&lanes=8&scenario=printing"),
    ("overview-800x480-toolhead.png", "w=800&h=480&lanes=4&icon=toolhead&scenario=loaded"),
    ("high-contrast-800x480.png", "w=800&h=480&lanes=4&hc=1&scenario=loaded"),
    ("toolchanger-800x480.png", "w=800&h=480&scenario=toolchanger"),
    ("hybrid-800x480.png", "w=800&h=480&scenario=hybrid"),
    ("multi-mmu-800x480.png", "w=800&h=480&scenario=multi_mmu"),
    ("mega-18lane-800x480.png", "w=800&h=480&scenario=mega"),
    ("toolchanger-detail-800x480.png", "w=800&h=480&scenario=multi_mmu&lane=lane5"),
    ("pipe-builder.png", "w=800&h=480&builder=1&topo=mega", None, "#pipeBuilder"),
    ("overview-480x272.png", "w=480&h=272&lanes=8&scenario=loaded"),
    ("overview-480x320.png", "w=480&h=320&lanes=8&scenario=loaded"),
    ("overview-480x320-18pt.png", "w=480&h=320&lanes=8&scenario=loaded&pt=18"),
    ("overview-480x480.png", "w=480&h=480&lanes=4&scenario=loaded"),
    ("overview-1024x600.png", "w=1024&h=600&lanes=8&scenario=loaded"),
    ("overview-1024x600-grid.png", "w=1024&h=600&lanes=8&layout=grid&pt=18&scenario=loaded"),
    ("overview-1280x400.png", "w=1280&h=400&lanes=8&pt=18&scenario=loaded"),
    ("overview-480x800-portrait.png", "w=480&h=800&lanes=8&scenario=loaded"),
    ("unloaded-480x272.png", "w=480&h=272&lanes=8&scenario=unloaded"),
    ("enable-bypass-480x272.png", "w=480&h=272&lanes=8&scenario=unloaded", "document.getElementById('bypassBtn').click()", ".device-bezel"),
    ("bypass-480x272.png", "w=480&h=272&lanes=8&scenario=bypass"),
    ("return-afc-480x272.png", "w=480&h=272&lanes=8&scenario=bypass", "document.getElementById('bypassBtn').click()", ".device-bezel"),
    ("unload-480x272.png", "w=480&h=272&lanes=8&scenario=loaded"),
    ("confirm-unload-480x272.png", "w=480&h=272&lanes=8&scenario=loaded", "document.getElementById('quickActionBtn').click()", ".device-bezel"),
    ("lane-detail-800x480.png", "w=800&h=480&lane=lane2"),
    ("settings-800x480.png", "w=800&h=480&settings=display"),
    ("settings-filament-800x480.png", "w=800&h=480&settings=filament&smart=1"),
    ("settings-nozzle-800x480.png", "w=800&h=480&settings=nozzle&after_unload=standby"),
    ("diagnostics-800x480.png", "w=800&h=480&settings=tools&tool=diagnostics"),
    ("lane-control-800x480.png", "w=800&h=480&lanes=8&settings=tools&tool=lane"),
    ("error-800x480-light.png", "w=800&h=480&theme=material-light&scenario=error"),
    ("bypass-800x480.png", "w=800&h=480&lanes=8&scenario=bypass"),
    ("settings-320x480-narrow.png", "w=320&h=480&settings=display"),
    ("spoolman-800x480.png", "w=800&h=480&lane=lane2&spoolman=1"),
    ("new-spool-800x480.png", "w=800&h=480&lane=lane4&new_spool=1"),
    ("edit-800x480.png", "w=800&h=480&lane=lane2&edit=1"),
    ("color-800x480.png", "w=800&h=480&lane=lane2&edit=1&custom=color"),
)

AUDIT_JS = """(() => {
  const root = document.getElementById('afcRoot');
  const rr = root.getBoundingClientRect();
  const issues = [];

  if (root.scrollWidth > root.clientWidth + 1) {
    issues.push(`ROOT_X_OVERFLOW: ${root.scrollWidth} > ${root.clientWidth}`);
  }
  if (root.scrollHeight > root.clientHeight + 1) {
    issues.push(`ROOT_Y_OVERFLOW: ${root.scrollHeight} > ${root.clientHeight}`);
  }

  const header = root.querySelector('.afc-overview-header');
  if (header) {
    const hr = header.getBoundingClientRect();
    if (header.scrollWidth > header.clientWidth + 1) {
      issues.push(`HEADER_X_OVERFLOW: ${header.scrollWidth} > ${header.clientWidth}`);
    }
    if (hr.right > rr.right + 1.5) {
      issues.push(`HEADER_CLIP_RIGHT: ${hr.right.toFixed(1)} > ${rr.right.toFixed(1)}`);
    }
    const btns = Array.from(header.querySelectorAll('button')).filter(b => {
      const r = b.getBoundingClientRect();
      return r.width > 0 && r.height > 0;
    });
    const centers = [];
    for (const b of btns) {
      const r = b.getBoundingClientRect();
      centers.push({ id: b.id, cy: r.top + r.height / 2 });
      if (r.right > hr.right + 1.5) issues.push(`HEADER_BTN_CLIP_RIGHT(${b.id})`);
      if (r.left < hr.left - 1.5) issues.push(`HEADER_BTN_CLIP_LEFT(${b.id})`);
      if (r.bottom > hr.bottom + 1.5) issues.push(`HEADER_BTN_CLIP_BOTTOM(${b.id})`);
    }
    if (centers.length >= 2) {
      const cys = centers.map(c => c.cy);
      const spread = Math.max(...cys) - Math.min(...cys);
      if (spread > 2.5) {
        issues.push(`HEADER_BTN_Y_MISALIGN: spread=${spread.toFixed(1)}px`);
      }
    }
    for (let i = 0; i < btns.length; i++) {
      const a = btns[i].getBoundingClientRect();
      for (let j = i + 1; j < btns.length; j++) {
        const b = btns[j].getBoundingClientRect();
        const ox = Math.min(a.right, b.right) - Math.max(a.left, b.left);
        const oy = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
        if (ox > 0.5 && oy > 0.5) {
          issues.push(`HEADER_BTN_OVERLAP(${btns[i].id}, ${btns[j].id})`);
        }
      }
    }
    const st = header.querySelector('.afc-status-text');
    if (st && st.scrollWidth > st.clientWidth + 1) {
      issues.push(`STATUS_TEXT_CLIP: "${st.innerText.replace(/\\n/g, ' ')}"`);
    }
  }

  // Subpage/general button bounds, text clipping, and touch-target check.
  for (const el of root.querySelectorAll('button')) {
    const r = el.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) continue;
    const style = getComputedStyle(el);
    if (style.visibility === 'hidden' || style.display === 'none') continue;
    let p = el.parentElement, inScrollX = false;
    while (p && p !== root) {
      const ps = getComputedStyle(p);
      if (ps.overflowX === 'auto' || ps.overflowX === 'scroll') inScrollX = true;
      p = p.parentElement;
    }
    const lbl = (el.innerText || el.getAttribute('aria-label') || el.id || el.className).replace(/\\s+/g, ' ').trim().slice(0, 32);
    if (!inScrollX && r.right > rr.right + 2) issues.push(`BTN_CLIP_RIGHT(${lbl})`);
    if (!inScrollX && r.left < rr.left - 2) issues.push(`BTN_CLIP_LEFT(${lbl})`);
    if (el.scrollWidth > el.clientWidth + 2 && style.overflowX !== 'auto') {
      issues.push(`BTN_TEXT_CLIP(${lbl}): ${el.scrollWidth} > ${el.clientWidth}`);
    }
    if (r.width < 34 || r.height < 30) {
      issues.push(`SMALL_TOUCH(${lbl}): ${r.width.toFixed(0)}x${r.height.toFixed(0)}`);
    }
  }

  for (const card of root.querySelectorAll('.afc-lane-card')) {
    const cr = card.getBoundingClientRect();
    if (cr.width === 0 || cr.height === 0) continue;
    const label = (card.querySelector('.afc-lane-title')?.innerText || '').trim();
    if (cr.right > rr.right + 1.5) issues.push(`CARD_CLIP_RIGHT(${label})`);
    if (cr.bottom > rr.bottom + 1.5) issues.push(`CARD_CLIP_BOTTOM(${label})`);
    if (card.scrollWidth > card.clientWidth + 1) issues.push(`CARD_X_OVERFLOW(${label})`);
    if (card.scrollHeight > card.clientHeight + 1) issues.push(`CARD_Y_OVERFLOW(${label})`);
    const badge = card.querySelector('.afc-status-badge');
    if (badge) {
      const br = badge.getBoundingClientRect();
      if (br.right > cr.right + 1 || br.bottom > cr.bottom + 1) issues.push(`BADGE_CLIP(${label})`);
      if (badge.scrollWidth > badge.clientWidth + 1) issues.push(`BADGE_TEXT_CLIP(${label})`);
    }
    for (const cls of ['.afc-lane-title', '.afc-lane-material', '.afc-lane-weight', '.afc-lane-unit']) {
      const el = card.querySelector(cls);
      if (el && el.scrollWidth > el.clientWidth + 1.5) {
        issues.push(`TEXT_CLIP(${label} ${cls}): "${el.innerText}"`);
      }
    }
  }

  const fbar = root.querySelector('.afc-filter-bar, .afc-filter-row');
  if (fbar && fbar.getBoundingClientRect().bottom > rr.bottom + 1.5) {
    issues.push('FILTER_CLIP_BOTTOM');
  }
  const banner = root.querySelector('.afc-bypass-banner');
  if (banner && banner.scrollWidth > banner.clientWidth + 1) {
    issues.push('BYPASS_BANNER_X_OVERFLOW');
  }

  const bezel = document.querySelector('.device-bezel').getBoundingClientRect();
  return {
    issues,
    rootSize: `${Math.round(rr.width)}x${Math.round(rr.height)}`,
    bezel: { x: bezel.x + window.scrollX, y: bezel.y + window.scrollY, width: bezel.width, height: bezel.height },
  };
})()"""


def find_chrome(override=None):
    if override:
        return override
    for path in CHROME_CANDIDATES:
        if os.path.exists(path):
            return path
    for name in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge"):
        found = shutil.which(name)
        if found:
            return found
    raise FileNotFoundError("Chrome or Edge not found. Pass --chrome /path/to/browser.")


def find_free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=REPO, **kwargs)

    def log_message(self, format, *args):
        pass


class QuietServer(http.server.ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionResetError, BrokenPipeError)):
            return
        super().handle_error(request, client_address)


class WSClient:
    def __init__(self, ws_url):
        rest = ws_url[5:]
        hostport, path = rest.split("/", 1)
        host, port = hostport.split(":")
        self.sock = socket.create_connection((host, int(port)), timeout=15)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (
            f"GET /{path} HTTP/1.1\r\n"
            f"Host: {hostport}\r\n"
            f"Upgrade: websocket\r\n"
            f"Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            f"Sec-WebSocket-Version: 13\r\n\r\n"
        )
        self.sock.sendall(req.encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            buf += self.sock.recv(4096)
        self.buf = buf.split(b"\r\n\r\n", 1)[1]
        self.next_id = 1

    def _recv_exact(self, n):
        while len(self.buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise EOFError("WebSocket closed")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def send(self, method, params=None):
        cid = self.next_id
        self.next_id += 1
        payload = json.dumps({"id": cid, "method": method, "params": params or {}}).encode()
        mask = os.urandom(4)
        header = bytearray([0x81])
        length = len(payload)
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", length))
        header.extend(mask)
        self.sock.sendall(bytes(header) + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))
        while True:
            b1, b2 = self._recv_exact(2)
            opcode = b1 & 0x0F
            ln = b2 & 0x7F
            if ln == 126:
                ln = struct.unpack("!H", self._recv_exact(2))[0]
            elif ln == 127:
                ln = struct.unpack("!Q", self._recv_exact(8))[0]
            data = self._recv_exact(ln)
            if opcode == 0x8:
                raise EOFError("WebSocket close")
            if opcode == 0x9:
                continue
            msg = json.loads(data.decode())
            if msg.get("id") == cid:
                if "error" in msg:
                    raise RuntimeError(msg["error"])
                return msg.get("result", {})

    def close(self):
        self.sock.close()


def matches_only(name, filters):
    if not filters:
        return True
    lower = name.lower()
    return any(f in lower for f in filters)


def capture_rect(ws, rect, out_path):
    shot = ws.send(
        "Page.captureScreenshot",
        {
            "format": "png",
            "captureBeyondViewport": True,
            "clip": {
                "x": rect["x"],
                "y": rect["y"],
                "width": rect["width"],
                "height": rect["height"],
                "scale": 1,
            },
        },
    )
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "wb") as f:
        f.write(base64.b64decode(shot["data"]))


def element_rect(ws, selector):
    expr = (
        f"(() => {{ const el = document.querySelector({json.dumps(selector)}); "
        f"if (!el) return null; el.scrollIntoView({{block:'start'}}); "
        f"const r = el.getBoundingClientRect(); "
        f"return {{x: r.x + window.scrollX, y: r.y + window.scrollY, width: r.width, height: r.height}}; }})()"
    )
    res = ws.send("Runtime.evaluate", {"expression": expr, "returnByValue": True})
    rect = res["result"]["value"]
    if not rect:
        raise RuntimeError(f"Selector not found: {selector}")
    return rect


def wait_for_preview(ws, url, wait_s=0.35):
    ws.send("Page.navigate", {"url": url})
    time.sleep(wait_s)
    res = ws.send("Runtime.evaluate", {"expression": AUDIT_JS, "returnByValue": True})
    return res["result"]["value"]


def main():
    parser = argparse.ArgumentParser(description="Audit alignment/clipping and refresh simulator screenshots.")
    parser.add_argument("--audit", action="store_true", help="Run alignment and clipping checks.")
    parser.add_argument("--refresh", action="store_true", help="Refresh docs/screenshots PNGs from manifest.")
    parser.add_argument("--only", default="", help="Comma-separated substring filter for case/file names.")
    parser.add_argument("--save-dir", default="", help="Directory to save flagged audit PNGs (optional).")
    parser.add_argument("--chrome", default="", help="Path to Chrome/Edge executable.")
    parser.add_argument("--wait", type=float, default=0.35, help="Seconds to settle after each navigation.")
    args = parser.parse_args()

    if not args.audit and not args.refresh:
        args.audit = True

    filters = [f.strip().lower() for f in args.only.split(",") if f.strip()]
    chrome = find_chrome(args.chrome or None)

    httpd = QuietServer(("127.0.0.1", 0), QuietHandler)
    http_port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    cdp_port = find_free_port()

    exit_code = 0
    with tempfile.TemporaryDirectory() as tmp:
        proc = subprocess.Popen(
            [
                chrome,
                "--headless=new",
                "--disable-gpu",
                "--hide-scrollbars",
                f"--user-data-dir={tmp}",
                f"--remote-debugging-port={cdp_port}",
                "--window-size=1440,1600",
                "--force-device-scale-factor=1",
                "about:blank",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            ws_url = None
            for _ in range(50):
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{cdp_port}/json/list", timeout=1) as r:
                        tabs = json.loads(r.read().decode())
                    for tab in tabs:
                        if tab.get("type") == "page":
                            ws_url = tab["webSocketDebuggerUrl"]
                            break
                    if ws_url:
                        break
                except Exception:
                    time.sleep(0.1)
            if not ws_url:
                raise RuntimeError("Could not connect to headless browser CDP port")

            ws = WSClient(ws_url)
            ws.send("Page.enable")

            if args.audit:
                cases = [c for c in AUDIT_CASES if matches_only(c[0], filters)]
                flagged = 0
                for name, query in cases:
                    data = wait_for_preview(ws, f"http://127.0.0.1:{http_port}/preview/index.html?{query}", args.wait)
                    issues = data["issues"]
                    tag = "OK" if not issues else f"ISSUES({len(issues)})"
                    print(f"[{tag:10}] {name:28} root={data['rootSize']}")
                    for iss in issues:
                        print(f"             - {iss}")
                    if issues:
                        flagged += 1
                        if args.save_dir:
                            capture_rect(ws, data["bezel"], os.path.join(args.save_dir, f"{name}.png"))
                print(f"Audit: {len(cases) - flagged}/{len(cases)} passed, {flagged} flagged.")
                if flagged:
                    exit_code = 1

            if args.refresh:
                shots = [s for s in SCREENSHOT_MANIFEST if matches_only(s[0], filters)]
                for entry in shots:
                    filename, query = entry[0], entry[1]
                    click_js = entry[2] if len(entry) > 2 else None
                    selector = entry[3] if len(entry) > 3 and entry[3] else ".device-bezel"
                    wait_for_preview(ws, f"http://127.0.0.1:{http_port}/preview/index.html?{query}", args.wait)
                    if click_js:
                        ws.send("Runtime.evaluate", {"expression": click_js})
                        time.sleep(0.15)
                    rect = element_rect(ws, selector)
                    out_path = os.path.join(REPO, "docs", "screenshots", filename)
                    capture_rect(ws, rect, out_path)
                    print(f"[SAVED     ] docs/screenshots/{filename} ({int(round(rect['width']))}x{int(round(rect['height']))})")
                print(f"Refreshed {len(shots)} screenshot(s).")

            ws.close()
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
            httpd.shutdown()

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
