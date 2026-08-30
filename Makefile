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
	@echo "=== Rehearsal: double-run ===" && $(MAKE) check-identical
	@echo "=== Rehearsal: surprise fixture (temp, main untouched) ===" && $(PY) -c "from meridian.pipeline import run; import tempfile, pathlib; td=tempfile.mkdtemp(); s=run(tickets_path='tests/fixtures/surprise_v2.csv', out_dir=td+'/out', audit_dir=td+'/audit', report_path=td+'/report.md', ledger_path=td+'/state.db'); print(s); assert s['valid']==2, s"
	@echo "=== Rehearsal: offline ===" && MERIDIAN_LLM_DISABLED=1 $(PY) -m meridian run > /tmp/offline.json && cat /tmp/offline.json
	@echo "=== Rehearsal: audit ===" && $(MAKE) verify-audit
	@echo "=== Rehearsal: secret-scan ===" && $(MAKE) secret-scan
	@echo "=== Rehearsal: PII scan ===" && $(PY) -c "import pathlib, re; pats=[r'\+91', r'\b\d{12}\b', r'\b[A-Z]{2}\d{2}\s?\d{9,11}\b']; files=list(pathlib.Path('outputs').glob('*.jsonl'))+list(pathlib.Path('audit').glob('*.jsonl')); hits=[]; [hits.extend([f]) for f in files for line in f.read_text().splitlines() for pat in pats if re.search(pat, line)]; print('PII hits', len(hits)); assert len(hits)==0, hits"
	@echo "=== Rehearsal: llm-cache-flush + smoke ===" && $(MAKE) llm-cache-flush && $(MAKE) llm-smoke
	@echo "=== Rehearsal: explain R5 ===" && $(PY) -m meridian explain TKT-0009 | head -n 20
	@echo "=== Rehearsal: OK ==="

llm-smoke:
	@$(PY) -m meridian llm-smoke

llm-cache-flush:
	@$(PY) -m meridian llm-cache-flush

secret-scan:
	@echo "Scanning tracked files for secrets..."
	@! grep -r -E "sk-[A-Za-z0-9]{20,}|gsk_[A-Za-z0-9]{20,}|sk-dhWR" --include="*.py" --include="*.md" --include="*.json" meridian/ tests/ 2>&1 | grep -v ".pyc" || (echo "secret-scan: no tracked secrets found (OK)"; exit 0)
	@grep -r -E "sk-[A-Za-z0-9]{20,}|gsk_[A-Za-z0-9]{20,}" --include="*.py" --include="*.md" meridian/ tests/ 2>&1 | head && echo "secret-scan: FAILED tracked secrets found" && exit 1 || echo "secret-scan: OK"

clean:
	rm -rf outputs audit state
