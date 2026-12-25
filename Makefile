.PHONY: venv fmt lint type test unit deadcode licenses setup key install-skill

VENV=.venv
PY=$(VENV)/bin/python

# Exactly what uv.lock says, like CI. --locked fails on a lock that no longer
# matches pyproject.toml; run `uv lock` after changing dependencies.
venv:
	uv sync --locked

fmt:
	$(PY) -m ruff format

lint:
	$(PY) -m ruff check .

type:
	$(PY) -m mypy .

# Code nothing calls. Paths and threshold live in pyproject under
# [tool.vulture]; tests/ is deliberately not among them. To look below the
# threshold while hunting, say so: `$(PY) -m vulture --min-confidence 0`.
deadcode:
	$(PY) -m vulture

# Every installed package's licence against licenses-allowed.txt. Read from
# the packages' own metadata in .venv, so it needs no network and judges
# exactly what uv.lock installs.
licenses:
	$(PY) -m piplicenses --allow-only="$$(grep -v -e '^\#' -e '^$$' licenses-allowed.txt | paste -sd ';' -)"

unit:
	$(PY) -m pytest -q

test: unit

# Creates the storage and the first upload key; safe to run again.
setup:
	scripts/setup.sh

# A new upload key for this machine; revokes every earlier one.
key:
	scripts/new-upload-key.sh

# Claude Code on this machine finds the skill through a link to this checkout.
install-skill:
	mkdir -p $(HOME)/.claude/skills
	ln -s $(CURDIR)/skills/handoff $(HOME)/.claude/skills/handoff
