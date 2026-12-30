"""Render the architecture diagrams: docs/architecture/source/*.html -> docs/architecture/diagrams/*.png.

    python docs/architecture/build_diagrams.py            # all of them
    python docs/architecture/build_diagrams.py 03 04      # only these

Edit the HTML, run this, and commit both. Needs Google Chrome or Microsoft Edge (used headless); nothing else.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
WIDTH_PX = 3400   # width of the finished images


def browser() -> str:
    for c in (shutil.which("chrome"), r"C:\Program Files\Google\Chrome\Application\chrome.exe",
              r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", shutil.which("google-chrome"),
              shutil.which("chromium")):
        if c and Path(c).exists():
            return c
    sys.exit("Chrome or Edge is needed to render the diagrams.")


def render(src: Path) -> str:
    size = re.search(r"body\{width:(\d+)px;height:(\d+)px", src.read_text("utf-8"))
    w, h = int(size.group(1)), int(size.group(2))
    out = HERE / "diagrams" / f"{src.stem}.png"
    with tempfile.TemporaryDirectory(prefix="nyaya_diagram_", ignore_cleanup_errors=True) as profile:
        subprocess.run([browser(), "--headless=new", "--disable-gpu", "--no-first-run", "--hide-scrollbars",
                        "--allow-file-access-from-files", f"--user-data-dir={profile}", f"--window-size={w},{h}",
                        f"--force-device-scale-factor={WIDTH_PX / w:.4f}", "--virtual-time-budget=3000",
                        f"--screenshot={out}", src.as_uri()], check=True, capture_output=True, timeout=90)
    return f"{out.name}: {out.stat().st_size // 1024} KB"


if __name__ == "__main__":
    (HERE / "diagrams").mkdir(exist_ok=True)
    pages = [p for p in sorted((HERE / "source").glob("*.html")) if not sys.argv[1:] or p.stem[:2] in sys.argv[1:]]
    with ThreadPoolExecutor(3) as pool:
        for line in pool.map(render, pages):
            print(line)
