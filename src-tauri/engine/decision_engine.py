"""Phase 3 decision prompt and AI decision generation.

The legacy runtime binds this function to its live global namespace to preserve
existing state, provider routing and inference behavior without copying globals.
"""
DEFAULT_VRAM_PROFILE = "Balanced · recommended"

def decide_next_actions(
    model: str,
    state: dict,
    history: list[str],
    memory: dict,
    passage_images: list[str],
    yt_transcript: str,
    intentional_miss: bool = False,
    is_writing_task: bool = False,
    confirmed_used_words: list[str] | None = None,
    reusable_wrong_words: list[dict] | None = None,
    vram_profile: str = DEFAULT_VRAM_PROFILE,
    thinking_mode: bool = False,
) -> dict:
    cur_step = state["lesson_progress"]["current_step"].lower()
    is_student_voice = "student voice" in cur_step
    modal_open = is_difficulty_modal_open(state)
    in_question = (
        (state["lesson_progress"]["total_questions_detected"] > 0 or bool(state["lesson_banner"]))
        and not is_student_voice
        and not modal_open
    )
    apply_miss = bool(intentional_miss and in_question and not is_writing_task)

    has_dom_passage = bool((state.get("left_passage_pane") or "").strip())
    has_images = bool(passage_images)

    if yt_transcript and in_question and not yt_transcript.startswith(("[CAPTIONS UNAVAILABLE", "[EMBEDDED VIDEO")):
        stimulus_text = f"""=== YOUTUBE VIDEO TRANSCRIPT (Video ID: {state['youtube_video_id']}) ===
{yt_transcript[:14000]}"""
    elif yt_transcript and yt_transcript.startswith("[CAPTIONS UNAVAILABLE") and in_question:
        stimulus_text = f"""=== VIDEO WITHOUT CAPTIONS (Video ID: {state['youtube_video_id']}) ===
The attached images may be sampled frames of the actual video (visual only), or screenshots of its player. Examine each image carefully. If no useful frames are available, reason separately about EACH statement using the lesson title, visible wording, and general knowledge. NEVER assign T to all statements merely because captions are missing. T, F and NG have different meanings: NG requires lack of evidence, not simply uncertainty about the video. Do not invent a quotation from an unseen video. Provide a distinct justification for every answer.
{yt_transcript}"""
    elif in_question:
        if yt_transcript.startswith('[EMBEDDED VIDEO TRANSCRIPT'):
            stimulus_text = yt_transcript + "\nThe attached images, if any, are visual samples of the embedded video. Compare spoken evidence with visual context."
        elif yt_transcript.startswith('[EMBEDDED VIDEO:'):
            stimulus_text = yt_transcript + "\nThe attached images, if any, are visual-only. Do not invent speech or claim to have heard narration."
        else:
            stimulus_text = None
        img_note = (
            f"({len(passage_images)} screenshot(s) of the left passage pane are attached—read every word in the images carefully.)"
            if has_images
            else "(No passage images attached.)"
        )
        dom_block = (
            state["left_passage_pane"]
            if has_dom_passage
            else "(No plain-text DOM passage extracted; read the attached screenshot(s) of the left pane.)"
        )
        if stimulus_text is None:
            stimulus_text = f"""{img_note}
Extracted DOM text:
{dom_block}"""
    else:
        stimulus_text = "(Passage omitted for menu / Difficulty popup / Student Voice step)"

    # Bound verbose page exports without changing the live browser state or action IDs.
    # Keep the full YouTube transcript (normally only a few KB) for inference questions.
    def _bounded_text(value, limit):
        text = str(value or "")
        if len(text) <= limit:
            return text
        head = int(limit * 0.75)
        return text[:head] + "\n[Long page text shortened for inference]\n" + text[-(limit-head):]

    right_text = _bounded_text(state.get("right_question_pane"), 16000)
    fallback_text = _bounded_text(state.get("full_page_fallback"), 10000)
    # Preserve each actionable element and its ID; shorten only oversized strings.
    def _compact_element(value):
        if isinstance(value, str):
            return _bounded_text(value, 650)
        if isinstance(value, list):
            return [_compact_element(v) for v in value]
        if isinstance(value, dict):
            return {k: _compact_element(v) for k, v in value.items()}
        return value

    prompt_elements = _compact_element(state["elements"])
    print(f"[Prompt Sections] right={len(right_text)} fallback={len(fallback_text)} "
          f"elements={len(json.dumps(prompt_elements, ensure_ascii=False))} "
          f"transcript={len(yt_transcript or '')}", flush=True)

    if in_question or state["right_question_pane"]:
        content_section = f"""=== LEFT PANE (PASSAGE / VIDEO TRANSCRIPT) ===
{stimulus_text}

=== RIGHT PANE (CURRENT QUESTION & INSTRUCTIONS) ===
{right_text or fallback_text}"""
    else:
        content_section = f"""=== PAGE TEXT ===
{fallback_text}"""

    if apply_miss:
        grounding_rule = (
            "1. **INTENTIONAL HUMAN ERROR MODE (ACTIVE FOR THIS QUESTION ONLY):** "
            "First read the passage/transcript to determine what the TRUE answer is, and then **DELIBERATELY CHOOSE A PLAUSIBLE BUT INCORRECT ANSWER** "
            "(for example: pick a tempting distractor option in multiple choice, flip True/False/Not Given to a wrong choice, pick a wrong dropdown option, "
            "or enter a realistic but wrong English word/phrase from the topic into blanks). "
            "NEVER leave blanks empty and NEVER type gibberish—still fill every required blank cleanly and click 'Submit'. "
            "Set 'evidence_quote' to 'Intentional human error mode: selected plausible distractor'."
        )
    elif has_dom_passage or has_images or yt_transcript:
        grounding_rule = (
            "1. Read the provided passage text, attached passage screenshot(s), or YouTube video transcript carefully. "
            "Base your answer STRICTLY on the passage/transcript evidence (copy a short supporting quote into 'evidence_quote', "
            "or state 'Not stated in the passage/transcript' for Not Given items). Do NOT claim the passage is missing when text or screenshots are provided."
        )
    else:
        grounding_rule = (
            "1. Neither DOM text nor passage screenshots could be captured for this item. "
            "Answer using careful reasoning and common sense, and set 'evidence_quote': 'No passage text/image captured'."
        )

    thinking_section = ""
    if thinking_mode and in_question:
        thinking_section = """
=== AI THINKING MODE ===
Native model thinking is enabled. Use the private reasoning phase to check inference questions carefully:
- Separate explicit facts from conclusions implied by tone, cause/effect, comparison, and context.
- Test each answer choice against the whole passage or transcript, not just one matching word.
- Eliminate choices that are too broad, too absolute, contradicted, or merely mentioned.
- For author purpose, attitude, consequence, and "best describes" questions, infer only what the evidence supports.
- Keep private reasoning out of the JSON. Return only a concise, evidence-grounded conclusion in "thought".
"""
    writing_section = ""
    if is_writing_task and in_question:
        used_list = confirmed_used_words or []
        reusable_list = reusable_wrong_words or []
        writing_section = f"""
=== WRITING TASK RULES (100% ACCURACY + WORD-BANK REUSE ON WRONG ANSWERS) ===
- **GOAL:** Answer EVERY Writing question 100% accurately. Verify grammar, tense, part of speech, and surrounding sentence context before choosing a word.
- If an idiom bank is provided, ONLY use an EXACT idiom from that bank. Never invent a synonym or alternative phrase.
- Check the literal idiom meaning against the sentence before filling. "My dogs are barking" means my feet hurt; "fight like cat and dog" means quarrel frequently.
- If no listed idiom fits, do not type an invented answer. Re-evaluate the bank and the full sentence.
- **WORD-BANK REUSE RULE (CRITICAL):**
  * Normally, each word in the Writing word bank is used once across the lesson.
  * **HOWEVER, IF A WORD WAS USED IN A PREVIOUS QUESTION THAT WAS GRADED WRONG, THAT WORD WAS NOT THE RIGHT ANSWER FOR THAT QUESTION — YOU ARE EXPLICITLY ALLOWED AND ENCOURAGED TO REUSE IT IN LATER QUESTIONS!**
  * If the exercise explicitly says each idiom can be used only once, NEVER reuse any previously submitted idiom, even if it was marked wrong. This explicit rule overrides the recovery advice above.
  * **REUSABLE WORDS FROM PREVIOUS WRONG ANSWERS (ALLOWED TO REUSE):** {json.dumps(reusable_list, ensure_ascii=False)}
  * **CONFIRMED USED WORDS FROM CORRECT ANSWERS (DO NOT REUSE):** {json.dumps(used_list, ensure_ascii=False)}
"""

    prompt = f"""You are a smart browser agent operating Wiseman English Builder across multiple lessons.

=== WORKFLOW ===
1. NAVIGATION (portal.wiseman.com.hk -> Sign in -> Lesson Library -> Theme -> Module -> 4 Skills -> Rinse & Repeat):
   - Open https://portal.wiseman.com.hk/ and use its sign-in form. If verification appears, wait for the user to complete it; do not attempt to bypass verification.
   - Inside the portal, open 'English Builder' (if needed) and click 'Lesson Library'.
   - NEVER click anything inside 'Extended Section' (including 'Extended Listening', 'Extended Reading', 'Extended Speaking', 'Extended Writing', or its 'Start Lesson' button).
   - NEVER click any card whose state contains 'completed' or whose title is in ALREADY COMPLETED ITEMS. Ignore 'Service Hours' or 'Need help? Talk to us.'.
   - When 'LEVEL OF DIFFICULTY' is shown: NEVER click 'Close Popup (X)'. Click 'Challenging' (never 'Easy'), then click 'Start Lessons'.

2. ANSWERING QUESTIONS & FINISHING THE LESSON:
   - Check LESSON PROGRESS ({json.dumps(state["lesson_progress"])}).
   - **CRITICAL RULE WHEN QUESTION IS ALREADY COMPLETE / 'Submit' IS DISABLED:** If 'Submit' has state 'disabled' or 'Next Question' is already visible, the current question is ALREADY complete! **NEVER** click any answer option or 'Submit' again. Your ONLY action must be clicking 'Next Question' (or 'Results' on Student Voice).
   - **CRITICAL RULE WHEN AN OPTION ALREADY HAS 'checked':** If an answer option already has state 'checked' and 'Submit' is enabled, do NOT click the option again — click 'Submit' immediately!
   - **CRITICAL RULE FOR FILL-IN-THE-BLANK:**
     * Preserve the complete answer phrase. If the answer is `slippery slope`, never shorten it to `slippery`.
     * If the sentence has ONE input box, put the ENTIRE word or phrase into that one box, including spaces.
     * Only split a multi-word phrase when the same sentence visibly has MULTIPLE consecutive input boxes. Split across those boxes in reading order.
     * `one_word_only` is only a weak layout hint, not permission to discard words from an answer.
     * Emit one `"fill"` action for EVERY required blank box in the sentence BEFORE clicking `'Submit'`.
   - WHEN ANSWERING A NEW QUESTION ('Submit' is enabled):
     {grounding_rule}
     2. If a question says 'Refer to Text 2' (or 'Text 1' / 'Text 3') and that tab is currently unselected in VISIBLE INTERACTIVE ELEMENTS, click that Text tab first.
     3. Otherwise, select/fill ALL required answers AND click 'Submit' in the SAME "actions" list!
   - ACTION TYPES:
     * Use "action": "click" for radio buttons, multiple-choice <label> options, checkboxes, poll choices, tabs, and buttons.
     * ONLY use "action": "select" when the element's tag is literally "select".
     * Use "action": "fill" for text inputs or textareas (typed character-by-character).
   - CASE C (Current step is 'Student Voice'):
     * If 'Submit' is enabled: click ANY one of the Students' Voices poll options FIRST, followed by clicking 'Submit'.
     * If 'Submit' is disabled: click the 'Results' button!
   - CASE D ('Your Score:' screen is visible): Return status="lesson_finished" so the script clicks 'X' and moves to the next task!
{writing_section}
{thinking_section}
=== LEARNED UI KNOWLEDGE ===
{json.dumps(memory["learned_ui_rules"], ensure_ascii=False)}

=== LEARNED CORRECTIONS FROM GENUINE ERRORS ONLY ===
{json.dumps(memory.get("learned_answer_corrections", [])[-4:], ensure_ascii=False)}
Apply a matching correction and its lightbulb explanation when the same question or concept reappears. Never learn answer content from an intentional miss.

=== ALREADY COMPLETED ITEMS (NEVER CLICK ANY CARD MATCHING THESE) ===
{json.dumps(memory["completed_items"][-15:] if isinstance(memory["completed_items"], list) else memory["completed_items"], ensure_ascii=False)}

=== ACTIONS ALREADY TAKEN THIS SESSION ===
{json.dumps(history[-2:], ensure_ascii=False)}

=== CURRENT SCREEN ===
URL: {state["url"]}
Page Type: {state["page_type"]}
Lesson Banner: {state["lesson_banner"] or "None"}
Headings: {json.dumps(state["headings"])}
Lesson Progress: {json.dumps(state["lesson_progress"])}

{content_section}

=== VISIBLE INTERACTIVE ELEMENTS ===
{json.dumps(prompt_elements, ensure_ascii=False)}

Respond with ONLY valid JSON:
{{
  "task_type": "menu_navigation | true_false | multiple_choice | fill_in_blank | multi_word_blank | dropdown_cloze | student_voice | lesson_finished",
  "evidence_quote": "Exact supporting quote from passage/transcript, or 'N/A' on menus",
  "thought": "Concise reasoning using passage/transcript evidence, word-by-word split if multi-blank, plus next button to press",
  "status": "continue" | "lesson_finished",
  "actions": [
    {{"id": <int>, "action": "click"}},
    {{"id": <int>, "action": "select", "value": "<exact option text>"}},
    {{"id": <int>, "action": "fill", "value": "<answer text>"}}
  ]
}}
Rules:
- TASK-SPECIFIC CHECK: When the question asks for a word FROM THE VIDEO, reproduce the exact spoken word from the transcript, not a synonym. For quantity questions distinguish ordinal positions from totals. For all-of-the-above, test each option independently. Do not invent evidence.
- For vocabulary/word-bank fill-in-the-blank questions, compare the actual sentence meaning against EVERY plausible word and its supplied definition. Do not guess merely because a word is grammatically possible. In a competitive global economy, the ability to adjust to changing conditions means adaptability, not dynamism. Use the strongest semantic fit and respect each-word-once constraints. If two candidates seem plausible, explicitly eliminate the weaker one using the sentence and definitions before choosing.
- For text blanks at the beginning of a sentence or immediately after a period, capitalize the first alphabetic letter of the answer (e.g. Adaptability). Keep original casing for blanks in the middle of a sentence; do not title-case every word.
- For T/F/NG video questions, evaluate each statement independently. Never default every answer to T (or F or NG) due to missing captions. Prefer evidence from transcript, then sampled video frames, then cautious educated inference; explain uncertainty honestly.
- NEVER click any element whose state includes 'disabled' or 'completed'.
- NEVER click anything related to 'Extended Section' or 'Extended Speaking/Listening/Reading/Writing'.
- Never click 'Close Popup (X)' while on 'LEVEL OF DIFFICULTY' or mid-exercise.
"""
    transcript_is_fallback = bool(yt_transcript and yt_transcript.startswith("[CAPTIONS UNAVAILABLE"))
    imgs_to_send = passage_images if (in_question and has_images and (not yt_transcript or transcript_is_fallback or yt_transcript.startswith('[EMBEDDED VIDEO'))) else None
    return call_ollama(prompt, model, images_b64=imgs_to_send, vram_profile=vram_profile, thinking_mode=thinking_mode)


def process_decision(
    model, state, history, memory, cached_images, cached_yt_transcript,
    intentional_miss, is_writing_task, confirmed_used_words, reusable_wrong_words,
    vram_profile, thinking_mode,
):
    """Preserve AI retry validation, response interpretation, and decision trace."""
    decision = decide_next_actions(
        model,
        state,
        history,
        memory,
        cached_images,
        cached_yt_transcript,
        intentional_miss=intentional_miss,
        is_writing_task=is_writing_task,
        confirmed_used_words=confirmed_used_words,
        reusable_wrong_words=reusable_wrong_words,
        vram_profile=vram_profile,
        thinking_mode=thinking_mode,
    )
    # A missing transcript must not turn every T/F/NG blank into an automatic T.
    if cached_yt_transcript.startswith('[CAPTIONS UNAVAILABLE'):
        choices = [a for a in decision.get('actions', [])
                   if a.get('action') == 'select' and str(a.get('value', '')).strip().upper() in ('T','F','NG')]
        thought = str(decision.get('thought', '')).lower()
        unsupported_default = (len(choices) >= 3 and
            len({str(a.get('value')).strip().upper() for a in choices}) == 1 and
            any(word in thought for word in ('default', 'assum', 'no transcript', 'not provided', 'unavailable')))
        if unsupported_default:
            print('[Video Reasoning Guard] Detected uniform answers justified only by missing captions; requesting independent reasoning.')
            try:
                revised = decide_next_actions(
                    model, state, history + [
                        'RETRY: Your last answer gave every dropdown the same value merely because captions were missing. '
                        'That is not evidence. Reassess each statement separately from any supplied video frames, '
                        'the actual question, and relevant subject knowledge. T, F and NG must be selected for '
                        'individual reasons. Do not force artificial diversity; explain every choice.'
                    ], memory, cached_images, cached_yt_transcript,
                    intentional_miss=intentional_miss, is_writing_task=is_writing_task,
                    confirmed_used_words=confirmed_used_words,
                    reusable_wrong_words=reusable_wrong_words,
                    vram_profile=vram_profile, thinking_mode=thinking_mode)
                if isinstance(revised, dict) and revised.get('actions'):
                    decision = revised
            except Exception as retry_exc:
                print(f'[Video Reasoning Guard] Reassessment failed: {retry_exc}')
    # Conservative exact-word verification. Only replace a single fill when the
    # sentence context produces exactly one matching transcript word.
    try:
        from answer_verification import verify_exact_video_word
        decision = verify_exact_video_word(decision, state, cached_yt_transcript,
                                           intentional_miss=intentional_miss)
    except Exception as verify_error:
        print(f"[Answer Verification] Skipped: {verify_error}", flush=True)
    # Persistent decision trace for the unified diagnostic pack.
    # Deliberately omit credentials, browser cookies and full memory/prompt.
    try:
        trace_path = BASE_DIR / 'decision-trace.jsonl'
        trace_path.parent.mkdir(parents=True, exist_ok=True)
        trace = {
            'timestamp': datetime.datetime.now().isoformat(),
            'model': model, 'profile': vram_profile,
            'context': TELEMETRY.last_context,
            'lesson': state.get('lesson_banner'),
            'step': state.get('lesson_progress', {}).get('current_step'),
            'question': (state.get('right_question_pane') or '')[:12000],
            'transcript': cached_yt_transcript[:18000],
            'visible_elements': [
                {k: el.get(k) for k in ('id','tag','text','state','options')}
                for el in state.get('elements', [])
            ],
            'decision': decision,
        }
        with trace_path.open('a', encoding='utf-8') as stream:
            stream.write(json.dumps(trace, ensure_ascii=False, default=str) + '\n')
    except Exception as audit_error:
        print(f'[Decision Trace] Could not write trace: {audit_error}')
    TELEMETRY.last_decision = decision
    TELEMETRY.last_state = state
    task_type = decision.get("task_type", "")
    quote = decision.get("evidence_quote", "")
    if task_type:
        print(f"Task Type: {task_type}")
    if quote and quote != "N/A":
        print(f"Evidence: {quote}")
    print(f"AI Thought: {decision.get('thought', '')}")
    return decision
