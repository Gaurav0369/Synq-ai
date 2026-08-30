"""Hinglish maintenance-note classifier (I9) — lexicon first, cached LLM residue.

Categories (a note may carry several): bulk of rows are labelled by a
deterministic keyword lexicon; only rows the lexicon cannot label are offered
to the LLM (one cached call per batch, DECISIONS.md D4). Offline mode labels
them "unknown" — never a crash, always deterministic.
"""
import json
import re

JUGAAD_RE = re.compile(r"(jugaad|temporary fix|permanent (fix|repair)|band kiya)", re.I)
BRAKE_RE = re.compile(r"\b(brake|pad|drum)\b", re.I)
ROUTINE_KW = ("battery", "oil seal", "alternator", "fan belt", "air filter",
              "radiator", "gearbox", "clutch", "turbo", "silencer", "steering",
              "wheel bearing", "def pump", "fuel injector", "leaf spring",
              "compressor")

ALLOWED = ("jugaad_open", "brake_work", "routine", "unknown")


def classify_note(note):
    """Return the list of categories for a maintenance note (lexicon only)."""
    if not note:
        return []
    low = note.lower()
    labels = []
    if JUGAAD_RE.search(low):
        labels.append("jugaad_open")
    if BRAKE_RE.search(low):
        labels.append("brake_work")
    if any(kw in low for kw in ROUTINE_KW):
        labels.append("routine")
    return labels


def infer_labels(notes, cfg):
    """Batch: lexicon for all, then one cached LLM call for the residue.

    `notes` is an iterable of raw note strings; `cfg` is the llm config dict
    or None. Each returned label is a sorted tuple of categories.
    """
    result = {}
    unknown = {}
    for note in notes:
        labels = classify_note(note)
        if labels:
            result[note] = tuple(sorted(labels))
        else:
            unknown[note] = None
    if unknown:
        from .llm import LLMDisabledError, LLMError, complete
        try:
            prompt = ("Classify each maintenance note into zero or more of: "
                      "jugaad_open, brake_work, routine, unknown. "
                      "Reply with a JSON object mapping each exact note to a list. "
                      "Notes: " + repr(list(unknown)))
            _, text, _ = complete(prompt, cfg=cfg)
            parsed = json.loads(text)
            for note in unknown:
                labels = parsed.get(note, [])
                unknown[note] = tuple(sorted(
                    l for l in labels if l in ALLOWED)) or ("unknown",)
        except (LLMDisabledError, LLMError, ValueError, json.JSONDecodeError):
            for note in unknown:
                unknown[note] = ("unknown",)
    result.update(unknown)
    return result