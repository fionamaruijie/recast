PYTHON ?= $(shell if [ -x .venv/bin/python ]; then echo .venv/bin/python; else echo python3; fi)
CHROME ?= /Applications/Google Chrome.app/Contents/MacOS/Google Chrome
export PYTHONDONTWRITEBYTECODE := 1
.PHONY: all build pages pdf test demo fetch recheck sign release

# Rebuild the database and the pages from the SEC cache, print, then test.
all: build
	$(MAKE) pdf
	$(MAKE) test

build:
	"$(PYTHON)" -m engine.rebuild

# After signing: write the pages again from facts.db, print, then test. Needs none of the SEC files.
pages:
	"$(PYTHON)" -m engine.rebuild --pages
	$(MAKE) pdf
	$(MAKE) test

pdf:
	"$(PYTHON)" -m engine.print_note "$(CHROME)"

test:
	"$(PYTHON)" -m pytest -q

# No cache and no network: 18 companies from trimmed filings, written to demo/ so dist/ is left alone.
demo:
	"$(PYTHON)" -m engine.rebuild --demo

# Fill the SEC cache. Set SEC_CONTACT first. The SEC asks automated readers to identify themselves.
fetch:
	"$(PYTHON)" -m engine.rebuild --fetch

# Read every quoted amount again on the live SEC site, nothing from the cache. Needs SEC_CONTACT too.
recheck:
	"$(PYTHON)" -m engine.recheck

# Sign one case after reading it on the SEC site: make sign CASE=bdx
sign:
	@"$(PYTHON)" -m engine.sign "$(CASE)"

# Refuses until every case is signed, the name is in place and the tests pass.
release:
	"$(PYTHON)" -m engine.release

.PHONY: bridge
bridge:
	"$(PYTHON)" -m engine.bridge

.PHONY: snapshot
snapshot:
	"$(PYTHON)" -m engine.snapshot
