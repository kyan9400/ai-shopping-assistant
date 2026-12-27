"""Собирает автономную версию витрины и проверяет её без сети."""

import argparse
from pathlib import Path

from playwright.sync_api import sync_playwright
from web_check import verify

root = Path(__file__).resolve().parents[1]
src = root / "apps/web"
output = root / "docs/portfolio/demo.html"
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--build", action="store_true", help="Обновить автономный файл")
args = parser.parse_args()
html = (src / "index.html").read_text("utf8")
html = html.replace(
    '<link rel="stylesheet" href="style.css" />',
    "<style>" + (src / "style.css").read_text("utf8") + "</style>",
)
for name in ("ui.js", "app.js"):
    tag = f'<script defer src="{name}"></script>'
    html = html.replace(tag, "").replace(
        "</body>", "<script>" + (src / name).read_text("utf8") + "</script>\n</body>"
    )
html = "\n".join(line.rstrip() for line in html.splitlines() if line.strip()) + "\n"
if args.build:
    output.write_text(html, encoding="utf8", newline="\n")
if html != output.read_text("utf8"):
    raise SystemExit("Пересоберите демонстрацию с параметром --build.")
with sync_playwright() as pw:
    browser = pw.chromium.launch()
    for width in (1440, 390):
        verify(browser, width, output.as_uri(), offline=True)
    browser.close()
