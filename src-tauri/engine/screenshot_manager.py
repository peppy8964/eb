from __future__ import annotations
"""Phase 2 extracted functions. Bound to legacy engine globals for behavior compatibility."""

def select_relevant_images(images: list[str], question_text: str, max_images: int) -> list[str]:
    """Use question references to avoid sending every passage slice."""
    if len(images) <= max_images:
        return images
    text_no = TEXT_REF_RE.search(question_text or "")
    if text_no:
        # Text tabs are normally contiguous; retain broad first/middle/last coverage.
        idxs = sorted(set([0, len(images)//2, len(images)-1]))[:max_images]
    else:
        # Preserve top and bottom context, then evenly spaced middle slices.
        idxs = [round(i*(len(images)-1)/(max_images-1)) for i in range(max_images)] if max_images > 1 else [0]
    selected = [images[i] for i in dict.fromkeys(idxs)]
    print(f"[Vision] Selected {len(selected)}/{len(images)} relevant passage image(s).")
    return selected


def clamp_clip(page, clip: dict) -> dict:
    # Browser windows are resizable. page.viewport_size can be stale under CDP.
    try:
        vp = page.evaluate("() => ({width: window.innerWidth, height: window.innerHeight})")
    except Exception:
        vp = page.viewport_size or {"width": 1280, "height": 900}
    vw, vh = max(1, int(vp["width"])), max(1, int(vp["height"]))
    x = max(0, min(vw - 1, int(clip.get("x", 0))))
    y = max(0, min(vh - 1, int(clip.get("y", 0))))
    w = max(1, min(vw - x, int(clip.get("width", max(1, vw // 2)))))
    h = max(1, min(vh - y, int(clip.get("height", vh - y))))
    return {"x": x, "y": y, "width": w, "height": h}


def get_left_pane_clip(page) -> dict:
    try:
        vp = page.evaluate("() => ({width: window.innerWidth, height: window.innerHeight})")
    except Exception:
        vp = page.viewport_size or {"width": 1280, "height": 900}
    default_clip = clamp_clip(
        page,
        {"x": 0, "y": min(145, int(vp["height"] * 0.18)), "width": int(vp["width"] * 0.50), "height": max(1, vp["height"] - min(150, int(vp["height"] * 0.2)))},
    )
    for f in page.frames:
        if "youtube" in (f.url or "").lower():
            continue
        try:
            frame_offset_x = 0.0
            frame_offset_y = 0.0
            if f != page.main_frame:
                fe = f.frame_element()
                fbox = fe.bounding_box()
                if not fbox or fbox["width"] < 200 or fbox["height"] < 150:
                    continue
                frame_offset_x = fbox["x"]
                frame_offset_y = fbox["y"]

            rect = f.evaluate("""
            () => {
                const vw = window.innerWidth || 1280;
                const el = document.querySelector('[name="resource"], .c_resource-body')
                    || Array.from(document.querySelectorAll('view')).find(v => {
                        const r = v.getBoundingClientRect();
                        return r.width > 200 && r.width < vw * 0.65 && (r.left + r.width * 0.5) < vw * 0.52;
                    });
                if (!el) return null;
                const r = el.getBoundingClientRect();
                if (r.width < 150 || r.height < 140) return null;
                return { x: r.left, y: r.top, width: r.width, height: r.height };
            }
            """)
            if rect:
                return clamp_clip(
                    page,
                    {
                        "x": frame_offset_x + rect["x"],
                        "y": frame_offset_y + rect["y"],
                        "width": rect["width"],
                        "height": rect["height"],
                    },
                )
        except Exception:
            continue
    return default_clip


def find_left_scroll_target(page) -> tuple[object | None, dict, dict | None]:
    default_clip = get_left_pane_clip(page)

    best_candidate = None
    best_max_scroll = -1

    for f in page.frames:
        if "youtube" in (f.url or "").lower():
            continue
        try:
            frame_offset_x = 0.0
            frame_offset_y = 0.0
            if f != page.main_frame:
                fe = f.frame_element()
                box = fe.bounding_box()
                if not box or box["width"] < 180 or box["height"] < 150:
                    continue
                frame_offset_x = box["x"]
                frame_offset_y = box["y"]

            info = f.evaluate(SCROLL_PROBE_JS, {"mode": "inspect"})
            if info:
                max_scroll = info["scrollHeight"] - info["clientHeight"]
                if max_scroll > best_max_scroll:
                    best_max_scroll = max_scroll
                    r = info["rect"]
                    clip = clamp_clip(
                        page,
                        {
                            "x": frame_offset_x + r["x"],
                            "y": frame_offset_y + r["y"],
                            "width": r["width"],
                            "height": r["height"],
                        },
                    ) if r else default_clip
                    best_candidate = (f, clip, info)
        except Exception:
            continue

    if best_candidate:
        return best_candidate
    return None, default_clip, None


def _safe_passage_screenshot(page, clip: dict, quality: int = 74) -> bytes | None:
    # A transient Patchright screenshot timeout must not terminate the engine.
    try:
        return page.screenshot(type="jpeg", quality=quality, clip=clip, timeout=12000,
                               animations="disabled", caret="hide")
    except Exception as exc:
        print(f"[Passage Capture] Clipped screenshot failed: {type(exc).__name__}: {exc}")
    try:
        # Retry without a clip in case the viewport/iframe geometry changed.
        return page.screenshot(type="jpeg", quality=quality, timeout=12000,
                               animations="disabled", caret="hide")
    except Exception as exc:
        print(f"[Passage Capture] Retry failed; continuing with DOM passage text: {type(exc).__name__}: {exc}")
        return None


def capture_passage_with_natural_scroll(page, kinematics: HumanKinematics) -> list[str]:
    capture_started = time.perf_counter()
    ensure_foreground_focus(page)
    wait_for_passage_ready(page)
    target_frame, clip, info = find_left_scroll_target(page)

    pane_x = clip["x"] + clip["width"] * random.uniform(0.32, 0.68)
    pane_y = clip["y"] + clip["height"] * random.uniform(0.32, 0.68)
    kinematics.move_to(page, pane_x, pane_y)

    if not target_frame or not info:
        raw = _safe_passage_screenshot(page, clip, quality=70)
        print(f"[Performance] Single passage capture: {time.perf_counter()-capture_started:.2f}s")
        return [base64.b64encode(raw).decode("ascii")] if raw else []

    if info["scrollTop"] > 5:
        kinematics.smooth_wheel_scroll(page, -(info["scrollTop"] + 300))
        time.sleep(0.1)
        info = target_frame.evaluate(SCROLL_PROBE_JS, {"mode": "set_top"})

    images: list[str] = []
    # Capture until the actual bottom. 64 is a runaway safeguard, not a normal limit.
    max_slices = 64
    last_top = -1
    stagnant_rounds = 0

    for _idx in range(1, max_slices + 1):
        info = target_frame.evaluate(SCROLL_PROBE_JS, {"mode": "inspect"})
        if not info:
            break

        current_top = int(info.get("scrollTop", 0))
        stagnant_rounds = stagnant_rounds + 1 if current_top == last_top else 0
        last_top = current_top

        raw = _safe_passage_screenshot(page, clip, quality=74)
        if raw is None:
            print("[Passage Capture] Screenshot unavailable; ending capture safely.")
            break
        encoded = base64.b64encode(raw).decode("ascii")
        if not images or encoded != images[-1]:
            images.append(encoded)
            print(f"   -> Captured passage slice {len(images)} (depth={info['pct']}%)")

        if info["atBottom"]:
            print(f"   -> Full passage reached at depth={info['pct']}%.")
            break

        prev_top = current_top
        # 18% overlap prevents lines at viewport boundaries from being omitted.
        step_px = max(220, int(info["clientHeight"] * 0.82))
        kinematics.smooth_wheel_scroll(page, step_px)
        time.sleep(0.14)
        after = target_frame.evaluate(SCROLL_PROBE_JS, {"mode": "inspect"})

        # Some Wiseman panes ignore wheel events; force their DOM scroll position.
        if stagnant_rounds >= 2 or not after or (after["scrollTop"] - prev_top) < 25:
            target_frame.evaluate(SCROLL_PROBE_JS, {"mode": "scroll_by", "delta": step_px})
            time.sleep(0.10)
    else:
        print(f"[Passage Capture Warning] Reached {max_slices} slices before the pane reported its bottom.")

    info = target_frame.evaluate(SCROLL_PROBE_JS, {"mode": "inspect"})
    if info and info["scrollTop"] > 5:
        kinematics.smooth_wheel_scroll(page, -(info["scrollTop"] + 300))
        time.sleep(0.1)
        target_frame.evaluate(SCROLL_PROBE_JS, {"mode": "set_top"})

    print(f"[Performance] Passage capture: {len(images)} slices in {time.perf_counter()-capture_started:.2f}s")
    return images

