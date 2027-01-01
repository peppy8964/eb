from __future__ import annotations
"""Phase 2 extracted browser subsystem. Runtime dependencies bound by engine adapter."""

def scan_once(
    context,
    memory: dict | None = None,
    active_theme: str = "",
    session_completed: set[str] | None = None,
) -> tuple[object, dict, dict]:
    wiseman_pages = [pg for pg in context.pages if "wiseman" in pg.url.lower()]
    lms_pages = [pg for pg in wiseman_pages if "lms" in pg.url.lower()]
    if lms_pages:
        page = lms_pages[-1]
    elif wiseman_pages:
        page = wiseman_pages[-1]
    else:
        page = context.pages[-1]

    all_headings = []
    all_progress = []
    left_texts = []
    right_texts = []
    fallback_texts = []
    all_elements = []
    yt_candidates = []
    frame_map = {}
    lesson_banner = ""
    question_complete = False
    has_checked_option = False
    has_checked_radio = False
    left_has_media = False
    grading_wrong = False
    grading_correct = False
    grading_submitted_vals: list[str] = []
    grading_revealed_vals: list[str] = []
    next_id = 0

    for frame in page.frames:
        if "youtube" in (frame.url or "").lower():
            yt_candidates.append(frame.url)
        try:
            obs = frame.evaluate(OBSERVE_UI_JS, next_id)
            next_id = obs["nextId"]
            if obs["overlayLessonBanner"]:
                lesson_banner = obs["overlayLessonBanner"]
            if obs.get("questionComplete"):
                question_complete = True
            if obs.get("hasCheckedOption"):
                has_checked_option = True
            if obs.get("hasCheckedRadio"):
                has_checked_radio = True
            if obs.get("leftPaneHasMedia"):
                left_has_media = True
            gr = obs.get("gradingResult") or {}
            if gr.get("isWrong"):
                grading_wrong = True
            if gr.get("isCorrect"):
                grading_correct = True
            for v in gr.get("submittedValues", []):
                if v and v not in grading_submitted_vals:
                    grading_submitted_vals.append(v)
            for v in gr.get("revealedAnswers", []):
                if v and v not in grading_revealed_vals:
                    grading_revealed_vals.append(v)
            yt_candidates.extend(obs.get("ytUrls", []))
            all_headings.extend(obs["headings"])
            all_progress.extend(obs["progressSteps"])
            if obs["leftPaneText"]:
                left_texts.append(obs["leftPaneText"])
            if obs["rightPaneText"]:
                right_texts.append(obs["rightPaneText"])
            if obs["fallbackBodyText"]:
                fallback_texts.append(obs["fallbackBodyText"])
            for el in obs["elements"]:
                all_elements.append(el)
                frame_map[el["id"]] = frame
        except Exception:
            continue

    joined_left = "\n---\n".join(left_texts)[:12000]
    joined_fallback = "\n---\n".join(fallback_texts)[:8000]

    yt_video_id = None
    for candidate in yt_candidates + [joined_left, joined_fallback]:
        yt_video_id = extract_youtube_id(candidate)
        if yt_video_id:
            break

    q_steps = [s for s in all_progress if s["label"].upper().lstrip("Q").isdigit()]
    answered_q_steps = [s["label"] for s in q_steps if s.get("answered")]
    current_step = next((s["label"] for s in all_progress if s["current"]), "Unknown")

    state = {
        "url": page.url,
        "page_type": _detect_page_type(page.url),
        "title": page.title(),
        "lesson_banner": lesson_banner,
        "question_complete": question_complete,
        "grading_result": {
            "is_wrong": grading_wrong,
            "is_correct": grading_correct and not grading_wrong,
            "submitted_values": grading_submitted_vals,
            "revealed_answers": grading_revealed_vals,
            "feedback_text": "\n---\n".join(right_texts)[:1800] if (grading_wrong or grading_correct) else "",
        },
        "has_checked_option": has_checked_option,
        "has_checked_radio": has_checked_radio,
        "left_has_media": left_has_media,
        "youtube_video_id": yt_video_id,
        "headings": list(dict.fromkeys(all_headings)),
        "lesson_progress": {
            "total_questions_detected": len(q_steps),
            "already_answered_questions": answered_q_steps,
            "current_step": current_step,
            "all_steps": [s["label"] for s in all_progress],
        },
        "elements": all_elements[:120],
        "left_passage_pane": joined_left,
        "right_question_pane": "\n---\n".join(right_texts)[:4500],
        "full_page_fallback": joined_fallback,
    }
    if memory is not None:
        annotate_completed_menu_items(state, memory, active_theme, session_completed)
    return page, state, frame_map


def observe_browser(
    context,
    memory: dict | None = None,
    active_theme: str = "",
    session_completed: set[str] | None = None,
) -> tuple[object, dict, dict]:
    page, state, frame_map = scan_once(context, memory, active_theme, session_completed)
    for _ in range(6):
        if len(state["elements"]) > 2:
            break
        time.sleep(0.35)
        page, state, frame_map = scan_once(context, memory, active_theme, session_completed)
    return page, state, frame_map


def scan_once(
    context,
    memory: dict | None = None,
    active_theme: str = "",
    session_completed: set[str] | None = None,
) -> tuple[object, dict, dict]:
    wiseman_pages = [pg for pg in context.pages if "wiseman" in pg.url.lower()]
    lms_pages = [pg for pg in wiseman_pages if "lms" in pg.url.lower()]
    if lms_pages:
        page = lms_pages[-1]
    elif wiseman_pages:
        page = wiseman_pages[-1]
    else:
        page = context.pages[-1]

    all_headings = []
    all_progress = []
    left_texts = []
    right_texts = []
    fallback_texts = []
    all_elements = []
    yt_candidates = []
    frame_map = {}
    lesson_banner = ""
    question_complete = False
    has_checked_option = False
    has_checked_radio = False
    left_has_media = False
    grading_wrong = False
    grading_correct = False
    grading_submitted_vals: list[str] = []
    grading_revealed_vals: list[str] = []
    next_id = 0

    for frame in page.frames:
        if "youtube" in (frame.url or "").lower():
            yt_candidates.append(frame.url)
        try:
            obs = frame.evaluate(OBSERVE_UI_JS, next_id)
            next_id = obs["nextId"]
            if obs["overlayLessonBanner"]:
                lesson_banner = obs["overlayLessonBanner"]
            if obs.get("questionComplete"):
                question_complete = True
            if obs.get("hasCheckedOption"):
                has_checked_option = True
            if obs.get("hasCheckedRadio"):
                has_checked_radio = True
            if obs.get("leftPaneHasMedia"):
                left_has_media = True
            gr = obs.get("gradingResult") or {}
            if gr.get("isWrong"):
                grading_wrong = True
            if gr.get("isCorrect"):
                grading_correct = True
            for v in gr.get("submittedValues", []):
                if v and v not in grading_submitted_vals:
                    grading_submitted_vals.append(v)
            for v in gr.get("revealedAnswers", []):
                if v and v not in grading_revealed_vals:
                    grading_revealed_vals.append(v)
            yt_candidates.extend(obs.get("ytUrls", []))
            all_headings.extend(obs["headings"])
            all_progress.extend(obs["progressSteps"])
            if obs["leftPaneText"]:
                left_texts.append(obs["leftPaneText"])
            if obs["rightPaneText"]:
                right_texts.append(obs["rightPaneText"])
            if obs["fallbackBodyText"]:
                fallback_texts.append(obs["fallbackBodyText"])
            for el in obs["elements"]:
                all_elements.append(el)
                frame_map[el["id"]] = frame
        except Exception:
            continue

    joined_left = "\n---\n".join(left_texts)[:12000]
    joined_fallback = "\n---\n".join(fallback_texts)[:8000]

    yt_video_id = None
    for candidate in yt_candidates + [joined_left, joined_fallback]:
        yt_video_id = extract_youtube_id(candidate)
        if yt_video_id:
            break

    q_steps = [s for s in all_progress if s["label"].upper().lstrip("Q").isdigit()]
    answered_q_steps = [s["label"] for s in q_steps if s.get("answered")]
    current_step = next((s["label"] for s in all_progress if s["current"]), "Unknown")

    state = {
        "url": page.url,
        "page_type": _detect_page_type(page.url),
        "title": page.title(),
        "lesson_banner": lesson_banner,
        "question_complete": question_complete,
        "grading_result": {
            "is_wrong": grading_wrong,
            "is_correct": grading_correct and not grading_wrong,
            "submitted_values": grading_submitted_vals,
            "revealed_answers": grading_revealed_vals,
            "feedback_text": "\n---\n".join(right_texts)[:1800] if (grading_wrong or grading_correct) else "",
        },
        "has_checked_option": has_checked_option,
        "has_checked_radio": has_checked_radio,
        "left_has_media": left_has_media,
        "youtube_video_id": yt_video_id,
        "headings": list(dict.fromkeys(all_headings)),
        "lesson_progress": {
            "total_questions_detected": len(q_steps),
            "already_answered_questions": answered_q_steps,
            "current_step": current_step,
            "all_steps": [s["label"] for s in all_progress],
        },
        "elements": all_elements[:120],
        "left_passage_pane": joined_left,
        "right_question_pane": "\n---\n".join(right_texts)[:4500],
        "full_page_fallback": joined_fallback,
    }
    if memory is not None:
        annotate_completed_menu_items(state, memory, active_theme, session_completed)
    return page, state, frame_map


def observe_browser(
    context,
    memory: dict | None = None,
    active_theme: str = "",
    session_completed: set[str] | None = None,
) -> tuple[object, dict, dict]:
    page, state, frame_map = scan_once(context, memory, active_theme, session_completed)
    for _ in range(6):
        if len(state["elements"]) > 2:
            break
        time.sleep(0.35)
        page, state, frame_map = scan_once(context, memory, active_theme, session_completed)
    return page, state, frame_map

