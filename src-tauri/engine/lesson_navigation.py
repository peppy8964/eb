"""Extracted LMS navigation helpers. Bound to live orchestrator globals at runtime."""
from __future__ import annotations

def is_difficulty_modal_open(state: dict) -> bool:
    body_lower = state.get("full_page_fallback", "").lower()
    if "level of difficulty" in body_lower:
        return True
    el_texts = {(el.get("text") or "").strip().lower() for el in state.get("elements", [])}
    if "challenging" in el_texts or "easy" in el_texts:
        return True
    if state.get("page_type") != "skill_list" and ("start lessons" in el_texts or "start lesson" in el_texts):
        return True
    return False


def handle_difficulty_modal(
    page,
    state: dict,
    frame_map: dict,
    kinematics: HumanKinematics,
) -> bool:
    if not is_difficulty_modal_open(state):
        return False

    ensure_foreground_focus(page)
    challenging_el = next(
        (e for e in state["elements"] if e.get("text", "").strip().lower() == "challenging"),
        None,
    )
    if challenging_el and not any(k in challenging_el.get("state", "") for k in ("active", "selected", "highlighted", "checked")):
        frame = frame_map.get(challenging_el["id"])
        if frame:
            try:
                kinematics.click_locator(page, frame.locator(f'[data-ai-id="{challenging_el["id"]}"]').first)
                print("   -> [Difficulty Modal] Selected 'Challenging'")
                time.sleep(random.uniform(0.30, 0.55))
            except Exception:
                pass

    start_el = next(
        (
            e for e in state["elements"]
            if e.get("text", "").strip().lower() in ("start lessons", "start lesson")
            and "disabled" not in e.get("state", "")
        ),
        None,
    )
    if start_el:
        frame = frame_map.get(start_el["id"])
        if frame:
            try:
                kinematics.click_locator(page, frame.locator(f'[data-ai-id="{start_el["id"]}"]').first)
                print(f"   -> [Difficulty Modal] Clicked '{start_el['text']}'")
                return True
            except Exception:
                pass
    return False


def manage_submenu_navigation(
    page,
    state: dict,
    frame_map: dict,
    kinematics: HumanKinematics,
    memory: dict,
    active_theme: str,
    session_completed: set[str],
    bounce_counter: dict | None = None,
) -> tuple[bool, str]:
    ptype = state.get("page_type", "")
    if ptype not in ("theme_list", "module_list"):
        return False, ""

    cards = None
    for _ in range(6):
        try:
            cards = page.evaluate(INSPECT_MENU_CARDS_JS, ptype)
        except Exception:
            cards = []
        if cards:
            break
        time.sleep(0.35)

    if not cards:
        return False, ""

    completed_norms = get_completed_title_set(memory, session_completed)
    if ptype == "theme_list":
        ambiguous = set(memory.get("ambiguous_legacy_parents", []))
        completed_norms -= ambiguous
    headings = [h.strip() for h in state.get("headings", []) if str(h).strip()]
    usable_heading = next((h for h in headings if normalize_item_title(h) not in
                           ("module_list", "theme_list", "select module", "select theme", "lesson library", "modules", "topics")), "")
    effective_theme = (active_theme or usable_heading) if ptype == "module_list" else ""
    theme_ctx = effective_theme

    evaluated_cards: list[dict] = []
    for c in cards:
        lock_key = _canonical_item_key(" :: ".join(x for x in (effective_theme, c["title"]) if x))
        remembered_locked, remembered_date = is_item_locked(memory, lock_key, c["title"])
        quarantined, retry_at, _ = is_learning_item_quarantined(memory, lock_key, c["title"])
        if quarantined and not remembered_locked:
            remembered_locked, remembered_date = True, retry_at
        if c.get("locked"):
            release_iso = _parse_release_date(c.get("releaseDate", "") or state.get("full_page_fallback", ""))
            remember_locked_item(memory, lock_key, release_iso, c.get("releaseDate", "") or "Locked card")
            remembered_locked, remembered_date = True, release_iso or (datetime.date.today() + datetime.timedelta(days=1)).isoformat()
        hierarchy_level = "theme" if ptype == "theme_list" else "module"
        done = bool(c.get("domCompleted")) or is_title_completed(
            c["title"], completed_norms, active_theme=theme_ctx, level=hierarchy_level
        )
        if ptype == "theme_list" and is_theme_verified_complete(memory, c["title"], session_completed):
            done = True
        evaluated_cards.append({**c, "done": done, "locked_until": remembered_date if remembered_locked else ""})

    header_label = effective_theme or (headings[0] if headings else ptype)
    summary_str = " | ".join(
        f"{c['title']}: {('Locked until ' + c['locked_until']) if c.get('locked_until') else ('Done (skipped)' if c['done'] else 'Pending')}"
        for c in evaluated_cards
    )
    print(f"\n[{'Submenu' if ptype == 'module_list' else 'Topic'} Check] {header_label} -> {summary_str}")

    pending = [c for c in evaluated_cards if not c["done"] and not c.get("locked_until")]
    locked_pending = [c for c in evaluated_cards if not c["done"] and c.get("locked_until")]

    if not pending and locked_pending:
        nearest = min(c["locked_until"] for c in locked_pending)
        print(f"[Locked] All remaining cards are unavailable until at least {nearest}; leaving this screen without marking it complete.")
        if ptype == "module_list":
            if effective_theme:
                release_dates = [c["locked_until"][:10] for c in locked_pending
                                 if re.fullmatch(r"\d{4}-\d{2}-\d{2}", c["locked_until"][:10])]
                if release_dates:
                    remember_locked_item(memory, effective_theme, min(release_dates), "All remaining modules unavailable")
                else:
                    quarantine_learning_item(memory, effective_theme, "modules_unavailable", hours=1)
            try:
                lib_loc = page.locator("a, button, div, span").filter(has_text=re.compile(r"^\s*Lesson Library\s*$", re.I)).first
                if lib_loc.count() > 0:
                    kinematics.click_locator(page, lib_loc)
                    return True, ""
            except Exception:
                pass
        if ptype == "module_list":
            try:
                page.go_back(timeout=10000)
                return True, ""
            except Exception:
                pass
        return False, ""

    if not pending:
        if ptype == "module_list":
            print(f"[Full Check Passed] All {len(evaluated_cards)} submenus in '{header_label}' are completed! Avoiding it.")
            if effective_theme and normalize_item_title(effective_theme) != "module_list":
                record_verified_theme(memory, effective_theme, evaluated_cards, session_completed)

            lib_el = next(
                (e for e in state["elements"] if e.get("text", "").strip().lower() == "lesson library"),
                None,
            )
            if lib_el:
                frame = frame_map.get(lib_el["id"])
                if frame:
                    try:
                        kinematics.click_locator(page, frame.locator(f'[data-ai-id="{lib_el["id"]}"]').first)
                        print("   -> Returning to 'Lesson Library' to pick next uncompleted Topic...")
                        return True, ""
                    except Exception:
                        pass
            try:
                lib_loc = page.locator("a, button, div, span").filter(has_text=re.compile(r"^\s*Lesson Library\s*$", re.I)).first
                if lib_loc.count() > 0:
                    kinematics.click_locator(page, lib_loc)
                    print("   -> Returning to 'Lesson Library' to pick next uncompleted Topic...")
                    return True, ""
            except Exception:
                pass
        else:
            kinematics.smooth_wheel_scroll(page, 550)
            print("   -> All visible Topics in view are completed; scrolling for more...")
            return True, ""

        if ptype == "module_list":
            try:
                page.go_back(timeout=10000)
                return True, ""
            except Exception:
                pass
        return False, ""

    pending.sort(key=lambda c: (c["y"], c["x"]), reverse=True)
    chosen = pending[0]
    if ptype == "theme_list" and is_theme_verified_complete(memory, chosen["title"], session_completed):
        print(f"[Click Guard] Rejected completed theme: '{chosen['title']}'.")
        return True, ""
    if bounce_counter is not None:
        guard_key = (ptype, _canonical_item_key(" :: ".join(
            x for x in (effective_theme, chosen["title"]) if x)))
        old_count, old_progress = bounce_counter.get(guard_key, (0, -1))
        count = old_count + 1 if old_progress == len(session_completed) else 1
        bounce_counter[guard_key] = (count, len(session_completed))
        if count >= 3:
            quarantine_learning_item(memory, guard_key[1], "reentry_without_progress", hours=1)
            print(f"[Loop Guard] Skipping repeatedly reopened {guard_key[1]!r} with no new completion.")
            return True, ""
    loc = page.locator(f'[data-menu-nav="{chosen["navIndex"]}"]').first
    if loc.count() > 0:
        try:
            kinematics.click_locator(page, loc)
            print(f"   -> Opening next pending {'submenu' if ptype == 'module_list' else 'topic'}: '{chosen['title']}'")
            return True, chosen["title"]
        except Exception as e:
            print(f"   -> Failed clicking '{chosen['title']}': {e}")

    return False, ""


def manage_module_skills(
    page,
    state: dict,
    frame_map: dict,
    kinematics: HumanKinematics,
    memory: dict,
    active_theme: str,
    active_module: str,
    session_verified_skills: set[str],
    session_completed: set[str],
) -> tuple[bool, str]:
    if "select_skill" not in state["url"].lower():
        return False, ""

    # Hard gate: the page heading is more reliable than individual card DOM structure.
    # This runs before assigning or clicking any skill navigation target.
    page_evidence = " ".join(
        x for x in [
            " ".join(state.get("headings", [])),
            state.get("full_page_fallback", ""),
            active_module,
        ] if x
    )
    release_iso = _parse_release_date(page_evidence)
    if release_iso:
        try:
            release_day = datetime.date.fromisoformat(release_iso)
        except ValueError:
            release_day = None
        if release_day and datetime.date.today() < release_day:
            module_label = active_module or next(
                (h for h in state.get("headings", []) if "release date" in h.lower()),
                "Locked module",
            )
            for skill_name in ("Listening", "Reading", "Speaking", "Writing"):
                key = f"{active_theme}::{module_label}::{skill_name}"
                remember_locked_item(memory, key, release_iso, page_evidence)
            remember_locked_item(memory, f"{active_theme}::{module_label}", release_iso, page_evidence)
            print(f"[Release Gate] '{module_label}' is unavailable until {release_iso}. No skill card will be clicked.")
            try:
                lib_loc = page.locator("a, button, div, span").filter(
                    has_text=re.compile(r"^\s*Lesson Library\s*$", re.I)
                ).first
                if lib_loc.count() > 0:
                    kinematics.click_locator(page, lib_loc)
                    return True, ""
            except Exception as exc:
                print(f"[Release Gate] Lesson Library navigation failed: {exc}")
            try:
                page.go_back(wait_until="domcontentloaded", timeout=10000)
                return True, ""
            except Exception:
                return False, ""

    try:
        info = page.evaluate(INSPECT_SKILL_CARDS_JS)
    except Exception:
        return False, ""

    if not info or not info.get("skills"):
        return False, ""

    mod_name = active_module or (state["headings"][0] if state["headings"] else "Current Module")
    skills_info = info["skills"]

    completed_norms = get_completed_title_set(memory, session_completed)
    effective_status: list[tuple[str, bool, str, bool]] = []
    for item in skills_info:
        sname = item["name"]
        mod_skill_key = f"{active_theme}::{mod_name}::{sname}"
        # Session-completed skills are authoritative for this run, even if LMS
        # menu badges have not refreshed yet. Do not reopen just to verify.
        completed_this_run = any(
            _canonical_item_key(key) == _canonical_item_key(mod_skill_key)
            for key in session_completed
        )
        remembered_locked, release_date = is_item_locked(memory, mod_skill_key)
        quarantined, retry_after, quarantine_reason = is_learning_item_quarantined(memory, mod_skill_key)
        if item.get("locked"):
            release_iso = _parse_release_date(state.get("full_page_fallback", ""))
            remember_locked_item(memory, mod_skill_key, release_iso, state.get("full_page_fallback", ""))
            remembered_locked, release_date = True, release_iso or (datetime.date.today() + datetime.timedelta(days=1)).isoformat()
        done = (bool(item["completed"]) or completed_this_run or
                _canonical_item_key(mod_skill_key) in {_canonical_item_key(k) for k in session_verified_skills} or
                is_title_completed(sname, completed_norms, active_theme=active_theme,
                                   active_module=mod_name, level="skill"))
        unavailable = remembered_locked or quarantined
        badge_label = "Completed" if done else (("Locked until " + release_date) if remembered_locked else (("Quarantined until " + retry_after + " · " + quarantine_reason) if quarantined else item.get("badge", "New")))
        effective_status.append((sname, done, badge_label, unavailable))

    status_line = " | ".join(f"{name}: {badge}" for name, _, badge, _ in effective_status)
    print(f"\n[Module 4-Skill Check] {mod_name} -> {status_line}")

    next_skill = next((name for name, done, _, locked in effective_status if not done and not locked), None)

    if next_skill:
        loc = page.locator(f'[data-skill-nav="{next_skill}"]').first
        if loc.count() > 0:
            try:
                live_locked = loc.evaluate(r"""el => {
                    let cur = el;
                    for (let i = 0; i < 8 && cur; i++, cur = cur.parentElement) {
                        const text = (cur.innerText || '').replace(/\s+/g, ' ');
                        if (/\b(?:locked|blocked)\b/i.test(text)) return true;
                        if (cur.querySelector && cur.querySelector('[class*="lock" i], [aria-label*="lock" i], [title*="lock" i]')) return true;
                    }
                    return false;
                }""")
                if live_locked:
                    release_iso = _parse_release_date(page_evidence)
                    key = f"{active_theme}::{mod_name}::{next_skill}"
                    remember_locked_item(memory, key, release_iso, page_evidence)
                    print(f"   -> BLOCKED stale skill click: '{next_skill}' is locked.")
                    return True, ""
                kinematics.click_locator(page, loc)
                print(f"   -> Starting next uncompleted task: '{next_skill}'")
                return True, next_skill
            except Exception as e:
                print(f"   -> Failed clicking '{next_skill}' card: {e}")
        return False, ""

    if any(locked and not done for _, done, _, locked in effective_status):
        print(f"[Unavailable] No currently actionable skill remains in '{mod_name}'. Returning without marking it complete.")
        parent_key = _canonical_item_key(" :: ".join(x for x in (active_theme, mod_name) if x))
        dates = [is_item_locked(memory, f"{active_theme}::{mod_name}::{name}")[1]
                 for name, done, _, unavailable in effective_status if unavailable and not done]
        dates = [d for d in dates if re.fullmatch(r"\d{4}-\d{2}-\d{2}", d)]
        if dates:
            remember_locked_item(memory, parent_key, min(dates), "Remaining skills locked")
        else:
            quarantine_learning_item(memory, parent_key, "skills_unavailable", hours=1)
        try:
            back_loc = page.locator("a, button").filter(has_text=re.compile(r"Back to Modules", re.I)).first
            if back_loc.count() > 0:
                kinematics.click_locator(page, back_loc)
                return True, ""
        except Exception:
            pass
        return False, ""
    print(f"[Full Check Passed] All {len(effective_status)} discovered skills completed for '{mod_name}'!")
    full_mod_tag = " :: ".join(x for x in (active_theme, mod_name) if x)
    record_completed(
        memory,
        list(dict.fromkeys([full_mod_tag or mod_name] +
             ([" :: ".join(x for x in (active_theme, state["headings"][0]) if x)]
              if state.get("headings") and normalize_item_title(state["headings"][0]) != normalize_item_title(mod_name)
              else []))),
        session_completed=session_completed,
    )

    back_el = next(
        (e for e in state["elements"] if "back to modules" in e.get("text", "").lower()),
        None,
    )
    if back_el:
        frame = frame_map.get(back_el["id"])
        if frame:
            try:
                kinematics.click_locator(page, frame.locator(f'[data-ai-id="{back_el["id"]}"]').first)
                print("   -> Moving on to next module via 'Back to Modules'...")
                return True, ""
            except Exception:
                pass

    try:
        back_loc = page.locator("a, button").filter(has_text=re.compile(r"Back to Modules", re.I)).first
        if back_loc.count() > 0:
            kinematics.click_locator(page, back_loc)
            print("   -> Moving on to next module via 'Back to Modules'...")
            return True, ""
    except Exception:
        pass

    return False, ""


def is_student_voice_terminal(state: dict) -> bool:
    """Final blank survey: recognize visible question tabs when progressSteps is empty."""
    if is_score_screen(state):
        return False
    prog = state.get("lesson_progress") or {}
    current = str(prog.get("current_step") or "").lower()
    if "student voice" in current:
        return True
    els = state.get("elements") or []
    # A real question has question content/answer controls. The observed Student
    # Voice page contains only numbered tabs, Dictionary, Submit and Previous.
    labels = [str(e.get("text") or "").strip() for e in els]
    numbered = [(int(t), e) for t, e in zip(labels, els)
                if t.isdigit() and e.get("tag") == "button"]
    if len(numbered) < 3:
        return False
    last_number = max(n for n, _ in numbered)
    if last_number < 3 or not any(n == last_number and "highlighted" in e.get("state", "") for n, e in numbered):
        return False
    if not any(t.lower().startswith("submit") for t in labels):
        return False
    if not any(t.lower().startswith("previous question") for t in labels):
        return False
    if any(t.lower().startswith(("next question", "results")) for t in labels):
        return False
    if any(e.get("tag") in ("select", "textarea", "input:text") or e.get("is_answer_option") for e in els):
        return False
    pane = str(state.get("right_question_pane") or "").strip().lower()
    # Allow the toolbar text, but not an actual exercise prompt.
    if any(word in pane for word in ("refer to text", "choose the", "following statements", "complete the", "what is", "which of")):
        return False
    print(f"[Student Voice] Final numbered tab {last_number} highlighted, no question or answer controls.")
    return True


def _lesson_overlay_evidence(page, lesson_banner: str = "") -> dict:
    """A score screen is an open lesson even when normal question controls disappeared."""
    banner_tail=(lesson_banner or "").split("::")[-1].strip().lower()
    frames=[]; strong_open=False; score_open=False
    for idx,frame in enumerate(page.frames):
        try:
            ev=frame.evaluate(r"""banner=>{
                const vis=e=>{if(!e)return false;const r=e.getBoundingClientRect(),s=getComputedStyle(e);return r.width>8&&r.height>8&&s.display!=='none'&&s.visibility!=='hidden'&&s.opacity!=='0'};
                const body=(document.body?.innerText||'').replace(/\s+/g,' ').trim();
                const score=/\bYour Score\s*:?\s*\d*%?/i.test(body)||/\bEXCELLENT!\b/i.test(body);
                const exercise=/\bSubmit\b|\bDictionary\b|\bQ\d+\b/i.test(body);
                const bannerMatch=Boolean(banner&&body.toLowerCase().includes(banner));
                const explicit=[...document.querySelectorAll('[class*="lesson-overlay" i],[class*="course-overlay" i],[role="dialog"]')].some(vis);
                const close=[...document.querySelectorAll('.overlay-close,.modal-close,button[aria-label*="close" i],[title*="close" i]')].some(vis);
                return {bodySample:body.slice(0,300),score,exercise,bannerMatch,explicit,close,open:score||explicit||(close&&(exercise||score))||(bannerMatch&&(exercise||score))};
            }""",banner_tail)
            ev["frame_index"]=idx;ev["url"]=frame.url;frames.append(ev)
            strong_open=strong_open or bool(ev.get("open"));score_open=score_open or bool(ev.get("score"))
        except Exception: pass
    return {"open":strong_open,"score":score_open,"frames":frames}


def _overlay_still_open(page, lesson_banner: str = "") -> bool:
    return bool(_lesson_overlay_evidence(page,lesson_banner).get("open"))


def _click_score_screen_x_by_position(page) -> bool:
    """Target the conspicuous top-right X shown on score screens, including non-semantic div/svg controls."""
    for frame in page.frames:
        try:
            point=frame.evaluate(r"""()=>{
                const vis=e=>{const r=e.getBoundingClientRect(),s=getComputedStyle(e);return r.width>=18&&r.height>=18&&s.display!=='none'&&s.visibility!=='hidden'};
                const W=window.innerWidth,H=window.innerHeight;
                const els=[...document.querySelectorAll('button,a,div,span,svg,path,[role="button"],[onclick]')];
                const scored=[];
                for(const e of els){if(!vis(e))continue;const r=e.getBoundingClientRect();const txt=((e.innerText||e.textContent||'')+' '+(e.getAttribute('aria-label')||'')+' '+(e.getAttribute('title')||'')).trim();
                    const cross=/^(x|×|✕|close)$/i.test(txt)||/close/i.test(txt)||e.matches('[class*="close" i],[id*="close" i]');
                    const topRight=r.left>W*.72&&r.top<H*.28; const compact=r.width<100&&r.height<100;
                    if(cross&&topRight&&compact)scored.push({x:r.left+r.width/2,y:r.top+r.height/2,score:(r.left/W)*3-(r.top/H)+(txt?2:0)});
                }
                scored.sort((a,b)=>b.score-a.score);return scored[0]||null;
            }""")
            if point:
                frame.locator('body').press('Escape') if False else None
                page.mouse.click(float(point['x']),float(point['y']))
                return True
        except Exception: pass
    return False


def close_overlay_and_exit(page, state: dict, frame_map: dict, kinematics: HumanKinematics) -> bool:
    ensure_foreground_focus(page);banner=state.get("lesson_banner","")
    evidence=_lesson_overlay_evidence(page,banner)
    if not evidence.get("open"):
        # Do not claim success merely because ordinary question controls vanished on the score screen.
        if is_score_screen(state):
            evidence["open"]=True;evidence["score"]=True
        else:
            print("   -> Lesson was already closed.");return True
    candidates=[]
    for el in state.get("elements",[]):
        label=el.get("text","")
        if any(x in label.lower() for x in ("close popup","close","×","✕")):
            frame=frame_map.get(el.get("id"))
            if frame:candidates.append((label or "close",frame.locator(f'[data-ai-id="{el["id"]}"]').first))
    selectors=(".overlay-close:visible",".modal-close:visible","button[aria-label*='close' i]:visible","[role='button'][aria-label*='close' i]:visible","[class*='close' i]:visible","[id*='close' i]:visible","text=/^[×✕X]$/")
    for frame in page.frames:
        for sel in selectors:
            try:
                loc=frame.locator(sel).first
                if loc.count()>0 and loc.is_visible(timeout=250):candidates.append((sel,loc))
            except Exception:pass
    for label,loc in candidates:
        for method in ("normal","force","dom"):
            try:
                if method=="normal":loc.click(timeout=1200)
                elif method=="force":loc.click(force=True,timeout=1200)
                else:loc.evaluate("el=>{el.dispatchEvent(new MouseEvent('mousedown',{bubbles:true}));el.dispatchEvent(new MouseEvent('mouseup',{bubbles:true}));el.click();}")
                for _ in range(12):
                    time.sleep(.15)
                    if not _overlay_still_open(page,banner):print(f"   -> Verified score/lesson closed via {method} click on '{label}'.");return True
            except Exception:pass
    if evidence.get("score") and _click_score_screen_x_by_position(page):
        for _ in range(15):
            time.sleep(.15)
            if not _overlay_still_open(page,banner):print("   -> Verified score screen closed via top-right X coordinates.");return True
    # Last-resort key handling used by many modal libraries.
    try:
        page.keyboard.press("Escape");time.sleep(.5)
        if not _overlay_still_open(page,banner):print("   -> Verified lesson closed with Escape.");return True
    except Exception:pass
    print("[Close Guard] Score/lesson screen remains open; local lesson state will be preserved.")
    return False


