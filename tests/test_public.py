"""Protect the stable URLs used in profiles and the published report."""
from csv import DictReader
from html.parser import HTMLParser
from urllib.parse import urlsplit
from engine.config import ROOT, SITE_DIR

PUBLIC = SITE_DIR / "public"


class Links(HTMLParser):
    def handle_starttag(self, tag, attrs):
        for key, value in attrs:
            if key in ("href", "src") and value:
                url = urlsplit(value)
                if not url.scheme and not url.netloc and url.path:
                    target = (PUBLIC / url.path).resolve()
                    assert target.parent == PUBLIC and target.is_file(), value


def test_public_links():
    for path in PUBLIC.glob("*.html"):
        Links().feed(path.read_text(encoding="utf-8"))
    for name in ("index.html", "bdx.html", "cases.html", "ai.html", "method.html", "link-card.png"):
        assert (PUBLIC / name).is_file()


def test_report_matches_public_download():
    name = "Recast_Research_Note.pdf"
    assert (ROOT / "reports" / name).read_bytes() == (PUBLIC / name).read_bytes()


def test_published_queue():
    with (PUBLIC / "review_queue.csv").open(encoding="utf-8") as stream:
        rows = list(DictReader(stream))
    assert len(rows) == 98
    assert sum(r["decision"] == "HOLD" for r in rows) == 75
    assert sum(r["decision"] == "RELEASE" for r in rows) == 23
    assert sum(r["at_least_one_point"] == "yes" for r in rows) == 50
    assert all(r["decision"] == "HOLD" for r in rows if r["at_least_one_point"] == "yes")


def test_portfolio_rebuild(tmp_path, monkeypatch):
    from engine import portfolio
    from engine.config import DIST_DIR
    import json
    payload = json.loads((DIST_DIR / "site.json").read_text(encoding="utf-8"))
    if payload.get("byline") or payload["signoff"]["done"] != "0" or payload["demo"]:
        import pytest
        pytest.skip("the frozen public bundle represents the unsigned full study")
    monkeypatch.setattr(portfolio, "ROOT", tmp_path)
    output = portfolio.stage()
    assert {p.name: p.read_bytes() for p in PUBLIC.iterdir() if p.is_file()} == {
        p.name: p.read_bytes() for p in output.iterdir()
    }
