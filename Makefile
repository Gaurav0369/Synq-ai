# Meridian FDE — one make verb per concern.
# Stdlib-only by design (DECISIONS.md D1): setup must succeed on a clean machine.

PY ?= python3

.PHONY: setup test run check-identical verify-audit rehearsal llm-smoke llm-cache-flush secret-scan clean

setup:
	@$(PY) --version
	@$(PY) -c "import sqlite3, json, csv, hashlib, zipfile, urllib.request; print('stdlib ok')"

test:
	@$(PY) -m unittest discover -s tests -v

run:
	@$(PY) -m meridian run

check-identical:
	@echo "stub — implemented at I18 (run twice, compare sha256 of outputs)"

verify-audit:
	@echo "stub — implemented at I23 (audit coverage check)"

rehearsal:
	@echo "stub — implemented at I25 (full dress rehearsal)"

llm-smoke:
	@echo "stub — implemented at I8b (one live cached LLM call)"

llm-cache-flush:
	@echo "stub — implemented at I8b (clear state/llm_cache.sqlite)"

secret-scan:
	@echo "stub — implemented at I8b (grep tracked files for key patterns)"

clean:
	rm -rf outputs audit state
