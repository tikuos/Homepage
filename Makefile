# Build and check tiku-os.org.  AGENTS.md has the layout and the rules.
# The tools read TikuOS from the directory above this one, or TIKUOS_ROOT.

PY   := python3 -B
HOST ?= https://tiku-os.org

.PHONY: build check strict test facts outside serve live

# pages/ + templates/ + static/ + data/ -> _site/
build:
	$(PY) tools/build.py

# The checks; findings on the pages named in legacy.txt do not fail.
check: build
	$(PY) tools/check.py

# The checks, with the legacy pages held to them as well.
strict: build
	$(PY) tools/check.py --strict

# The checks' own tests.
test:
	$(PY) tools/test_checks.py

# Read data/ again from the TikuOS commit named in site.lock.
facts:
	$(PY) tools/sync_facts.py

# Fetch every link that leaves the site.
outside: build
	$(PY) tools/check.py --only outside --outside

# The built site on http://127.0.0.1:8000
serve: build
	cd _site && python3 -m http.server 8000 --bind 127.0.0.1

# Compare _site/ with what the host serves.
live: build
	$(PY) tools/live_compare.py _site $(HOST)
