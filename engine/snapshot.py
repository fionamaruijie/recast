"""Render the archived study offline without replacing a local rebuild."""
import json
from shutil import copyfile
from engine.build_site import render_site
from engine.config import DATA_DIR, DIST_DIR, SITE_DIR


def restore():
    if (DIST_DIR / "site.json").exists():
        return
    render_site(json.loads((DATA_DIR / "site.json").read_text(encoding="utf-8")), DIST_DIR)
    (DIST_DIR / "share").mkdir(exist_ok=True)
    for name in ("link-card.png", "post-card.png", "Recast_Research_Note.pdf"):
        folder = DIST_DIR / "share" if name.endswith(".png") else DIST_DIR
        copyfile(SITE_DIR / "public" / name, folder / name)


if __name__ == "__main__":
    restore()
