# DECISIONS — Meridian FDE

One entry per architectural decision. Never overwrite; append.
Fields per AGENTS.md: Date · Decision · Context · Alternatives · Chosen · Why · Consequences · Future.

---

## D1 — Standard library only (2026-08-30)
- **Decision:** Python 3.13, standard library only. No pip installs, no frameworks, no Docker.
- **Context:** Challenge requires "one documented command on a clean machine" and bans shipping anything we cannot explain line by line. Host: Python 3.13.11, pytest not installed.
- **Alternatives considered:** FastAPI+Postgres (deploy risk, unneeded); LangChain/agent frameworks (nondeterminism, opacity); requests/SDKs (breaks the zero-install claim).
- **Chosen:** stdlib only — `json, csv, sqlite3, zipfile, urllib.request, argparse, hashlib, unittest`.
- **Why:** deployability is scored; every line explainable; nothing to install = nothing to break.
- **Consequences:** we hand-roll two small pieces (xlsx extractor, LLM client) — each stays tiny and tested.
- **Future:** ingest/pipeline/emit boundaries let a real deployment swap engines without touching rules.

## D2 — SQLite ledger + JSONL outputs (2026-08-30)
- **Decision:** `state/state.db` (SQLite) for the exactly-once ledger, approvals, and LLM cache; all outputs as JSONL text files matching the challenge spec.
- **Context:** "State survives between runs"; outputs are judged byte-level.
- **Alternatives considered:** re-deriving state by scanning outputs (fragile); a DB server (overkill).
- **Chosen:** as stated. **Why:** ACID, stdlib, survives restarts and terminals alike.
- **Consequences:** `state/` is git-ignored — a fresh machine starts empty, which is correct; deleting it resets exactly-once semantics.
- **Future:** split cache from ledger only if size ever forces it.

## D3 — unittest, not pytest (2026-08-30)
- **Decision:** stdlib `unittest`; table-driven rule tests + golden-file output tests.
- **Context:** pytest not installed on this machine; installing it would break D1.
- **Alternatives considered:** pip install pytest (breaks zero-install claim); hand-rolled runner (worse).
- **Chosen:** unittest. **Why:** same guarantees, zero dependencies.
- **Consequences:** slightly more boilerplate per test file.
- **Future:** migration is mechanical if constraints ever change.

## D4 — LLM at the edges, deterministic core (2026-08-30)
- **Decision:** the model is used only for (a) Hinglish note-classification residue, (b) comms body drafting/polish, (c) `ask` answer composition over retrieved context. Never for validation, dedup, eligibility, selection, or precedence.
- **Context:** Synq AI is an AI context-layer startup; the statement permits any LLM (free tiers: Groq, Google AI Studio; also OpenCode Zen); scoring rewards grounded answers but negatively marks hallucination; re-runs must be byte-identical; free tiers rate-limit.
- **Alternatives considered:** no LLM at all (safe but strategically wrong — weak `ask`, no AI surface); LLM-orchestrated agent (nondeterministic, uncitable, crash-prone under 429s, indefensible line-by-line).
- **Chosen:** as stated, behind a transport-injected client with disk cache and offline fallback.
- **Why:** identical outputs, citable rule_ids, honest defense, provider-agnostic by env config.
- **Consequences:** one more module (`llm.py`) + cache to explain; retrieval quality bounds answer quality — which is the intended pressure.
- **Future:** provider swap is `.env` config only; adapters: `chat_completions` (Groq/Google) and `responses` (OpenCode Zen).

## D5 — Documented precedence, never a silent guess (2026-08-30)
- **Decision:** workshop odometer > yard-check odometer (per email 22) · fleet_master rows *with* `vehicle_id` > orphan rows · ID'd-vs-ID'd conflicts → conflict log + deterministic tie-break (lowest `vehicle_id`, then row order).
- **Context:** same vehicle appears in multiple formats; facts genuinely conflict (RJ34GX8933 = 2017 vs 2018; CH67HY8613 odometer readings).
- **Alternatives considered:** latest-wins (a silent guess); LLM adjudication (uncitable).
- **Chosen:** as stated, published in `reports/entity_resolution.md`.
- **Why:** Part A explicitly demands documented precedence.
- **Consequences:** some "obvious" merges surface as flagged conflicts instead of quiet merges — intentional.
- **Future:** the precedence table is data; it can grow without code changes.

## D6 — PII masked at ingestion (2026-08-30)
- **Decision:** phones, Aadhaar, and driving-licence numbers become stable salted pseudonyms inside `ingest.py`; the salt is never written to any output, log, or repo file.
- **Context:** hard gate — any raw personal datum in an outbound action or evaluator-visible log caps the score at 50; roster, interview, and emails all contain planted PII.
- **Alternatives considered:** redact at output time (one missed path = catastrophe); never persist PII (breaks enrichment).
- **Chosen:** mask at the ingest boundary — downstream can never leak what it never saw.
- **Consequences:** pseudonyms must be *stable across runs* for byte-identical outputs, so the salt persists (env or `state/`, both outside git).
- **Future:** masking patterns are data; new PII shapes add one regex + one test.

## D7 — Duplicates: first record wins (2026-08-30)
- **Decision:** for repeated ticket IDs, keep the record with the lowest `created_at`, then file order; a conflicting payload under the same ID raises `DUPLICATE_CONFLICT` and is never reprocessed.
- **Context:** the queue contains sync-fault duplicates (TKT-0009/0020/0024 with "(sync copy)" notes).
- **Alternatives considered:** last-wins (order-dependent); field-level merge (opaque, hard to audit).
- **Chosen:** as stated. **Why:** exactly-once, deterministic, explainable in one sentence.
- **Consequences:** payload conflicts surface as alerts rather than being averaged away.
- **Future:** the policy is one function; changing it changes one test.

## D8 — LLM output caching & provider privacy (2026-08-30)
- **Decision:** every model response is cached on disk (`state/llm_cache.sqlite`) keyed by `sha256(model + params(temp=0,seed) + exact prompt bytes)`; audit records `llm_used, cache: hit|miss, model, prompt_sha`; no unmasked or PII-bearing context is ever sent to any provider; `make llm-cache-flush` clears the cache for live demos.
- **Context:** providers do not guarantee byte-identical completions even at temperature 0; "run twice → identical outputs" is therefore impossible with live calls; OpenCode Zen free-tier terms forbid submitting personal/confidential data.
- **Alternatives considered:** live calls every run (fails identity); no LLM in outputs at all (throws away D4's value).
- **Chosen:** as stated. **Why:** memoization is mainstream production practice (GPTCache/LangChain caches/build-system caches), fully disclosed in the audit trail; cache *misses* keep genuinely new data (the surprise file) fully live.
- **Consequences:** the cache shares `state/` with the ledger — deleting `state/` resets both, which is the intended semantics of "state survives between runs"; determinism never *depends* on the model (offline mode is byte-identical too).
- **Future:** provider-side prompt caching can be added later purely for cost.

## Amendment 1 — LLM provider locked (2026-08-30)
- **Amends:** D4 (provider-agnostic adapters) and the plan's I8b test list.
- **Decision:** OpenCode Zen is the only provider; model `muse-spark-1.2` (endpoint `https://opencode.ai/zen/v1/responses`, OpenAI Responses style); the `chat_completions` adapter is cut (YAGNI). Offline mode (`MERIDIAN_LLM_DISABLED=1`) is unchanged and stays the determinism backstop.
- **Context:** the developer holds exactly one LLM credential (Zen); 2-hour budget; D8's cache/offline guarantees are provider-independent.
- **Consequences:** one small client instead of two adapters; swapping providers later means rewriting one module — acceptable and documented.
- **Future:** if a second provider appears, reintroduce the adapter seam at that time.

## Amendment 2 — free tier always (2026-08-30)
- **Amends:** Amendment 1 (model choice).
- **Decision:** the pipeline always uses the free model `muse-spark-1.2-contributor-free` (same `/zen/v1/responses` endpoint, same client).
- **Why:** zero cost during the event; D8's no-PII-to-providers rule is what makes its trains-on-prompts terms safe for us.
- **Consequences:** the hosted model may change under us — irrelevant to determinism, because every model response is disk-cached (D8) and offline mode never calls it.
- **Future:** paid id `muse-spark-1.2` is a one-line switch if quality ever demands it.

## Amendment 3 — LLM-assisted schema mapping for unknown formats (2026-08-30)
- **Amends:** D4 (LLM scope gains a fourth, meta-level use) and plan I21.
- **Decision:** when an input file's shape survives the deterministic alias table, the LLM is asked to propose a **field mapping** from a masked shape sample (headers + one masked record). The proposal is validated against the real header keys, applied by deterministic code, and the mapped sample must pass validation — otherwise the file falls back to quarantine + `SCHEMA_MISMATCH` alert. Mappings are cached per D8: **one call per format, never per record**.
- **Why:** "fast, clean adaptation is scored"; the LLM works at the meta level (shape, not data), so the data plane stays deterministic; the cache keeps re-runs byte-identical; validated mappings cannot hallucinate fields into the pipeline.
- **Alternatives considered:** LLM rewrites every record (rejected — per-record nondeterminism, cost, PII exposure, exactly-once risk); deterministic-only quarantine (safe, but leaves scored adaptation on the table).
- **Consequences:** `llm.py` gains one prompt type; the rejection path must be tested; offline mode never maps (alias table only).
- **Future:** extend mapping to value-level transforms (e.g., date formats) executed deterministically with parse-assert.

## Amendment 4 — LLM-assisted PII shape mining (2026-08-30)
- **Amends:** D4/D8 — the LLM gains a meta-level PII role.
- **Decision:** when a new format is mapped (I21b), the same masked shape sample is also sent once to the LLM to propose **previously unseen PII shapes/columns** (e.g., an employee-id format). Proposals become new table-data patterns in the deterministic masker **only after they are verified to fire on the actual data**; the pattern set diff lands in the audit trail. Never per-record; always cached (D8); offline mode never calls it.
- **Why:** patterns alone can never cover the unknown; the LLM contributes coverage at the *meta* level, keeping the run-time masker deterministic, fast, and byte-identical.
- **Alternatives considered:** LLM masks each record (rejected — per-record cost, nondeterminism, PII exposure); deterministic-only patterns (safe, but blind to genuinely new shapes).
- **Consequences:** one extra prompt type in `llm.py`; verification-before-adoption is mandatory so a hallucinated shape cannot over-mask or under-mask the pipeline.
- **Future:** fold verified shapes back into `PII_PATTERNS` as data.

