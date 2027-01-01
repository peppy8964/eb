"""Phase 3 action execution, submission and question advancement.

Functions are bound by run_ultrafast to its live runtime globals.
Original action logic is retained verbatim, including Submit Guard and Next Question.
"""
from __future__ import annotations
import re

def validate_pre_submit(page, state: dict, frame_map: dict, planned_actions: list[dict], intentional_miss: bool = False) -> tuple[bool, dict]:
    """Validate completeness and DOM retention, not correctness. Intentional misses remain permitted."""
    lookup = {e["id"]: e for e in state.get("elements", [])}
    planned = {a.get("id"): a for a in planned_actions if a.get("action") in ("fill", "select")}
    required = [e for e in state.get("elements", []) if (e.get("tag") == "select" or _is_text_input_tag(e.get("tag", ""))) and "disabled" not in e.get("state", "")]
    errors, values = [], {}
    for el in required:
        cid = el["id"]
        expected = str((planned.get(cid) or {}).get("value", "")).strip()
        frame = frame_map.get(cid)
        actual = ""
        if frame:
            try:
                loc = frame.locator(f'[data-ai-id="{cid}"]').first
                actual = loc.input_value(timeout=1500) if el.get("tag") != "select" else loc.locator("option:checked").inner_text(timeout=1500)
            except Exception:
                actual = ""
        actual = re.sub(r"\s+", " ", str(actual)).strip()
        values[str(cid)] = {"expected": expected, "actual": actual}
        if not actual or actual.lower().startswith(("--", "select")):
            errors.append(f"[{cid}] is empty")
        elif expected and actual != expected:
            errors.append(f"[{cid}] expected {expected!r}, retained {actual!r}")
    option_controls = [e for e in state.get("elements", []) if e.get("is_answer_option")]
    planned_option_click = any(a.get("action") == "click" and lookup.get(a.get("id"), {}).get("is_answer_option") for a in planned_actions)
    if option_controls and not (state.get("has_checked_option") or planned_option_click):
        errors.append("No answer option is selected")
    result = {"ok": not errors, "intentional_miss": intentional_miss, "errors": errors, "values": values,
              "note": "Validator checks completeness and execution fidelity only; deliberate wrong answers are allowed."}
    TELEMETRY.last_validation = result
    if errors:
        TELEMETRY.blocked_actions += 1
        print("[Pre-submit Validator] BLOCKED: " + "; ".join(errors))
    else:
        suffix = " (intentional miss preserved)" if intentional_miss else ""
        print(f"[Pre-submit Validator] PASS{suffix}: all required controls retained their planned values.")
    return not errors, result


def submit_chosen_answer(
    page,
    state: dict,
    frame_map: dict,
    kinematics: HumanKinematics,
    media_tracker: MediaSessionTracker,
    stop_event: threading.Event | None = None,
) -> dict | None:
    cur_step = state["lesson_progress"]["current_step"].lower()
    if "student voice" in cur_step and media_tracker.active:
        media_tracker.ensure_minimum_watch_completed(stop_event)

    if SIMULATE_HUMAN_TIMING:
        interruptible_sleep(random.uniform(0.35, 0.80), stop_event)

    submit_el = next(
        (
            e for e in state["elements"]
            if e.get("text", "").strip().lower().startswith("submit")
            and "disabled" not in e.get("state", "")
        ),
        None,
    )
    if submit_el:
        frame = frame_map.get(submit_el["id"])
        if frame:
            loc = frame.locator(f'[data-ai-id="{submit_el["id"]}"]').first
            try:
                # Use the actual DOM control rather than the synthetic mouse path.
                # The previous path reported a click even when the LMS did not transition.
                loc.click(timeout=3000)
                print(f"   -> [Answer already chosen] DOM click dispatched [{submit_el['id']}] '{submit_el['text'][:45]}'")
                return submit_el
            except Exception:
                pass

    for f in page.frames:
        if "youtube" in (f.url or "").lower():
            continue
        try:
            cand = f.locator('button[btn-for="submit"]:not(:disabled), button[aria-label="Submit"]:not(:disabled)').first
            if cand.count() > 0:
                cand.click(timeout=3000)
                print("   -> [Answer already chosen] DOM click dispatched 'Submit'")
                return {"text": "Submit"}
        except Exception:
            continue

    return None


def advance_completed_question(
    page,
    state: dict,
    frame_map: dict,
    kinematics: HumanKinematics,
    media_tracker: MediaSessionTracker,
    stop_event: threading.Event | None = None,
) -> dict | None:
    if not is_question_already_complete(state) and not is_student_voice_terminal(state):
        return None

    cur_step = state["lesson_progress"]["current_step"].lower()
    is_sv = is_student_voice_terminal(state)
    target_prefixes = ("results", "result") if is_sv else ("next question", "next", "results", "result")

    if is_sv and media_tracker.active:
        media_tracker.ensure_minimum_watch_completed(stop_event)

    if SIMULATE_HUMAN_TIMING:
        interruptible_sleep(random.uniform(0.75, 1.45), stop_event)

    target_el = None
    for el in state["elements"]:
        st = el.get("state", "")
        if "disabled" in st or "completed" in st:
            continue
        txt = el.get("text", "").strip().lower()
        if "previous" in txt:
            continue
        if any(txt == p or txt.startswith(p) for p in target_prefixes):
            target_el = el
            break

    if target_el:
        frame = frame_map.get(target_el["id"])
        if frame:
            loc = frame.locator(f'[data-ai-id="{target_el["id"]}"]').first
            try:
                # Prefer the native clickable ancestor when the observed marker is on a child span.
                loc = loc.locator("xpath=ancestor-or-self::button[1] | ancestor-or-self::*[@role='button'][1] | ancestor-or-self::a[1]").first if loc.locator("xpath=ancestor-or-self::button[1] | ancestor-or-self::*[@role='button'][1] | ancestor-or-self::a[1]").count() else loc
                loc.click(timeout=4000)
                print(f"   -> [Complete -> Next] Clicked [{target_el['id']}] '{target_el['text'][:45]}'")
                return target_el
            except Exception:
                pass

    pattern = re.compile(r"^\s*(Results?|Next Question|Next)\b", re.IGNORECASE)
    for f in page.frames:
        if "youtube" in (f.url or "").lower():
            continue
        try:
            cand = f.locator("button, a, [role='button'], [onclick]").filter(has_text=pattern).last
            if cand.count() > 0:
                txt = (cand.inner_text() or "").strip().splitlines()[0]
                if "previous" in txt.lower():
                    continue
                cand.click(timeout=4000)
                print(f"   -> [Complete -> Next] Clicked '{txt[:45]}'")
                return {"text": txt}
        except Exception:
            continue

    return None


def _expand_multiword_blank_actions(actions: list[dict], state: dict) -> list[dict]:
    el_lookup = {e["id"]: e for e in state["elements"]}
    targeted_ids = {act.get("id") for act in actions if act.get("action") == "fill"}

    blank_els = sorted(
        [
            e for e in state["elements"]
            if _is_text_input_tag(e.get("tag", ""))
            and "disabled" not in e.get("state", "")
        ],
        key=lambda e: (e.get("blank_index", 0), e["id"]),
    )

    expanded: list[dict] = []
    for act in actions:
        if act.get("action") != "fill":
            expanded.append(act)
            continue

        cid = act.get("id")
        meta = el_lookup.get(cid)
        val_str = str(act.get("value", "")).strip()
        words = [w for w in val_str.split() if w]

        if (
            meta
            and meta.get("total_blanks", 1) > 1
            and len(words) > 1
            and cid in [b["id"] for b in blank_els]
        ):
            start_pos = next(i for i, b in enumerate(blank_els) if b["id"] == cid)
            available_seq = [blank_els[start_pos]]
            for nxt in blank_els[start_pos + 1:]:
                if nxt["id"] in targeted_ids or "value=" in nxt.get("state", ""):
                    break
                available_seq.append(nxt)

            if len(available_seq) >= 2:
                limit = min(len(words), len(available_seq))
                print(
                    f"   -> [Auto-Split] Distributing {limit} words across "
                    f"{limit} consecutive boxes: {words[:limit]}"
                )
                for idx_offset in range(limit):
                    target_box = available_seq[idx_offset]
                    targeted_ids.add(target_box["id"])
                    expanded.append({
                        "id": target_box["id"],
                        "action": "fill",
                        "value": words[idx_offset],
                    })
                continue

        expanded.append(act)

    return expanded


def _is_explicit_nav_control(label: str) -> bool:
    low = (label or "").strip().lower()
    if re.match(r"^text\s+\d+\b", low):
        return True
    return low in {
        "next",
        "next question",
        "results",
        "result",
        "close popup (x)",
        "back to modules",
        "lesson library",
        "start lessons",
        "start lesson",
        "challenging",
    } or "chevron" in low


def capitalize_sentence_initial_blank(value: str, element: dict) -> str:
    """Capitalize only when the observed blank is at a sentence boundary."""
    label = str(element.get("text") or "")
    match = re.search(r"(?:\[\[\[THIS_BLANK[^\]]*\]\]\]|\[BLANK[^\]]*\])", label, re.I)
    if not match:
        return value
    prefix = label[:match.start()].strip()
    prefix = re.sub(r"^[\s•*\-:]+", "", prefix).strip()
    if prefix and not re.search(r"[.!?][\s\"'\)\]]*$", prefix):
        return value
    return re.sub(r"[A-Za-z]", lambda m: m.group().upper(), value, count=1)


def execute_actions(
    page,
    actions: list[dict],
    state: dict,
    frame_map: dict,
    kinematics: HumanKinematics,
    media_tracker: MediaSessionTracker,
    pacing_style: str,
    stop_event: threading.Event | None = None,
    intentional_miss: bool = False,
) -> tuple[list[dict], bool, list[str]]:
    actions = _expand_multiword_blank_actions(actions, state)
    el_lookup = {e["id"]: e for e in state["elements"]}
    executed = []
    submitted_values: list[str] = []
    answered_in_batch = has_existing_answer(state)
    selected_single_choice = False
    submitted_now = False
    already_complete = is_question_already_complete(state)

    filled_blank_ids = {
        e["id"] for e in state["elements"]
        if (e.get("tag") == "select" or _is_text_input_tag(e.get("tag", "")))
        and ("value=" in e.get("state", "") or ('selected="' in e.get("state", "") and 'selected="--' not in e.get("state", "")))
    }
    required_blank_ids = {
        e["id"] for e in state["elements"]
        if (e.get("tag") == "select" or _is_text_input_tag(e.get("tag", "")))
        and "disabled" not in e.get("state", "")
    }

    prog = state["lesson_progress"]
    cur_step_lower = prog["current_step"].lower()
    in_question = (prog["total_questions_detected"] > 0 or bool(state["lesson_banner"])) and "student voice" not in cur_step_lower

    if in_question and not answered_in_batch and not already_complete and SIMULATE_HUMAN_TIMING:
        interruptible_sleep(get_question_think_delay(pacing_style), stop_event)

    if "student voice" in cur_step_lower and media_tracker.active:
        media_tracker.ensure_minimum_watch_completed(stop_event)

    ensure_foreground_focus(page)

    for act in actions:
        if stop_event and stop_event.is_set():
            break

        kind = act.get("action")
        cid = act.get("id")
        frame = frame_map.get(cid)
        meta = el_lookup.get(cid, {"text": f"id={cid}"})
        if not frame:
            continue

        label = meta.get("text", "")
        tag = meta.get("tag", "")
        st = meta.get("state", "")
        is_submit = label.strip().lower().startswith("submit")
        is_nav_btn = _is_explicit_nav_control(label)

        if EXTENDED_SECTION_RE.search(label):
            print(f"   -> BLOCKED click on Extended Section item [{cid}] '{label[:45]}'")
            continue

        if re.search(r"\b(?:locked|blocked)\b", f"{label} {st}", re.I):
            print(f"   -> BLOCKED click on locked item [{cid}] '{label[:45]}'")
            continue

        if "disabled" in st:
            print(f"   -> BLOCKED click on disabled [{cid}] '{label[:45]}'")
            continue

        if "completed" in st and not is_nav_btn:
            print(f"   -> BLOCKED click on already-completed item [{cid}] '{label[:45]}'")
            continue

        if already_complete and not is_nav_btn:
            print(f"   -> BLOCKED click on already-complete question [{cid}] '{label[:45]}'")
            continue

        if kind == "select" and tag != "select":
            kind = "click"

        if is_submit and not answered_in_batch:
            print("   -> BLOCKED premature 'Submit' click (no answer option was selected yet!)")
            executed.append({"text": "BLOCKED Submit (no answer selected)"})
            continue

        if is_submit and required_blank_ids and not required_blank_ids.issubset(filled_blank_ids):
            missing_cnt = len(required_blank_ids - filled_blank_ids)
            print(f"   -> BLOCKED premature 'Submit' click ({missing_cnt} blank box(es) still empty!)")
            executed.append({"text": f"BLOCKED Submit ({missing_cnt} blanks still empty)"})
            continue

        signature = _action_signature(state, meta, kind, act.get("value", ""))
        if not circuit_breaker_allows(signature):
            try: create_diagnostic_bundle("repeated-action circuit breaker", state, TELEMETRY.last_decision, page=page)
            except Exception: pass
            executed.append({"text": "BLOCKED repeated action"})
            continue
        loc = frame.locator(f'[data-ai-id="{cid}"]').first
        try:
            if kind == "click":
                if is_submit:
                    ok_to_submit, _validation = validate_pre_submit(
                        page, state, frame_map, actions, intentional_miss=intentional_miss
                    )
                    if not ok_to_submit:
                        executed.append({"text": "BLOCKED Submit (validation failed)"})
                        continue
                if is_submit and SIMULATE_HUMAN_TIMING:
                    interruptible_sleep(random.uniform(0.35, 0.85), stop_event)
                kinematics.click_locator(page, loc)
                print(f"   -> Clicked [{cid}] '{label[:55]}'")
                if is_submit:
                    submitted_now = True
                elif not is_nav_btn:
                    answered_in_batch = True
                    if label and label not in submitted_values:
                        submitted_values.append(label)
                    if meta.get("is_answer_option") and meta.get("option_type") != "checkbox":
                        selected_single_choice = True
            elif kind == "select":
                ensure_foreground_focus(page)
                loc.scroll_into_view_if_needed(timeout=3000)
                if SIMULATE_HUMAN_TIMING:
                    interruptible_sleep(random.uniform(0.18, 0.42), stop_event)
                loc.select_option(label=act["value"], timeout=5000)
                print(f"   -> Selected '{act['value']}' on [{cid}]")
                answered_in_batch = True
                filled_blank_ids.add(cid)
                sel_val = str(act["value"]).strip()
                if sel_val and sel_val not in submitted_values:
                    submitted_values.append(sel_val)
            elif kind == "fill":
                val_to_type = re.sub(r"\s+", " ", str(act["value"])).strip()
                val_to_type = capitalize_sentence_initial_blank(val_to_type, meta)
                if not val_to_type:
                    print(f"   -> BLOCKED empty fill for [{cid}]")
                    continue
                # Do not truncate phrases merely because the DOM labels an input one-word-only.
                # Some Wiseman activities use a single input for vocabulary phrases such as
                # "slippery slope" while still exposing the same generic input metadata.
                kinematics.type_text(page, loc, val_to_type)
                try:
                    actual = str(loc.input_value(timeout=2000))
                except Exception:
                    try:
                        actual = str(loc.evaluate("el => el.value ?? el.textContent ?? ''"))
                    except Exception:
                        actual = val_to_type
                if re.sub(r"\s+", " ", actual).strip() != val_to_type:
                    print(f"   -> Input verification mismatch on [{cid}] ({actual!r}); retrying exact phrase.")
                    try:
                        loc.fill(val_to_type, timeout=3000)
                        loc.dispatch_event("input")
                        loc.dispatch_event("change")
                        actual = str(loc.input_value(timeout=2000))
                    except Exception:
                        kinematics.type_text(page, loc, val_to_type)
                        try:
                            actual = str(loc.input_value(timeout=2000))
                        except Exception:
                            actual = ""
                if re.sub(r"\s+", " ", actual).strip() != val_to_type:
                    raise RuntimeError(f"Input [{cid}] did not retain complete phrase: expected {val_to_type!r}, got {actual!r}")
                print(f"   -> Typed and verified '{val_to_type}' into [{cid}]")
                answered_in_batch = True
                if val_to_type:
                    filled_blank_ids.add(cid)
                    if val_to_type not in submitted_values:
                        submitted_values.append(val_to_type)
            executed.append(meta)
            if SIMULATE_HUMAN_TIMING:
                interruptible_sleep(random.uniform(0.20, 0.48), stop_event)
        except Exception as e:
            print(f"   -> Failed action on [{cid}]: {e}")

    if selected_single_choice and not submitted_now and not already_complete:
        if not required_blank_ids or required_blank_ids.issubset(filled_blank_ids):
            sub_meta = submit_chosen_answer(
                page, state, frame_map, kinematics, media_tracker, stop_event
            )
            if sub_meta:
                executed.append(sub_meta)
                submitted_now = True

    return executed, submitted_now, submitted_values


