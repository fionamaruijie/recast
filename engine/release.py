"""The project's own release gate. It applies the rule the project is about: do not publish what is not signed.

Prints what is missing. When nothing is, packs the current commit without its private history.
"""

import json
import re
import subprocess
import sys
from pathlib import Path

from engine.build_site import byline
from engine.cases import signoffs
from engine.config import DATA_DIR, DIST_DIR, ROOT

EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PRIVATE_NET = re.compile(r"\b(?:10|127|192\.168|172\.(?:1[6-9]|2\d|3[01])|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7]))(?:\.\d{1,3}){2,3}\b")
LOCAL_PATH = re.compile(r"/Users/[a-z]")
TEXT = {".py", ".sql", ".md", ".html", ".css", ".js", ".json", ".jsonl", ".csv", ".txt", ".yml", ".svg", ""}


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True, text=True).stdout


def private_traces(files: list[Path]) -> list[str]:
    """Addresses, internal network numbers and home folders that must never ship."""
    found = []
    for path in files:
        if path.suffix.lower() not in TEXT or not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="ignore").replace("127.0.0.1", "")
        for name, pattern in (("an email address", EMAIL), ("a private network address", PRIVATE_NET), ("a home folder", LOCAL_PATH)):
            if pattern.search(text):
                found.append(f"{path.relative_to(ROOT)} contains {name}")
    return found


def tracked() -> list[Path]:
    if (ROOT / ".git").exists():
        return [ROOT / name for name in git("ls-files", "--cached", "--others", "--exclude-standard").splitlines()]
    local = {".venv", "__pycache__", ".pytest_cache", "cache", "demo", "private", "release"}
    return [p for p in ROOT.rglob("*") if p.is_file() and not local & set(p.relative_to(ROOT).parts)]


def unsigned(signed: dict) -> list[str]:
    cases = [c["id"] for c in json.loads((DATA_DIR / "core_cases.json").read_text(encoding="utf-8"))["cases"]]
    return [item for item in [*cases, "labels"] if item not in signed]


def outdated(signoff: dict, signed: dict) -> list[str]:
    """Signatures that no longer fit what they were given for: a case, or an answer sheet edited after it was signed."""
    return [*signoff["outdated"], *(name for name in ("labels", "blind") if name in signed and not signoff[name])]


def blockers() -> list[str]:
    problems, signed = [], signoffs()
    if open_items := unsigned(signed):
        problems.append(f"Not signed yet: {', '.join(open_items)}. Run make sign CASE=name after doing the work.")
    if byline() is None:
        problems.append("No name on it. Add private/byline.json.")
    if git("status", "--porcelain"):
        problems.append("There are uncommitted changes.")
    site = json.loads((DIST_DIR / "site.json").read_text(encoding="utf-8"))
    if site["demo"]:
        problems.append("dist/ holds the demo. Run make all.")
    if stale := outdated(site["signoff"], signed):
        problems.append(f"Signed for data that has changed since: {', '.join(stale)}. Review and sign again.")
    if not site["byline"] or not site["signoff"]["complete"]:
        problems.append("dist/ was built before the signatures and the name were in place. Run make pages.")
    problems += private_traces(tracked())
    if subprocess.run([sys.executable, "-m", "pytest", "-q"], cwd=ROOT, capture_output=True).returncode:
        problems.append("The tests do not pass.")
    return problems


def main() -> None:
    problems = blockers()
    if problems:
        print("HOLD. Not ready to publish:")
        print("\n".join(f"  - {p}" for p in problems))
        sys.exit(1)
    target = ROOT / "release" / "recast.zip"
    target.parent.mkdir(exist_ok=True)
    git("archive", "--format=zip", "--prefix=recast/", f"--output={target}", "HEAD")
    print(f"RELEASE. {target.relative_to(ROOT)} holds this commit without its history. Publish that copy, not this folder.")


if __name__ == "__main__":
    main()
