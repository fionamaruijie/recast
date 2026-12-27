"""The pages: built only from data, safe, linked, readable, and honest about what is not signed."""

import csv
from html import unescape
from html.parser import HTMLParser
import json
import re
import struct
from urllib.parse import unquote, urlparse

import pytest

from engine.build_site import build_payload, render_site
from engine.cases import signoffs
from engine.config import CACHE_DIR, DATA_DIR, DIST_DIR, ROOT, SITE_DIR
from engine.pages import ledger, note_path
from engine.print_note import check_pdf
from engine import rebuild
from engine.rebuild import FIXTURES
from engine.release import EMAIL, LOCAL_PATH, PRIVATE_NET, outdated, private_traces, tracked, unsigned

PAGES = ["index", "companies", "cases/index", "ai", "method", "note", "card", "post",
         *(f"cases/{c}" for c in ("bdx", "bax", "jnj", "bac", "gpn", "ge", "scope", "ntap", "adm", "edge"))]
POLICY = {"default-src 'none'", "style-src 'self'", "img-src 'self'", "font-src 'self'", "base-uri 'none'", "form-action 'none'"}


class Page(HTMLParser):
    """Collect what the tests need: visible text, links, ids, and anything a strict policy forbids."""

    def __init__(self, text: str):
        super().__init__()
        self.text, self.links, self.sources, self.ids, self.forbidden, self.tags, self.csp = [], [], [], set(), [], [], ""
        self.feed(text)
        self.visible = " ".join(" ".join(self.text).split())

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.tags.append(tag)
        if "id" in attrs:
            assert attrs["id"] not in self.ids, f"two elements share the id {attrs['id']}"
            self.ids.add(attrs["id"])
        if tag == "a":
            self.links.append(attrs.get("href", ""))
        if tag in ("script", "img", "link"):
            self.sources.append(attrs.get("src") or attrs.get("href"))
        if attrs.get("http-equiv") == "Content-Security-Policy":
            self.csp = attrs["content"]
        self.forbidden += [f"{tag} {k}" for k in attrs if k == "style" or k.startswith("on")]
        if tag in ("style", "iframe", "form", "object", "embed") or tag == "script" and not attrs.get("src"):
            self.forbidden.append(tag)
        for name in ("aria-label", "placeholder", "alt", "content") if tag != "meta" or attrs.get("name") == "description" else ():
            self.text.append(attrs.get(name) or "")

    def handle_data(self, data):
        self.text.append(data)


@pytest.fixture(scope="module")
def pages():
    return {name: Page((DIST_DIR / f"{name}.html").read_text(encoding="utf-8")) for name in PAGES}


def test_every_page_exists_and_nothing_stale_is_left(pages):
    built = {str(p.relative_to(DIST_DIR).with_suffix("")) for p in DIST_DIR.rglob("*.html")}
    assert built == set(PAGES)
    extra = {p.name for p in DIST_DIR.iterdir()} - {f"{p}.html" for p in PAGES}
    assert extra <= {"early_alerts.csv", "early_gaps.csv", "cases", "static", "share", "site.json", "review_queue.csv", "source_check.csv", "sec_feed_check.csv", "round4_brief.txt",
                     "round4_registration.json", "Recast_Research_Note.pdf"}
    assert {p.name for p in (DIST_DIR / "static").iterdir()} == {"app.js", "style.css", "icon.svg", "fonts"}


def test_pages_are_exactly_what_the_data_file_renders(site, tmp_path):
    render_site(site, tmp_path)
    for path in tmp_path.rglob("*"):
        if path.is_file():
            assert path.read_bytes() == (DIST_DIR / path.relative_to(tmp_path)).read_bytes(), path.name


def test_the_data_file_is_exactly_what_the_database_gives(full, site, monkeypatch):
    monkeypatch.setenv("SITE_URL", site["url"])
    if not (CACHE_DIR / "notes").exists():
        pytest.skip("needs the SEC pages in the local cache")
    assert json.loads(json.dumps(build_payload(full), default=str)) == site


def test_strict_policy_and_nothing_inline(pages):
    for name, page in pages.items():
        assert {p.strip() for p in page.csp.split(";")} == POLICY | (set() if name == "post" else {"script-src 'self'"}), name
        assert not page.forbidden, (name, page.forbidden[:3])
        assert page.tags.count("h1") == 1 and page.tags.count("main") == 1, name


def test_the_script_never_builds_html_or_calls_out():
    code = (SITE_DIR / "static" / "app.js").read_text(encoding="utf-8")
    for word in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function", "fetch(", "XMLHttpRequest", "http"):
        assert word not in code.replace("http://www.w3.org/2000/svg", "").replace('a[href^="https://"]', ""), word
    styles = (SITE_DIR / "static" / "style.css").read_text(encoding="utf-8")
    assert not re.findall(r"url\((?!\"?fonts/)", styles) and "@import" not in styles


def test_a_circle_is_part_of_the_figure_it_marks():
    """Circles were once measured and placed by the script, and the printed page moved out from under them."""
    code = (SITE_DIR / "static" / "app.js").read_text(encoding="utf-8")
    assert 'setAttribute("d"' not in code and "getTotalLength" not in code
    for name in ("index", "note", "card"):
        source = (DIST_DIR / f"{name}.html").read_text(encoding="utf-8")
        circled = re.findall(r'<span class="ring ring-[ab](?: off)?"[^>]*>([\d,.]+)<svg viewBox="0 0 64 28"[^>]*><path pathLength="1" d="[^"]+"/></svg></span>', source)
        assert len(circled) == source.count('class="ring ') and {"16,820", "19,372"} <= set(circled), name
        if name == "index":  # and the two that open the page are there before any script runs
            assert re.findall(r'class="ring ring-[ab]" data-ring="[a-z ]+">([\d,]+)', source) == ["16,820", "19,372"]


def test_every_link_lands_somewhere(pages, site):
    outside = set()
    for name, page in pages.items():
        here = (DIST_DIR / f"{name}.html").parent
        for link in [*page.links, *page.sources]:
            url = urlparse(link)
            if url.scheme:
                assert url.scheme == "https", link
                outside.add(url.netloc)
                continue
            target = (here / unquote(url.path)).resolve() if url.path else DIST_DIR / f"{name}.html"
            assert target.is_file(), (name, link)
            if url.fragment:
                other = pages[str(target.relative_to(DIST_DIR).with_suffix(""))]
                assert unquote(url.fragment) in other.ids, (name, link)
    own = {urlparse(url).netloc for _, url in site["byline"]["links"]} if site["byline"] else set()
    assert outside == {"www.sec.gov", "data.sec.gov", "www.marketplace.spglobal.com"} | own


def test_no_number_is_typed_into_a_template():
    """Amounts, rates and counts come from site.json. A digit in the copy itself has to be on this list, with a reason."""
    allowed = {
        "10-K", "8-K", "10-Q",              # names of forms
        "350", "380",                       # how long a fiscal year may be, also in reconcile.sql
        "$1", "$2", "0.05%", "40",          # tolerances and limits, checked against the code below
        "2018", "2019", "2020", "2021", "2022", "2023", "2024", "2025", "2026", "2027", "9", "30",  # years and days in prose
        "100", "0", "1", "2",               # GE at 100, a score before the first call, and the names of rounds
    }
    for path in sorted((SITE_DIR / "templates").glob("*.html")):
        source = re.sub(r"\{#.*?#\}|\{%.*?%\}|\{\{.*?\}\}", " ", path.read_text(encoding="utf-8"), flags=re.S)
        words = " ".join(re.sub(r"<(symbol|svg|head).*?</\1>|<[^>]+>", " ", source, flags=re.S).split())
        found = set(re.findall(r"\$?\d[\d,.]*(?:-[A-Z])?%?", words)) if path.name != "base.html" else set()
        assert {f.rstrip(".,") for f in found} <= allowed, (path.name, {f.rstrip(".,") for f in found} - allowed)


def test_words_that_stand_for_numbers_still_match_the_data(site):
    """"Four that should break", "Ten worked cases", "seven BD reports" and the like are spelled out in the copy."""
    assert "2_000_000" in (ROOT / "engine" / "anchor.py").read_text().replace("2000000", "2_000_000") and "0.0005" in (ROOT / "engine" / "anchor.py").read_text()
    assert [c["group"] for c in site["cases"]] == ["recast"] * 6 + ["trap"] * 4 and len(site["window"]["steps"]) == 7
    assert [a["passed"] for a in site["ai"]["example"]["answers"]] == [True, False, False, False, False, True]
    if site["demo"]:
        return
    assert [sum(c["status"] == "open" for c in site["cases"]), len(site["desk"]), len(site["watch"]["rows"])] == [2, 6, 4]
    assert not {e["ticker"] for e in site["exceptions"] if e["big"]} & {"FDS", "JLL", "CWAN"}  # the three added by choice
    assert [e["name"] for e in site["exceptions"] if e["big"] and e["lead_code"] == "other_change" and e["ticker"] == "C"] == ["Citigroup"]
    assert site["watch"]["due"] == "March 1, 2027"  # sixty days after December 31, 2026


def test_readme_numbers_match_the_data(site):
    if site["demo"]:
        pytest.skip("the demo holds a few companies")
    c, ai, w, text = site["counts"], site["ai"], site["watch"], " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
    for claim in (f"{c['big_issuers']} of {c['checked']}", f"{c['feed_same']} of the {c['big']}", f"{c['held']} of {c['pairs']}", f"{c['proven']} of {c['filings']}",
                  f"{site['read']['all']} figures", f"{w['right']} of {w['warned']}", f"{ai['fresh']}", f"{ai['studied']}", f"{ai['right_stopped']}",
                  f"median error is {c['median_gap']} points"):
        assert claim in text, claim
    assert not re.search(r"signed \d+ of|\d+ of 10 cases", text)  # the count lives in data/signoff.csv and changes with every signature


def test_copy_reads_like_a_person_wrote_it(pages):
    """House style. No dashes for drama, no code names, none of the words and turns that mark machine-made copy."""
    words = ("leverage", "robust", "seamless", "cutting-edge", "comprehensive", "delve", "empower", "holistic", "crucial", "pivotal", "landscape", "unlock",
             "not just", "isn't just", "more than just", "in today's", "at its core", "game-chang", "let's", "deep dive", "underscore")
    for name, page in pages.items():
        assert "—" not in page.visible or name.startswith("cases/"), name
        assert not re.findall(r"\b[A-Z]{3,}_[A-Z_]+\b", page.visible), name
        for word in words:
            assert word not in page.visible.lower(), (name, word)


def test_unsigned_work_says_so_on_every_page(pages, site):
    if site["signoff"]["complete"]:
        pytest.skip("every case is signed")
    said = f"Private draft. The author has signed {site['signoff']['done']} of {site['signoff']['total']} cases."
    for name, page in pages.items():
        assert said in page.visible or name in ("card", "post"), name
    for case in site["cases"]:
        assert ("Reviewed and signed by" in pages[f"cases/{case['id']}"].visible) == bool(case["signed_on"]), case["id"]


def test_pages_were_built_after_the_last_signature(site):
    signed = signoffs()
    assert site["signoff"]["done"] == str(sum(c["id"] in signed and signed[c["id"]]["seal"] == c["seal"] for c in site["cases"])), "run make pages after signing"
    assert (site["signoff"]["labels"], site["signoff"]["blind"]) == ("labels" in signed, "blind" in signed)


def test_pages_can_be_written_again_without_the_sec_files(full, site, tmp_path, monkeypatch):
    """Whoever signs a case may have the database and not the two gigabytes it came from."""
    if not (CACHE_DIR / "notes").exists():
        pytest.skip("the notes are not here")
    monkeypatch.setattr(rebuild, "DIST_DIR", tmp_path)
    monkeypatch.setattr("sys.argv", ["rebuild", "--pages"])
    monkeypatch.setenv("SITE_URL", site["url"])  # the address is given once, when the pages are made
    rebuild.main()
    assert (tmp_path / "site.json").read_bytes() == (DIST_DIR / "site.json").read_bytes()


def test_no_name_or_private_trace_in_anything_tracked():
    assert private_traces(tracked()) == []
    assert EMAIL.search("someone@" + "example.com") and PRIVATE_NET.search("http://192.168" + ".1.20:80") and LOCAL_PATH.search("/Users/" + "someone")


def test_release_stays_shut_until_the_author_signs():
    assert "bdx" in unsigned({}) and "labels" in unsigned({}) and len(unsigned({})) == 11
    everything = {item: "2027-01-04" for item in unsigned({})}
    assert unsigned(everything) == []
    sheet = lambda **ok: dict(outdated=["ge"], labels=False, blind=False) | ok
    assert outdated(sheet(), {}) == ["ge"] and outdated(sheet(), {"labels": {}}) == ["ge", "labels"] and outdated(sheet(labels=True), {"labels": {}}) == ["ge"]


def test_the_download_matches_the_page_and_its_own_arithmetic(site):
    with (DIST_DIR / "review_queue.csv").open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    count = lambda **want: sum(all(r[k] == v for k, v in want.items()) for r in rows)
    c = site["counts"]
    assert [len(rows), count(decision="HOLD"), count(decision="RELEASE"), count(at_least_one_point="yes")] == [int(c[k]) for k in ("held", "any_pairs", "released", "big")]
    signed = lambda text: float(text.replace("−", "-").replace("%", "").replace(",", ""))
    for row in rows:
        printed = float(row["revenue_in_report_usd"]) / float(row["prior_revenue_in_report_usd"]) - 1
        latest = float(row["latest_revenue_usd"]) / float(row["latest_prior_revenue_usd"]) - 1
        assert signed(row["growth_in_report"]) == pytest.approx(printed * 100, abs=0.0051) and signed(row["growth_from_latest_values"]) == pytest.approx(latest * 100, abs=0.0051)
        assert signed(row["gap_bps"]) == pytest.approx((latest - printed) * 1e4, abs=0.051) and (row["at_least_one_point"] == "yes") == (abs(latest - printed) >= 0.01)
        assert row["decision"] == "HOLD" or abs(latest - printed) <= 0.00005


def test_every_amount_behind_an_error_was_read_on_the_statement(site):
    if site["demo"]:
        pytest.skip("the demo holds a few companies")
    rows = ledger()
    main = [r for r in rows if r["used_in"] == "error"]
    assert (site["read"]["amounts"], site["read"]["filings"], site["read"]["all"]) == (str(len(main)), str(len({r["accession"] for r in main})), str(len(rows))) == ("150", "98", "264")
    have = {(r["accession"], r["usd"]) for r in main}
    for e in site["exceptions"]:
        if e["big"]:
            assert {(e["accn"]["latest"], e["usd"]["latest"]), (e["accn"]["paired"], e["usd"]["paired"]), (e["accn"]["paired"], e["usd"]["paired_prior"])} <= have, e["name"]
    looser = [r for r in rows if r["used_in"] == "looser test"]
    assert {(r["ticker"], r["fiscal_year_end"]) for r in looser} == {(g["ticker"], g["end"]) for g in site["method"]["missed"]} and len(looser) == 3 * 8


def test_the_two_reports_shown_for_an_error_hold_its_two_figures(site):
    """The circled figures are the ones the wrong rate divides, each in its own report."""
    for e in (e for e in site["exceptions"] if e["big"]):
        newer, older = e["reports"]["rows"]
        circled = [next(c["val"] for c in row["cells"] if c and c["ink"]) for row in (newer, older)]
        number = lambda text: float(text.replace(",", ""))
        assert circled == [e["last_val"], e["prior_last"]], e["name"]
        assert f"{(number(circled[0]) / number(circled[1]) - 1) * 100:+.1f}%".replace("-", "−") == e["latest"] or abs(number(circled[0])) < 3000, e["name"]
        assert newer["cells"][-1] is None and older["cells"][0] is None  # the same staircase every time


def test_the_window_ends_where_the_opening_starts(site):
    last = site["window"]["steps"][-1]
    at = site["window"]["years"].index("2024")
    assert (last["growth"][at]["rate"], last["growth"][at]["older"], last["growth"][at]["newer"]) == (site["opening"]["latest"], "a", "b")
    assert (last["held"][at]["val"], last["held"][at - 1]["val"]) == (site["opening"]["now"], site["opening"]["prior"]) == ("16,820", "19,372")
    assert [s["torn"] is not None for s in site["window"]["steps"]] == [False, False, True, False, False, False, True]


def test_the_watch_list_is_a_dated_forecast_with_its_record(site, pages):
    if site["demo"]:
        pytest.skip("the demo holds a few companies")
    w = site["watch"]
    assert [r["ticker"] for r in w["rows"]] == ["HON", "APTV", "IFF", "HIG"] and {r["breaks"] for r in w["rows"]} == {w["year"]} == {"2024"}
    assert (w["warned"], w["right"], w["missed"], w["days"]) == ("31", "31", "19", "110")
    assert [sum(r["result"] == k for r in w["record"]) for k in ("right", "unproven", "open")] == [31, 1, 4]
    assert "should break" in pages["index"].visible and "The warning is not complete" in pages["index"].visible
    for row in w["rows"]:
        number = lambda text: int(text.replace(",", ""))
        assert sum(number(b["val"]) for b in row["bars"]["blocks"]) == number(row["total"]) == number(row["nine"]) + number(row["off_by"])


def test_every_number_in_a_table_is_in_the_data_file(pages, site):
    """A cell that Python did not write would be a number nobody can trace."""
    known = set()

    def collect(value):
        if isinstance(value, dict):
            list(map(collect, value.values()))
        elif isinstance(value, list):
            list(map(collect, value))
        else:
            known.add(str(value))

    collect(site)
    for name in PAGES:
        source = (DIST_DIR / f"{name}.html").read_text(encoding="utf-8")
        for cell in re.findall(r"<td[^>]*>(.*?)</td>", source, flags=re.S):
            text = " ".join(unescape(re.sub(r'<span class="sr">.*?</span>|<[^>]+>', "", cell, flags=re.S)).split())
            if re.search(r"\d", text) and "filed" not in text:
                assert text in known, (name, text)


def test_a_mixed_number_wears_the_colors_of_its_two_versions(site):
    """The two inks of a broken growth rate are the inks of the two cells it divides."""
    source = (DIST_DIR / "companies.html").read_text(encoding="utf-8")
    for company in site["companies"]:
        if not company["stairs"]:
            continue
        block = source.split(f'id="{company["ticker"]}"')[1].split("</section>")[0]
        latest = [cell["ink"] for cell in company["stairs"]["latest"]]
        wanted = [(latest[i - 1], latest[i]) for i, g in enumerate(company["stairs"]["growth"]) if g and g["state"] == "broken"]
        shown = re.findall(r'data-state="broken"><span class="mixed( from-\w)?( to-\w)?"', block)
        assert [(a[-1:] or "a", b[-1:] or "b") for a, b in shown] == wanted, company["ticker"]
        assert all(a != b for a, b in wanted), company["ticker"]


def test_no_company_is_called_clean_while_a_filing_is_left_out(site, demo):
    for payload in (site, build_payload(demo, cache=FIXTURES, signed={})):
        partial = [c["ticker"] for c in payload["companies"] if c["status"] == "partial"]
        assert partial
        for c in payload["companies"]:
            if c["status"] in ("clean", "rewritten"):
                assert all(f["proven"] for f in c["stairs"]["filings"]), c["ticker"]


def test_companies_the_main_count_misses_are_named(site, pages):
    if site["demo"]:
        pytest.skip("the demo holds a few companies")
    by_ticker = {c["ticker"]: c for c in site["companies"]}
    for g in site["method"]["missed"]:
        assert by_ticker[g["ticker"]]["status"] == "partial" and "A simpler test finds one" in by_ticker[g["ticker"]]["line"]
        assert g["name"] in pages["method"].visible
    only = [e for e in site["exceptions"] if e["big"] and e["other"]]
    assert [(e["ticker"], e["end"]) for e in only] == [("EQH", "2021-12-31")] and "8-K filed May 17, 2023" in only[0]["other"]


def test_the_cutoff_only_moves_small_mismatches(site):
    assert len({row[2] for row in site["method"]["cutoffs"]}) == 1
    assert [row for row in site["method"]["cutoffs"] if row[0] == "0.5"][0][1:] == [site["counts"]["any_pairs"], site["counts"]["big"]]


def test_what_the_sec_feed_returned_is_on_file_for_every_error(site):
    """All fifty were looked up on the live service, not inferred. The words on the page follow from the answer."""
    if site["demo"]:
        pytest.skip("the demo holds a few companies")
    kinds = {k: sorted(e["ticker"] for e in site["exceptions"] if e["big"] and e["feed"] == k) for k in ("same", "updated", "absent")}
    assert len(kinds["same"]) == 44 and kinds["updated"] == ["D", "GPN", "KMB", "ZBH"] and kinds["absent"] == ["DHR", "WDC"]
    with (DATA_DIR / "sec_feed_check.csv").open(encoding="utf-8") as fh:
        asked = {(r["ticker"], r["fiscal_year_end"]): (r["returned_usd"], r["returned_prior_usd"]) for r in csv.DictReader(fh)}
    big = [e for e in site["exceptions"] if e["big"]]
    assert set(asked) == {(e["ticker"], e["end"]) for e in big} and len(asked) == 50
    for e in big:
        answer = asked[e["ticker"], e["end"]]
        assert (answer == (e["usd"]["latest"], e["usd"]["latest_prior"])) == (e["feed"] == "same") and ("" in answer) == (e["feed"] == "absent"), e["name"]
        assert e["feed"] != "updated" or "8-K" in e["feed_text"]


def test_share_pictures_show_only_what_they_say(pages, site):
    shown = [e for e in site["exceptions"] if f"{e['name']} {e['year']}" in pages["post"].visible]
    assert len(shown) == 10 or site["demo"]
    for e in shown:
        assert e["feed"] == "same" and e["filing"].startswith("+") and e["latest"].startswith("−"), e["name"]
    assert "4.2%" in pages["card"].visible and "16,820" in pages["card"].visible and "19,372" in pages["card"].visible
    for name, width, height in (("link-card", 1200, 627), ("post-card", 1080, 1350)):
        head = (DIST_DIR / "share" / f"{name}.png").read_bytes()[:24]
        assert head[:8] == b"\x89PNG\r\n\x1a\n" and struct.unpack(">II", head[16:]) == (2 * width, 2 * height)


def test_the_pdf_is_one_letter_page():
    check_pdf((DIST_DIR / "Recast_Research_Note.pdf").read_bytes())
    with pytest.raises(SystemExit):
        check_pdf(b"%PDF-1.4 %%EOF")


def test_six_questions_do_not_give_the_answer_away(site):
    """Until the call, the reports are inert and blacked out, and all six have the same shape."""
    source = (DIST_DIR / "index.html").read_text(encoding="utf-8")
    cards = re.findall(r'<article class="q" data-answer="(\w+)".*?</article>', source, flags=re.S)
    assert cards == [q["answer"] for q in site["desk"]] and set(cards) == {"publish", "hold"} and source.count('<div class="q-end" inert>') == len(cards)
    styles = (SITE_DIR / "static" / "style.css").read_text(encoding="utf-8")
    assert ".q:not(.told) .q-call, .q:not(.told) .q-end .links-row, .q:not(.told) .ring svg { visibility: hidden; }" in styles


def test_demo_builds_offline_and_says_it_is_a_demo(demo, tmp_path):
    payload = build_payload(demo, cache=FIXTURES, signed={})
    assert payload["demo"] and render_site(payload, tmp_path) == len(PAGES)
    home = Page((tmp_path / "index.html").read_text(encoding="utf-8")).visible
    assert "Demo build with 18 companies" in home and "−13.2%" in home


def test_real_questions_come_from_the_filings():
    """Sentences are verbatim. Table figures are the filing's own, with its dashes written as 0. Read from the page itself."""
    if not (CACHE_DIR / "notes").exists():
        pytest.skip("needs the SEC pages in the local cache")
    strip = lambda page: unescape(re.sub(r"<[^>]+>", " ", page))
    plain = lambda text: re.sub(r"[^a-z0-9.%]+", "", unescape(text).lower())
    figures = lambda text: set(re.findall(r"\d[\d,.]*\d|\d", unescape(text))) - {"0"}
    for item in map(json.loads, (ROOT / "eval" / "items.jsonl").read_text(encoding="utf-8").splitlines()):
        if item["kind"] == "real":
            page = strip(note_path(item["excerpt_url"]).read_text(encoding="utf-8", errors="ignore"))
            tables = [line for line in item["excerpt"].splitlines() if " | " in line]
            words = [line for line in item["excerpt"].splitlines() if " | " not in line]
            wanted = set().union(*(figures(row) for t in tables for row in t.split(" | ")[1:])) if tables else set()
            assert all(plain(w) in plain(page) for w in words) and wanted <= figures(page), item["id"]
