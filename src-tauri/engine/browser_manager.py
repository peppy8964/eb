from __future__ import annotations
"""Phase 2 extracted functions. Bound to legacy engine globals for behavior compatibility."""

def find_chrome_executable() -> str | None:
    candidates = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    ]
    for path in candidates:
        if os.path.exists(path):
            return path
    return None


def ensure_foreground_focus(page) -> None:
    if not BRING_TO_FRONT_ON_ACTION:
        return
    try:
        has_focus = page.evaluate("() => document.hasFocus()")
        if not has_focus:
            page.bring_to_front()
            time.sleep(random.uniform(0.10, 0.22))
    except Exception:
        try:
            page.bring_to_front()
            time.sleep(0.15)
        except Exception:
            pass


def ensure_isolated_chrome(stop_event: threading.Event | None = None) -> None:
    """Connects to an existing debug Chrome on 127.0.0.1:9222, or launches an isolated profile."""
    try:
        with urllib.request.urlopen(f"{CDP_URL}/json/version", timeout=1.5):
            return
    except Exception:
        pass

    chrome_exe = find_chrome_executable()
    if not chrome_exe:
        raise RuntimeError(
            "Google Chrome was not found on this PC. Please install Google Chrome first."
        )

    ISOLATED_PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    print(f"Launching isolated Chrome profile at: {ISOLATED_PROFILE_DIR}")
    subprocess.Popen(
        [
            chrome_exe,
            f"--remote-debugging-port={CDP_PORT}",
            f"--remote-debugging-address={CDP_HOST}",
            f"--user-data-dir={ISOLATED_PROFILE_DIR}",
            "--mute-audio",
            "--disable-backgrounding-occluded-windows",
            "--no-first-run",
            "--no-default-browser-check",
            WISEMAN_START_URL,
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    for _ in range(20):
        if stop_event and stop_event.is_set():
            return
        time.sleep(0.5)
        try:
            with urllib.request.urlopen(f"{CDP_URL}/json/version", timeout=1.5):
                print("Isolated debug Chrome started (audio muted). Log in to Wiseman if prompted.")
                return
        except Exception:
            continue
    raise RuntimeError("Timed out waiting for isolated Chrome to open debugging port 9222.")



def connect_lms_context(playwright, cdp_url):
    """Attach to the existing isolated Chrome session without creating a second context."""
    browser = playwright.chromium.connect_over_cdp(cdp_url)
    if not browser.contexts:
        raise RuntimeError("CDP browser has no default context")
    return browser, browser.contexts[0]


def ensure_lms_page(context, start_url):
    """Reuse the user's LMS tab, or navigate a spare/new tab to the LMS."""
    for page in context.pages:
        if "wiseman" in (page.url or "").lower():
            return page
    page = context.pages[0] if context.pages else context.new_page()
    page.goto(start_url, wait_until="domcontentloaded")
    return page


from contextlib import contextmanager


@contextmanager
def managed_lms_connection(playwright, cdp_url, start_url, cleanup_markers):
    """Own the automation attachment, never the user's Chrome process or tabs.

    The enclosing sync_playwright() context owns the CDP transport and releases
    it on exit. Closing a CDP Browser or its default context here could close
    the live Chrome session, so teardown is limited to our temporary DOM tags.
    """
    browser, context = connect_lms_context(playwright, cdp_url)
    ensure_lms_page(context, start_url)
    try:
        yield browser, context
    finally:
        # Best effort, including cancellation and errors. Preserve all tabs,
        # browser contexts, cookies, and the current lesson position.
        for page in list(context.pages):
            try:
                if "wiseman" in (page.url or "").lower() and not page.is_closed():
                    cleanup_markers(page)
            except Exception:
                pass
