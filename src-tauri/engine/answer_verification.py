"""Conservative exact-transcript word guard; no browser actions are performed."""
import re

_BLANK = re.compile(r"\[BLANK[^\]]*\]|_{2,}|\b\(blank\)", re.I)
_WORD = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?")

def verify_exact_video_word(decision, state, transcript, intentional_miss=False):
    if intentional_miss or not isinstance(decision, dict):
        return decision
    if decision.get("task_type") != "fill_in_blank" or not transcript:
        return decision
    question = str(state.get("right_question_pane") or "")
    if not re.search(r"(?:word from (?:the )?video|word (?:used|spoken) in (?:the )?video)", question, re.I):
        return decision
    actions = [a for a in decision.get("actions", []) if a.get("action") == "fill"]
    blanks = list(_BLANK.finditer(question))
    if len(actions) != 1 or len(blanks) != 1:
        return decision
    m = blanks[0]
    before = _WORD.findall(question[max(0, m.start()-110):m.start()])[-5:]
    after = _WORD.findall(question[m.end():m.end()+110])[:4]
    if len(before) < 2 or len(after) < 1:
        return decision
    words = _WORD.findall(transcript)
    prefix = [w.lower() for w in before[-3:]]
    suffix = [w.lower() for w in after[:2]]
    candidates = set()
    for i in range(len(prefix), len(words)-len(suffix)):
        if ([w.lower() for w in words[i-len(prefix):i]] == prefix and
                [w.lower() for w in words[i+1:i+1+len(suffix)]] == suffix):
            candidates.add(words[i])
    if len({c.lower() for c in candidates}) != 1:
        return decision
    word = next(iter(candidates))
    old = str(actions[0].get("value", ""))
    if old.casefold() == word.casefold():
        return decision
    actions[0]["value"] = word
    decision["evidence_quote"] = " ".join(before[-3:] + [word] + after[:2])
    decision["thought"] = f"Exact video wording verified against transcript: {word}."
    print(f"[Answer Verification] Replaced synonym '{old}' with transcript word '{word}'.", flush=True)
    return decision
