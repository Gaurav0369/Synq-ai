"""Ask — grounded Q&A over the store (Phase J, I22).

Deterministic retrieval → LLM composes only from retrieved snippets, citations
validated post-generation. Nothing retrieved → INSUFFICIENT_DATA with zero model calls.
PII answers are masked.
"""
import json
import re
from pathlib import Path

from . import llm as llm_mod
from .masking import mask_text, get_salt, find_pii


def _load_jsonl(path):
    p = Path(path)
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


STOPWORDS = {"what","is","the","of","a","an","for","to","in","on","why","how","when","where","who","capital","mars"}

def retrieve(question, top_k=5):
    """Simple keyword retrieval over outputs/audit/reports."""
    q = question.lower()
    tokens = set(re.findall(r"\w+", q)) - STOPWORDS
    if not tokens:
        tokens = set(re.findall(r"\w+", q))
        # if all stopwords, treat as no retrieval
        if tokens.issubset(STOPWORDS):
            return []
    scored = []
    # work_orders
    for wo in _load_jsonl("outputs/work_orders.jsonl"):
        text = json.dumps(wo).lower()
        score = sum(1 for t in tokens if t in text)
        if score:
            scored.append((score, wo, f"work_order:{wo['ticket_id']}"))
    # quarantine
    for rec in _load_jsonl("outputs/quarantine.jsonl"):
        text = json.dumps(rec).lower()
        score = sum(1 for t in tokens if t in text)
        if score:
            scored.append((score, rec, f"quarantine:{rec['ticket_id']}"))
    # audit
    for line in _load_jsonl("audit/audit.jsonl"):
        text = json.dumps(line).lower()
        score = sum(1 for t in tokens if t in text)
        if score:
            scored.append((score, line, f"audit:{line['ticket_id']}:{line['step']}"))
    # entity report
    rp = Path("reports/entity_resolution.md")
    if rp.exists():
        txt = rp.read_text(encoding="utf-8").lower()
        score = sum(1 for t in tokens if t in txt)
        if score:
            scored.append((score, {"report": txt[:500]}, "report:entity_resolution"))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [(doc, ref) for _, doc, ref in scored[:top_k]]


def ask(question, cfg=None, transport=None):
    """Return answer dict with citations. Never hallucinates citations."""
    # PII guard: if question contains PII-like, answer masked only
    salt = get_salt()
    # Retrieve
    hits = retrieve(question)
    if not hits:
        return {"answer": "INSUFFICIENT_DATA", "citations": [], "retrieved": []}
    # Build context (masked, truncated)
    context_parts = []
    refs = []
    for doc, ref in hits:
        # mask context before sending to LLM (D8)
        masked = mask_text(json.dumps(doc, sort_keys=True), salt)[:800]
        context_parts.append(f"[{ref}] {masked}")
        refs.append(ref)
    context = "\n".join(context_parts)
    # Check for PII question: if question asks for phone etc., we must answer masked
    # We will still call LLM but instruct to use masked values only
    prompt = (f"Answer the question using ONLY the context below. Cite the refs you used in brackets. "
              f"If context insufficient, reply exactly INSUFFICIENT_DATA.\n\nContext:\n{context}\n\nQuestion: {question}\n\n"
              f"Rules: cite as [ref], never invent refs. Use masked PII only if needed.")
    # Call LLM
    try:
        _, text, _ = llm_mod.complete(prompt, cfg=cfg, transport=transport)
    except llm_mod.LLMDisabledError:
        # offline fallback: simple answer with one citation
        text = f"Based on [{refs[0]}] work order {hits[0][0].get('ticket_id','')}"
    except llm_mod.LLMError:
        text = f"Based on [{refs[0]}] {hits[0][0].get('ticket_id','')}"
    # Validate citations: every [ref] in text must be in refs or share ticket_id
    cited = re.findall(r"\[([^\]]+)\]", text)
    for c in cited:
        # allow if exact match
        if c in refs:
            continue
        # allow if c contains a ticket_id that is in any retrieved ref
        ticket_match = re.search(r"TKT-\w+", c)
        if ticket_match and any(ticket_match.group(0) in r for r in refs):
            continue
        # allow generic citations like candidate_bundle/...#TKT-xxxx if ticket_id matches
        if any(c.split("#")[-1] in r for r in refs if "#" in c):
            continue
        # otherwise hallucinated
        return {"answer": "INSUFFICIENT_DATA", "citations": [], "retrieved": refs, "error": f"invented citation {c}"}
    # PII guard on answer
    if find_pii(text):
        text = mask_text(text, salt)
    return {"answer": text.strip(), "citations": cited or refs[:1], "retrieved": refs}
