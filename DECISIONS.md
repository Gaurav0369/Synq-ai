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

## Amendment 5 — Groq primary, OpenCode Zen fallback (2026-08-30)
- **Amends:** Amendments 1–2 (single-provider lock) and D4/D8 scope.
- **Decision:** **Groq (`qwen/qwen3.8-27b` at `https://api.groq.com/openai/v1/chat/completions`, OpenAI chat/completions style) is the primary LLM; OpenCode Zen (`muse-spark-1.2-contributor-free` at `/responses`) remains as automatic fallback.** `MERIDIAN_LLM_PROVIDER=auto` (default) tries Groq then Zen; `groq`/`zen` force one. Both adapters live in `meridian/llm.py`; cache is per-model (`sha256(model+params+prompt)`) so re-runs stay byte-identical regardless of which provider served; `MERIDIAN_LLM_DISABLED=1` still short-circuits both. Env: `GROQ_API_KEY` (also accepts legacy `GROQ_KEY`), `GROQ_MODEL`, `GROQ_BASE_URL` + existing `MERIDIAN_LLM_*` for Zen.
- **Context:** developer now holds both credentials; Groq + Qwen 3.8 27B is faster/cheaper for the context-layer uses (note classification residue, comms polish, schema mapping), while Zen preserves the free-tier story and offline-grade fallback.
- **Alternatives considered:** replace Zen entirely (rejected — loses fallback diversity under Groq 429s); keep single-provider abstraction (insufficient — explicit fallback is scored as robustness); env-only provider swap without code fallback (breaks auto-failover).
- **Consequences:** `llm.py` grows a second request builder (`build_request_groq`), second transport (`_http_transport_groq`), unified `parse_text` (handles `choices[].message.content` and `output[].content`), and ordered provider dispatch in `complete()`; `.env.example` documents both; `make llm-smoke` exercises the primary.
- **Future:** add `GROQ_MODEL` pin per prompt-type if Qwen 3.8 latency vs quality needs tuning; provider health metric in audit.

---

# Rulebook — R1..R9 + constants (source-verified 2026-08-30)

> Every rule in `rules.py` / `select.py` is anchored below to the **exact source line** in `candidate_bundle/` (file:line) with the verbatim quote that justifies it, the encoding decisions where the source is ambiguous, and the module/function that implements + tests it. This is the citation table that `explain` and the audit trail draw from.

## R1 — Winter BS6 gate on Delhi NCR routes
- **Encoded:** Oct–Feb + destination touches Delhi NCR → BS4 blocked (BS6 only).
- **Source:** `dispatcher_interview.txt:14` — *"October to February, no BS4 vehicle goes on any Delhi NCR route. Any route that touches Delhi, Gurgaon, Faridabad, Noida … BS6 only on Delhi routes in winter, I don't care if the BS4 truck is parked twenty meters from the loading dock."*
- **Encoding decisions:** months `{1,2,10,11,12}`; **Ghaziabad is our own addition** to the NCR belt — the transcript names only Delhi/Gurgaon/Faridabad/Noida, we include it as the broader winter GRAP belt (documented assumption). Verdict applies per-route (destination touch), not per-carrier.
- **Implements:** `rules.r1_bs6_gate` · tests `TestR1WinterBs6`.

## R2 — Hill-route rule (Rudrapur / Nainital side, Nov–Feb)
- **Encoded:** Nov–Feb + destination in {Rudrapur, Nainital} → require `engine_heater == Yes` AND no brake work within 30 days. Either violated → BLOCKED.
- **Source:** `dispatcher_interview.txt:18` — *"Rudrapur, and anything going up toward Nainital side from there. November to February, two rules. The vehicle must have an engine heater … I never send a vehicle on a hill route if it has had any brake work in the last thirty days. Any brake work. Pad, drum, anything … Thirty days of flat running first, then hills."*
- **Encoding decisions:** months `{1,2,11,12}`; any `brake_work` note (pad & drum both); the 30-day window is **inclusive** (≤30 blocked, 31 allowed) — locked by the 29-vs-31 boundary test.
- **Implements:** `rules.r2_hill_route` · tests `TestR2Hill` (incl. `test_brake_boundary_29_vs_31_days`).

## R3 — Grounded: overdue service does not move
- **Encoded:** days since last service > 90 (interval) + 30 (grace) → `GROUNDED`, no exceptions; no service history → `UNKNOWN`.
- **Source:** `dispatcher_interview.txt:38` — *"any vehicle that is more than 30 days past its due service date is grounded. It does not move, I don't care what the emergency is. An overdue truck sent on an emergency becomes the next emergency."*
- **Encoding decisions:** the *service interval* is grounded in `emails/thread_22_internal_odoconflict.txt:6` — *"Service can wait till next quarter."* ⇒ quarterly ≈ **90 days** (our reading of "quarter", documented). The grace is the transcript's "more than 30 days past [due]" ⇒ **strict `>`**, not `≥` (120 days = OK, 121 = grounded; boundary-locked).
- **Implements:** `rules.r3_grounded` · tests `TestR3Grounded`. **Phase-G note:** with no history we currently pass (`UNKNOWN` permissive); tightening history-less candidates into refuse-able is Phase G's job.

## R4 — Guddu's jugaad: 7-day clock and home-region lock
- **Encoded:** an open jugaad note ⇒ vehicle may not leave its home hub until +7 days pass (deadline inclusive; day 9 free). Off-route dispatch while locked → `BLOCKED_LONG_DISTANCE`; dispatch within home region → `ALLOWED_HOME`.
- **Source:** `dispatcher_interview.txt:42` — *"every jugaad of his is a seven day clock. Whatever he patched must get a permanent repair within seven days, and until then that vehicle does not leave its home region … Seven days. Write it in red."*
- **Encoding decisions:** jugaad detected from `jugaad_open` note labels; we treat "permanent fix" via deadline semantics (a later non-jugaad note is not yet parsed as the fix — documented Phase-G refinement if needed). `+7` counted inclusively from patch date.
- **Implements:** `enrich.jugaad_locked` + `rules.r4_jugaad` · tests `TestR4Jugaad` + `test_synthetic_timeline`.

## R5 — Replacement selection: within 50 km the origin hub sends
- **Encoded:** `km_from_origin_hub <= 50` ⇒ pool restricted to the **origin hub** (the transcript's "overrides the obvious choice" — the software's nearest-hub instinct is wrong inside the window); `> 50` ⇒ nearest hub with an eligible vehicle. Deterministic tie-break by lowest `vehicle_id`; explicit `NO_CANDIDATE` on an empty pool.
- **Sources:** `dispatcher_interview.txt:36` — *"If a vehicle breaks down within 50 kilometers of its origin hub, the replacement comes from the origin hub. Always. People think nearest hub, and the software will also say nearest hub. Wrong. The nearest-hub trucks, especially at the smaller hubs, I keep those free for premium client dispatches … Within 50 km, origin hub sends. Beyond 50 km, then yes, nearest hub with an eligible vehicle."* Eligibility def, `dispatcher_interview.txt:38` — *"eligible means eligible. Available, correct BS stage for the route and season …, no brake work in 30 days if it is going to hills, and not overdue on service."*
- **Encoding decisions:** eligibility stack = Active + R1 + R2 (hills) + R3 + R4 + Orion floor + assigned-exclusion + never the incident vehicle. Hub distances are a documented approximation **data table** (`HUB_DISTANCES`), honest for candidate ordering only.
- **Implements:** `select.select_replacement` / `select.eligibility` · tests `tests/test_select.py`.

## R6 — Shakti is a 36-hour client
- **Encoded:** client == "Shakti Cement" ⇒ plan to 36 h regardless of the 48-h contract line.
- **Sources:** `dispatcher_interview.txt:22` — *"Shakti Cement's contract says 48 hour delivery window. Forget the contract … in my head Shakti is a 36 hour client. Plan everything to 36."*; in writing at `emails/thread_01_shakti_sla.txt:8` and `thread_02_shakti_sla.txt:8` — *"our working window is 36 hours door to door … The 48 hour line in the contract is legacy language."*
- **Implements:** `rules.r6_shakti_sla` · tests `TestClientRules::test_shakti_36h_not_48`.

## R7 — Vertex: 18:00 gate ⇒ scheduled morning delivery
- **Encoded:** client == "Vertex Retail" and ETA ≥ 18:00 ⇒ `SCHEDULED_MORNING` (hold at last halt, deliver 08:00, never "failed"); ETA < 18:00 ⇒ `SAME_DAY`.
- **Sources:** `dispatcher_interview.txt:24` — *"their warehouse at Ludhiana stops accepting after 6 pm. Not 6:15 … Hold it at the last halt, deliver next morning at 8 … it is never marked as a failed delivery. It is a scheduled morning delivery."*; in writing at `emails/thread_09_vertex_gate.txt:8` / `thread_10_vertex_gate.txt:8` — *"Gate closes 6 pm sharp, no exceptions."*
- **Implements:** `rules.r7_vertex_gate` · tests `TestClientRules` (17:59 vs 18:00 boundary).

## R8 — Apex: rotate after any incident
- **Encoded:** client == "Apex Chemicals" and the truck is the one that had an incident on an Apex run ⇒ `ROTATE_DIFFERENT` — it must not take the immediately next Apex dispatch.
- **Sources:** `dispatcher_interview.txt:26` — *"If a truck has any issue on an Apex run … that same truck does not go back to Apex on the very next dispatch. Send a different vehicle at least once in between."*; in writing at `emails/thread_13_apex_rotation.txt:8` / `thread_14_apex_rotation.txt:8` — *"Please rotate vehicles after any incident."*
- **Implements:** `rules.r8_apex_rotation` · tests `TestClientRules`.

## R9 — Monsoon: east of Lucknow, quote ETA +20% upfront
- **Encoded:** Jul–Sep AND destination east of Lucknow ⇒ quote `ceil(eta × 1.20)`; no standard SLA promise on those routes.
- **Sources:** `dispatcher_interview.txt:32` — *"July to September, anything going east of Lucknow, add twenty percent to whatever time the computer says, minimum."*; in writing at `emails/thread_23_internal_monsoon.txt:8` — *"quote ETA with twenty percent padding over the computed number, and quote the padded number to the client upfront."*
- **Encoding decisions:** "east of Lucknow" interpreted as the area code of dest hubs in {Gorakhpur, Varanasi, Patna, Kolkata}; this is our operational reading, documented.
- **Implements:** `rules.r9_monsoon` · tests `TestClientRules::test_monsoon_east_pads_20pct`.

## R-Orion — Orion Pharma: newest vehicle, 2020 or later
- **Encoded:** client == "Orion Pharma" ⇒ candidates with `year >= 2020` only (checked on RC at the gate). Encoded inside `select.eligibility` (applies to replacement selection); a dedicated `r_orion` rule function is deferred (Phase F avoided a second home for the same logic).
- **Sources:** `dispatcher_interview.txt:28` — *"their consignments always get the newest available vehicle, 2020 or later. Pharma audit requirement, they check the RC copy."*; enforcement observed at `emails/thread_17_orion_age.txt:8` and `thread_18_orion_age.txt:8` — *"Our audit SOP requires 2020 or later for all Orion consignments. Load was rejected at the gate."*
- **Implements:** `select.eligibility` · tests `TestEligibility::test_orion_year_floor`.

## Constants table (values, anchor, derivation)
| Constant | Value | Anchor |
|---|---|---|
| `WINTER_MONTHS` | {1,2,10,11,12} | interview:14 "October to February" |
| `HILL_MONTHS` | {1,2,11,12} | interview:18 "November to February" |
| `MONSOON_MONTHS` | {7,8,9} | interview:32 / thread_23:8 "July to September" |
| `SERVICE_INTERVAL_DAYS` | 90 | thread_22:6 "Service can wait till next quarter" ⇒ quarterly |
| `OVERDUE_GRACE_DAYS` | 30 | interview:38 "more than 30 days past its due service date" |
| `SHAKTI_SLA_HOURS` | 36 | interview:22 + thread_01/02:8 |
| `VERTEX_GATE_HOUR` | 18 | interview:24 + thread_09/10:8 "Gate closes 6 pm sharp" |
| `MONSOON_PAD` | 1.20 | interview:32 + thread_23:8 "twenty percent padding" |
| `R5_WINDOW_KM` | 50 | interview:36 "within 50 kilometers" |
| `ORION_MIN_YEAR` | 2020 | interview:28 + thread_17/18:8 |
| `JUGAAD_DAYS` | 7 | interview:42 "seven day clock" |
| `HILL_BRAKE_DAYS` | 30 | interview:18 "brake work in the last thirty days" |

## Recognized rules — NOT yet encoded (deferred, with reasons)
- **R10 — New drivers (<6 months) never solo on a night run.** `dispatcher_interview.txt:46` — *"New drivers, less than six months with us, never go solo on a night run … Six months of days and paired nights, then they earn the night solo."* **Reason deferred:** the current pipeline decides *breakdown replacement selection*, which never assigns a night run for these tickets; night-roster pairing is a different decision surface. We retain the roster's `joining_date` (unmasked) so this rule can be added to a driver-pairing phase without re-ingestion. Documented so we can cite it in the defense.
- **Orion: "loads never wait at a hub overnight unrefrigerated."** `dispatcher_interview.txt:28`. **Reason deferred:** no overnight-unrefrigerated decision point exists in the replacement selection; noted as a future SLA-surface rule.

## Verification summary (this scan, 2026-08-30)
- All nine encoded rules (R1–R9) re-anchored to verbatim source lines above; two re-confirmed in writing via emails.
- **Two honest deltas surfaced by the scan:** (1) Ghaziabad is our own extension of the NCR list (documented in R1); (2) "east of Lucknow" is our operational reading of a subjective region phrase (documented in R9). Both are stated as assumptions rather than hidden.
- The R3 over-90-days interval is inferred from "next quarter" (thread_22), not a literal number anywhere — recorded, not hidden.

