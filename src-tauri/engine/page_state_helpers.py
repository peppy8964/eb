"""Pure DOM-state predicates, page classification and observation summaries.

No browser, network, disk, or persistent-state side effects.
"""

def _detect_page_type(url: str) -> str:
    u = (url or "").lower()
    if "select_skill" in u:
        return "skill_list"
    if "select_module" in u:
        return "module_list"
    if "select_theme" in u:
        return "theme_list"
    return "portal_or_exercise"


def summarize_diff(before: dict, after: dict) -> str:
    notes = []
    if before["url"] != after["url"]:
        notes.append(f"URL changed to {after['url']}")
    if before["headings"] != after["headings"]:
        notes.append(f"Headings changed to {after['headings']}")
    if before["lesson_progress"]["current_step"] != after["lesson_progress"]["current_step"]:
        notes.append(
            f"Progress moved {before['lesson_progress']['current_step']} -> {after['lesson_progress']['current_step']}"
        )

    before_states = {e["text"]: e.get("state", "") for e in before["elements"]}
    for e in after["elements"]:
        prev = before_states.get(e["text"])
        curr = e.get("state", "")
        if prev is not None and prev != curr and curr:
            notes.append(f"'{e['text'][:40]}' state became [{curr}]")

    if len(after["elements"]) != len(before["elements"]):
        notes.append(f"Visible controls changed ({len(before['elements'])} -> {len(after['elements'])})")

    if not notes:
        return "No major DOM/URL change detected."
    return "; ".join(notes)


def is_login_screen(state: dict) -> bool:
    return any(e.get("tag") == "input:password" for e in state.get("elements", []))


def is_score_screen(state: dict) -> bool:
    return "your score:" in state["full_page_fallback"].lower()


def _is_text_input_tag(tag: str) -> bool:
    return tag == "textarea" or (
        tag.startswith("input:")
        and tag not in ("input:radio", "input:checkbox", "input:submit", "input:button", "input:hidden", "input:file", "input:image", "input:reset")
    )


def has_unfilled_blanks(state: dict) -> bool:
    for el in state["elements"]:
        tag = el.get("tag", "")
        st = el.get("state", "")
        if "disabled" in st:
            continue
        if tag == "select":
            if 'selected="' not in st or 'selected="--' in st or 'selected="select' in st.lower():
                return True
        elif _is_text_input_tag(tag):
            if "value=" not in st:
                return True
    return False


def has_existing_answer(state: dict) -> bool:
    if state.get("has_checked_option") or state.get("has_checked_radio"):
        return True
    for el in state["elements"]:
        tag = el.get("tag", "")
        st = el.get("state", "")
        if tag in ("radio", "checkbox", "input:radio", "input:checkbox") and "checked" in st:
            return True
        if tag == "select" and 'selected="' in st and 'selected="--' not in st:
            return True
        if _is_text_input_tag(tag) and "value=" in st:
            return True
        if el.get("is_answer_option") and any(k in st for k in ("checked", "selected", "highlighted")):
            return True
    return False


def is_submit_disabled(state: dict) -> bool:
    submit_els = [
        e for e in state["elements"]
        if e.get("text", "").strip().lower().startswith("submit")
    ]
    return bool(submit_els) and all("disabled" in e.get("state", "") for e in submit_els)


def is_question_already_complete(state: dict) -> bool:
    if state.get("question_complete") or is_submit_disabled(state):
        return True
    for el in state["elements"]:
        if "disabled" in el.get("state", ""):
            continue
        txt = el.get("text", "").strip().lower()
        if txt.startswith("next question") or txt == "next" or txt.startswith("results"):
            return True
    return False
