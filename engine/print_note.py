"""Print the one-page note and take the two share pictures with a local Chrome. Reject anything stale or misshapen."""

from pathlib import Path
import re
import struct
import subprocess
import sys

from engine.config import DIST_DIR

PDF = "Recast_Research_Note.pdf"
PICTURES = {"card": ("link-card.png", 1200, 627), "post": ("post-card.png", 1080, 1350)}


def run_chrome(chrome: Path, page: Path, target: Path, *options: str) -> bytes:
    before = target.stat().st_mtime_ns if target.exists() else 0
    subprocess.run([str(chrome), "--headless", "--disable-gpu", "--disable-background-networking", "--disable-extensions",
                    "--hide-scrollbars", "--virtual-time-budget=4000", *options, page.as_uri()],
                   check=True, timeout=90, capture_output=True)
    if not target.is_file() or target.stat().st_mtime_ns <= before:
        sys.exit(f"Chrome did not write a new {target.name}.")
    return target.read_bytes()


def check_pdf(data: bytes) -> None:
    if (not data.startswith(b"%PDF-") or not data.rstrip().endswith(b"%%EOF")
            or len(re.findall(rb"/Type\s*/Page\b", data)) != 1
            or not re.search(rb"/MediaBox\s*\[\s*0\s+0\s+612\s+792\s*\]", data)):
        sys.exit("Expected one complete Letter page.")


def png_size(data: bytes) -> tuple[int, int]:
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        sys.exit("Expected a PNG file.")
    return struct.unpack(">II", data[16:24])


def main() -> None:
    chrome = Path(sys.argv[1])
    if not chrome.is_file():
        sys.exit("Chrome not found. Set CHROME to its executable, or use make build for the pages alone.")
    if not (DIST_DIR / "note.html").is_file():
        sys.exit("Run make build first.")
    data = run_chrome(chrome, DIST_DIR / "note.html", DIST_DIR / PDF, "--no-pdf-header-footer", f"--print-to-pdf={DIST_DIR / PDF}")
    check_pdf(data)
    print(f"[print] {PDF} · one Letter page · {len(data):,} bytes")
    (DIST_DIR / "share").mkdir(exist_ok=True)
    for page, (name, width, height) in PICTURES.items():
        target = DIST_DIR / "share" / name
        data = run_chrome(chrome, DIST_DIR / f"{page}.html", target, f"--window-size={width},{height}",
                          "--force-device-scale-factor=2", f"--screenshot={target}")
        if png_size(data) != (2 * width, 2 * height):
            sys.exit(f"{name} is {png_size(data)}, expected {(2 * width, 2 * height)}.")
        print(f"[print] share/{name} · {width} x {height} · {len(data):,} bytes")


if __name__ == "__main__":
    main()
