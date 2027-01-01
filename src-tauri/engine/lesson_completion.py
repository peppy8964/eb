"""Phase 4 incremental extraction: lesson completion checks.
Bound to the existing runtime for compatibility.
"""
from __future__ import annotations

def is_lesson_already_finished(state: dict, submitted_count_in_session: int) -> tuple[bool, str]:
    if submitted_count_in_session > 0:
        return False, ""

    prog = state["lesson_progress"]
    total_q = prog["total_questions_detected"]
    already_answered = prog["already_answered_questions"]
    cur = prog["current_step"].lower()
    body_lower = state["full_page_fallback"].lower()

    if is_score_screen(state):
        return True, "Already on 'Your Score' screen"

    if False:
        submit_el = next(
            (e for e in state["elements"] if e["text"].strip().lower().startswith("submit")),
            None,
        )
        if not submit_el or "disabled" in submit_el.get("state", ""):
            return True, "Already at finished Student Voice screen"

    if total_q > 0 and len(already_answered) >= total_q:
        return True, f"All {total_q}/{total_q} questions already completed"

    if "level of difficulty" in body_lower and any(
        phrase in body_lower for phrase in ("already completed", "view result", "review lesson")
    ):
        return True, "Difficulty/intro screen indicates lesson is already completed"

    return False, ""


def is_answer_already_chosen(state: dict) -> bool:
    if is_question_already_complete(state) or is_submit_disabled(state):
        return False
    has_enabled_submit = any(
        e.get("text", "").strip().lower().startswith("submit") and "disabled" not in e.get("state", "")
        for e in state["elements"]
    )
    if not has_enabled_submit or has_unfilled_blanks(state):
        return False

    if state.get("has_checked_radio"):
        return True

    option_els = [e for e in state["elements"] if e.get("is_answer_option")]
    if option_els:
        is_multi_checkbox = any(e.get("option_type") == "checkbox" for e in option_els)
        if not is_multi_checkbox and any(
            any(k in e.get("state", "") for k in ("checked", "selected", "highlighted"))
            for e in option_els
        ):
            return True
        return False

    blank_els = [
        e for e in state["elements"]
        if (e.get("tag") == "select" or _is_text_input_tag(e.get("tag", ""))) and "disabled" not in e.get("state", "")
    ]
    return bool(blank_els) and has_existing_answer(state)
