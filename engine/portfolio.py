"""Stage the static, explicitly unsigned portfolio demo separately from a signed release."""
import json
import re
import posixpath
from pathlib import Path
from tempfile import TemporaryDirectory
from engine.build_site import render_site
from engine.config import DIST_DIR, ROOT
from engine.release import private_traces

def stage(account="fionamaruijie"):
    if account and not re.fullmatch(r"[A-Za-z0-9-]+", account):
        raise ValueError("Expected a GitHub account name")
    site = json.loads((DIST_DIR / "site.json").read_text())
    if site["demo"] or site["signoff"]["done"] != "0" or site["byline"] or any(c["signed_by"] for c in site["cases"]):
        raise ValueError("Only the unsigned full study without personal data is supported")
    site.update(portfolio=True, url=f"https://{account.lower()}.github.io/recast" if account else "")
    out = ROOT / "release" / "portfolio"
    paths = "index.html companies.html method.html ai.html note.html cases/index.html early_alerts.csv early_gaps.csv review_queue.csv sec_feed_check.csv source_check.csv round4_brief.txt round4_registration.json static/app.js static/icon.svg static/style.css static/fonts/Mona-Sans.var.woff2 static/fonts/OFL.txt".split()
    paths.extend(f"cases/{c['id']}.html" for c in site["cases"])
    with TemporaryDirectory() as tmp:
        render_site(site, Path(tmp))
        data = {name:(Path(tmp)/name).read_bytes() for name in paths}
    for name in ["Recast_Research_Note.pdf","share/link-card.png","share/post-card.png"]:
        data[name]=(DIST_DIR/name).read_bytes()
    data[".nojekyll"]=b""
    for name, content in data.items():
        if name.endswith('.html'):
            assert content.count(b'Portfolio demo')==1 and b'Private draft' not in content and b'0 of 10 cases signed' in content
    names = {n: "cases.html" if n == "cases/index.html" else Path(n).name for n in data}
    if len(set(names.values())) != len(names):
        raise ValueError("Duplicate public filename")
    if out.exists() and any(p.name not in names.values() for p in out.iterdir()):
        raise ValueError("Unrelated files in staging folder")
    out.mkdir(parents=True, exist_ok=True)
    for name, content in data.items():
        if name.endswith(".html"):
            def local_link(match):
                path = posixpath.normpath(posixpath.join(posixpath.dirname(name), match[2]))
                return match[1] + "./" + names[path]
            html = content.decode().replace("recast/share/link-card.png", "recast/link-card.png")
            content = re.sub(r'(?<![-\w])((?:href|src)=")(\.[^"#]+)', local_link, html).encode()
        if name.endswith(".css"):
            content = content.replace(b"fonts/Mona-Sans", b"Mona-Sans")
        (out / names[name]).write_bytes(content)
    if private_traces(list(out.iterdir())):
        raise ValueError("Private data in staging folder")
    return out


if __name__ == "__main__":
    print(stage())
