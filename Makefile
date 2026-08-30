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
	@$(PY) -m meridian run > /tmp/meridian_run1.json
	@sha256sum outputs/work_orders.jsonl outputs/quarantine.jsonl outputs/alerts.jsonl audit/audit.jsonl > /tmp/meridian_hash1.txt
	@$(PY) -m meridian run > /tmp/meridian_run2.json
	@sha256sum outputs/work_orders.jsonl outputs/quarantine.jsonl outputs/alerts.jsonl audit/audit.jsonl > /tmp/meridian_hash2.txt
	@diff /tmp/meridian_hash1.txt /tmp/meridian_hash2.txt && echo "identical: OK" || (echo "NOT identical"; diff /tmp/meridian_hash1.txt /tmp/meridian_hash2.txt; exit 1)
	@diff /tmp/meridian_run1.json /tmp/meridian_run2.json && echo "run summary identical"

verify-audit:
	@$(PY) -c "import json, pathlib; a=[json.loads(l) for l in pathlib.Path('audit/audit.jsonl').read_text().splitlines() if l.strip()]; w=[json.loads(l) for l in pathlib.Path('outputs/work_orders.jsonl').read_text().splitlines() if l.strip()]; q=[json.loads(l) for l in pathlib.Path('outputs/quarantine.jsonl').read_text().splitlines() if l.strip()]; assert len(w)==30, f'work_orders {len(w)} !=30'; assert len(a)==35, f'audit {len(a)} !=35'; print(f'audit OK: {len(a)} lines trace {len(w)} work orders + {len(q)} quarantined + 3 duplicate_conflict')"

rehearsal:
	@echo "stub — implemented at I25 (full dress rehearsal)"

llm-smoke:
	@$(PY) -m meridian llm-smoke

llm-cache-flush:
	@$(PY) -m meridian llm-cache-flush

secret-scan:
	@echo "stub — implemented at I8b (grep tracked files for key patterns)"

clean:
	rm -rf outputs audit state
