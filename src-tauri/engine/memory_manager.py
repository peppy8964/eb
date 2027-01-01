from __future__ import annotations
def normalize_item_title(text: str) -> str:
    if not text:
        return ""
    s = re.sub(r"\s*->.*$", "", text)
    s = LESSONS_SUFFIX_RE.sub("", s)
    s = re.sub(r"\b(completed|new|passed|submitted|release|expiry)\b", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\b\d{1,3}%\b", "", s)
    s = re.sub(r"\s+", " ", s).strip().lower()
    return s


def _canonical_item_key(raw: str) -> str:
    """Normalize each hierarchy component without conflating parent and child records."""
    return " :: ".join(normalize_item_title(part) for part in str(raw).split("::") if normalize_item_title(part))


def _split_completion_key(raw: str) -> list[str]:
    return [normalize_item_title(p) for p in str(raw).split("::") if normalize_item_title(p)]


def get_completed_title_set(memory: dict, extra_completed: set[str] | None = None) -> set[str]:
    """Return only exact completion keys. Never flatten descendants into parent titles."""
    done: set[str] = set()
    raw_items = list(memory.get("completed_items", []))
    if extra_completed:
        raw_items.extend(extra_completed)
    for raw in raw_items:
        parts = _split_completion_key(raw)
        if not parts:
            continue
        done.add(" :: ".join(parts))
    return done


def is_title_completed(
    title: str,
    completed_norms: set[str],
    active_theme: str = "",
    active_module: str = "",
    level: str = "auto",
) -> bool:
    """Check completion at the current hierarchy level only.

    theme card: Theme
    module card: Theme :: Module
    skill card: Theme :: Module :: Skill
    lesson: Theme :: Module :: Skill :: Lesson
    """
    title_norm = normalize_item_title(title)
    if len(title_norm) < 4:
        return False
    theme_norm = normalize_item_title(active_theme)
    module_norm = normalize_item_title(active_module)
    if level == "theme" or (level == "auto" and not theme_norm):
        # A parent topic is complete only when that exact top-level key was recorded.
        return f"theme :: {title_norm}" in completed_norms
    if level == "module" or (level == "auto" and theme_norm and not module_norm):
        if not theme_norm:
            return title_norm in completed_norms or any(
                k.endswith(" :: " + title_norm) and k.count(" :: ") == 1 for k in completed_norms
            )
        return f"{theme_norm} :: {title_norm}" in completed_norms
    if level == "skill" or module_norm:
        if not module_norm:
            return False
        if not theme_norm:
            suffix = f"{module_norm} :: {title_norm}"
            return suffix in completed_norms or any(
                k.endswith(" :: " + suffix) and k.count(" :: ") == 2 for k in completed_norms
            )
        return f"{theme_norm} :: {module_norm} :: {title_norm}" in completed_norms
    return False


def migrate_legacy_completion_memory(data: dict) -> bool:
    """Remove no records, but flag ambiguous bare parents so they are not trusted blindly."""
    items = [str(x).strip() for x in data.get("completed_items", []) if str(x).strip()]
    scoped_parts = {_split_completion_key(x)[0] for x in items if "::" in x and _split_completion_key(x)}
    ambiguous = sorted({normalize_item_title(x) for x in items if "::" not in x and normalize_item_title(x) in scoped_parts})
    previous = data.get("ambiguous_legacy_parents", [])
    data["ambiguous_legacy_parents"] = ambiguous
    return previous != ambiguous


def sync_progress_registry(memory: dict) -> bool:
    """Build the display registry from authoritative, persisted completion keys.

    Preserve any existing registry metadata and do not infer completions from
    ambiguous bare legacy labels.
    """
    registry = memory.setdefault("progress_registry", {"themes": {}})
    themes = registry.setdefault("themes", {})
    before = json.dumps(registry, sort_keys=True, ensure_ascii=False)
    for raw in memory.get("completed_items", []):
        key = str(raw).strip()
        parts = [part.strip() for part in key.split("::")]
        if parts[0].upper() == "THEME" and len(parts) == 2 and parts[1]:
            theme = themes.setdefault(parts[1], {"name": parts[1], "completed": False, "modules": {}})
            theme["completed"] = True
        elif len(parts) >= 2 and all(parts[:2]):
            theme_name, module_name = parts[:2]
            theme = themes.setdefault(theme_name, {"name": theme_name, "completed": False, "modules": {}})
            module = theme.setdefault("modules", {}).setdefault(module_name, {"name": module_name, "completed": False, "tasks": {}})
            if len(parts) >= 3 and parts[2]:
                task = " :: ".join(parts[2:])
                module.setdefault("tasks", {})[task] = True
            elif len(parts) == 2:
                module["completed"] = True
    return json.dumps(registry, sort_keys=True, ensure_ascii=False) != before


def load_memory() -> dict:
    if MEMORY_FILE.exists():
        data = json.loads(MEMORY_FILE.read_text(encoding="utf-8"))
        cleaned = [
            r for r in data.get("learned_ui_rules", [])
            if "ONLY select 'Reading'" not in r
            and "ANY uncompleted skill card" not in r
            and "overlay-close" not in r
            and "Q1-Q12" not in r
        ]
        for r in DEFAULT_RULES:
            if r not in cleaned:
                cleaned.append(r)
        data["learned_ui_rules"] = cleaned
        data.setdefault("completed_items", [])
        data.setdefault("theme_verification", {})
        data.setdefault("learned_answer_corrections", [])
        migrate_legacy_completion_memory(data)
        if sync_progress_registry(data):
            save_memory(data)
        data.setdefault("lesson_log", [])
        data.setdefault("selected_model", PREFERRED_MODEL)
        data.setdefault("theme_mode", "light")
        data.setdefault("vram_profile", DEFAULT_VRAM_PROFILE)
        data.setdefault("locked_items", {})
        data.setdefault("quarantined_actions", {})
        data.setdefault("quarantined_items", {})
        data.setdefault("adaptive_context", True)
        data.setdefault("thinking_mode", False)
        data.setdefault("first_launch_complete", False)
        data.setdefault("wiseman_login_name", "")
        data.setdefault("wiseman_password_dpapi", "")
        profile = data.setdefault(
            "student_profile",
            {
                "typing_wpm_mean": random.randint(52, 72),
                "reading_wpm_mean": random.randint(275, 340),
                "incorrect_rate_pct": DEFAULT_INCORRECT_RATE,
            },
        )
        profile.setdefault("incorrect_rate_pct", DEFAULT_INCORRECT_RATE)
        return data

    return {
        "learned_ui_rules": list(DEFAULT_RULES),
        "completed_items": [],
        "progress_registry": {"themes": {}},
        "theme_verification": {},
        "learned_answer_corrections": [],
        "ambiguous_legacy_parents": [],
        "lesson_log": [],
        "selected_model": PREFERRED_MODEL,
        "theme_mode": "light",
        "vram_profile": DEFAULT_VRAM_PROFILE,
        "locked_items": {},
        "quarantined_actions": {},
        "quarantined_items": {},
        "adaptive_context": True,
        "thinking_mode": False,
        "first_launch_complete": False,
        "wiseman_login_name": "",
        "wiseman_password_dpapi": "",
        "student_profile": {
            "typing_wpm_mean": random.randint(52, 72),
            "reading_wpm_mean": random.randint(275, 340),
            "incorrect_rate_pct": DEFAULT_INCORRECT_RATE,
        },
    }


def save_memory(mem: dict) -> None:
    """Persist memory atomically to avoid a partially written JSON file."""
    MEMORY_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = MEMORY_FILE.with_suffix(MEMORY_FILE.suffix + ".tmp")
    tmp_path.write_text(json.dumps(mem, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp_path, MEMORY_FILE)


def _parse_release_date(text: str) -> str | None:
    """Return an ISO date for common Wiseman release-date labels."""
    if not text:
        return None
    patterns = [
        r"release\s*date\s*[:\-]?\s*(\d{1,2})\s+([A-Za-z]{3,9})\s+(\d{4})",
        r"release\s*[:\-]?\s*(\d{1,2})\s+([A-Za-z]{3,9})\s+(\d{4})",
        r"available\s+(?:on|from)\s+(\d{1,2})\s+([A-Za-z]{3,9})\s+(\d{4})",
    ]
    for pattern in patterns:
        m = re.search(pattern, text, re.IGNORECASE)
        if not m:
            continue
        for fmt in ("%d %b %Y", "%d %B %Y"):
            try:
                return datetime.datetime.strptime(" ".join(m.groups()), fmt).date().isoformat()
            except ValueError:
                pass
    return None


def remember_locked_item(memory: dict, key: str, release_date: str | None, evidence: str = "") -> None:
    clean = _canonical_item_key(key)
    if not clean:
        return
    locks = memory.setdefault("locked_items", {})
    # No known date means retry tomorrow rather than creating a permanent lock.
    unlock = release_date or (datetime.date.today() + datetime.timedelta(days=1)).isoformat()
    locks[clean] = {
        "release_date": unlock,
        "detected_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "evidence": evidence[:300],
    }
    save_memory(memory)
    print(f"[Locked] Remembered '{clean}' until {unlock}.")


def is_item_locked(memory: dict, *keys: str) -> tuple[bool, str]:
    today = datetime.date.today()
    locks = memory.setdefault("locked_items", {})
    changed = False
    for key in keys:
        clean = _canonical_item_key(key)
        old_key = next((k for k in locks if _canonical_item_key(k) == clean), None)
        if not old_key:
            continue
        clean = old_key
        raw_date = str(locks[clean].get("release_date", ""))
        try:
            release = datetime.date.fromisoformat(raw_date)
        except ValueError:
            del locks[clean]
            changed = True
            continue
        if today < release:
            return True, release.isoformat()
        del locks[clean]
        changed = True
    if changed:
        save_memory(memory)
    return False, ""


def _safe_iso_date(value) -> datetime.date | None:
    try: return datetime.date.fromisoformat(str(value))
    except Exception: return None


def quarantine_learning_item(memory: dict, key: str, reason: str, hours: int = 24, evidence: str = "") -> None:
    clean = _canonical_item_key(key)
    if not clean:
        return
    until = datetime.datetime.now() + datetime.timedelta(hours=max(1, hours))
    store = memory.setdefault("quarantined_items", {})
    previous = store.get(clean, {})
    store[clean] = {
        "reason": reason,
        "retry_after": until.isoformat(timespec="seconds"),
        "detected_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "attempts": int(previous.get("attempts", 0)) + 1,
        "evidence": evidence[:500],
    }
    save_memory(memory)
    print(f"[Quarantine] {clean} blocked until {until.isoformat(timespec='minutes')} ({reason}).")


def is_learning_item_quarantined(memory: dict, *keys: str) -> tuple[bool, str, str]:
    now = datetime.datetime.now()
    store = memory.setdefault("quarantined_items", {})
    changed = False
    for key in keys:
        clean = _canonical_item_key(key)
        old_key = next((k for k in store if _canonical_item_key(k) == clean), None)
        if old_key is not None:
            clean = old_key
        item = store.get(clean)
        if not item:
            continue
        try:
            retry = datetime.datetime.fromisoformat(str(item.get("retry_after", "")))
        except ValueError:
            store.pop(clean, None); changed = True; continue
        if now < retry:
            return True, retry.isoformat(timespec="minutes"), str(item.get("reason", "unavailable"))
        store.pop(clean, None); changed = True
    if changed:
        save_memory(memory)
    return False, "", ""


def clear_legacy_transcript_quarantines(memory: dict) -> int:
    """Remove obsolete broad caption-failure locks created by older builds."""
    store = memory.setdefault("quarantined_items", {})
    doomed = [k for k, v in store.items() if str(v.get("reason", "")) == "transcript_unavailable"]
    for key in doomed: store.pop(key, None)
    if doomed:
        save_memory(memory)
        print(f"[Migration] Cleared {len(doomed)} obsolete transcript quarantine record(s).")
    return len(doomed)


def count_lessons_today(memory: dict) -> int:
    today_str = datetime.date.today().isoformat()
    return sum(
        1 for entry in memory.get("lesson_log", [])
        if str(entry.get("date", "")).startswith(today_str)
    )


def is_theme_verified_complete(memory: dict, theme_name: str, session_completed: set[str] | None = None) -> bool:
    """Return True only for a theme previously verified from its full module list."""
    theme_norm = normalize_item_title(theme_name)
    if not theme_norm:
        return False
    exact_key = f"theme :: {theme_norm}"
    if exact_key in get_completed_title_set(memory, session_completed):
        return True
    entry = memory.get("theme_verification", {}).get(theme_norm, {})
    return bool(entry.get("completed") and entry.get("module_count", 0) > 0)


def record_verified_theme(memory: dict, theme_name: str, cards: list[dict], session_completed: set[str] | None = None) -> None:
    """Persist theme completion only after every discovered module is positively complete."""
    theme_clean = (theme_name or "").strip()
    theme_norm = normalize_item_title(theme_clean)
    verified_modules = [str(c.get("title", "")).strip() for c in cards if c.get("done")]
    if not theme_norm or not cards or len(verified_modules) != len(cards):
        raise ValueError("Refusing to complete a theme without a non-empty, fully verified module list.")
    memory.setdefault("theme_verification", {})[theme_norm] = {
        "completed": True,
        "verified_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "module_count": len(cards),
        "modules": verified_modules,
    }
    record_completed(memory, [f"THEME :: {theme_clean}"], session_completed=session_completed)
    # record_completed may not save when the exact key already existed, so save the audit record explicitly.
    save_memory(memory)
    print(f"[Theme Verify] '{theme_clean}' locked complete after verifying all {len(cards)} module(s).")


def record_completed(
    memory: dict,
    labels: list[str],
    lesson_name: str = "",
    duration_sec: float = 0.0,
    session_completed: set[str] | None = None,
) -> None:
    changed = False
    for lbl in labels:
        clean = (lbl or "").strip()
        if not clean:
            continue
        if session_completed is not None:
            session_completed.add(clean)
        if clean not in memory["completed_items"]:
            memory["completed_items"].append(clean)
            changed = True
            print(f"   -> Saved to completed memory: '{clean}'")

    if lesson_name:
        memory.setdefault("lesson_log", []).append({
            "date": datetime.datetime.now().isoformat(timespec="seconds"),
            "lesson": lesson_name,
            "duration_sec": round(duration_sec, 1),
        })
        changed = True

    if sync_progress_registry(memory):
        changed = True
    if changed:
        save_memory(memory)


def annotate_completed_menu_items(
    state: dict,
    memory: dict,
    active_theme: str = "",
    session_completed: set[str] | None = None,
) -> None:
    completed_norms = get_completed_title_set(memory, session_completed)
    if not completed_norms:
        return

    reserved_nav = {
        "home", "lesson library", "my learning", "students' voice", "rewards",
        "return to portal", "back to modules", "login", "english builder",
    }

    for el in state.get("elements", []):
        norm_el = normalize_item_title(el.get("text", ""))
        if len(norm_el) < 4 or norm_el in reserved_nav:
            continue

        page_type = state.get("page_type", "")
        level = "theme" if page_type == "theme_list" else "module" if page_type == "module_list" else "auto"
        if is_title_completed(el.get("text", ""), completed_norms, active_theme, level=level):
            st = el.get("state", "")
            if "completed" not in st:
                el["state"] = f"{st}, completed".strip(", ")

