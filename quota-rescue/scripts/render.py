#!/usr/bin/env python3
"""render.py STATE.json receipt.html OUT_DIR -> 额度打捞小票.html, plus 额度打捞小票-<run id>.png when a headless browser exists."""
import json, sys, pathlib

st = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
tpl = pathlib.Path(sys.argv[2]).read_text(encoding="utf-8")
out = pathlib.Path(sys.argv[3]); out.mkdir(parents=True, exist_ok=True)
html = out / "额度打捞小票.html"
html.write_text(tpl.replace("/*QR_DATA*/{}", json.dumps(st, ensure_ascii=False).replace("</", "<\\/")), encoding="utf-8")
print("html:", html)
if st.get("runs"):
    png = out / ("额度打捞小票-" + st["runs"][-1]["id"] + ".png")
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = None
            for exe in (None, "/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser"):
                try:
                    browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"]) if exe else p.chromium.launch()
                    break
                except Exception:
                    continue
            if browser is None:
                raise RuntimeError("no headless browser found")
            probe = browser.new_page(viewport={"width": 430, "height": 900})
            probe.goto(html.resolve().as_uri())
            scale = max(1, min(2, 7800 / probe.evaluate("document.documentElement.scrollHeight")))   # chat apps refuse images taller than 8000 px
            page = browser.new_page(viewport={"width": 430, "height": 900}, device_scale_factor=scale)
            page.goto(html.resolve().as_uri())
            page.wait_for_timeout(1800)                 # fonts and the stamp animation
            page.screenshot(path=str(png), full_page=True)
            browser.close()
        print("png:", png)
    except Exception as e:                              # the picture is optional; the HTML is the receipt
        print("png skipped:", e)
