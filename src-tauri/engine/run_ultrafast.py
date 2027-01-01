from __future__ import annotations
# - Fixed Windows Proactor closed-pipe teardown: worker now distinguishes explicit user stops from internal stop signals, catches BaseException-class transport exits, and does not unload Ollama on recoverable session teardown.
# - Fixed silent session termination: uncaught navigation/DOM exceptions now log a traceback, export diagnostics, and restart up to five times without unloading the model.
# - Added optional AI Thinking Mode: Ollama native thinking is enabled for deeper inference reasoning, with a safe non-thinking fallback for unsupported models.
# - Removed the six-screenshot cap; long passages now capture to the actual bottom with overlap and stall recovery.
# - Raised vision-image budgets so captured passage pages are not discarded before AI analysis.
# - Video fallback and corrected compact sidebar integrated.
# CHANGELOG - 2026-11-21
# - Added exercise-level theme verification and persistent verified-theme locks to stop completed-theme click loops.
# - Added guaranteed window-close cleanup: unload selected Ollama model, stop app-owned server, terminate worker, and register process-exit fallbacks.
# - Fixed score-screen X handling: score pages are now always considered open, and the large top-right X can be clicked by DOM, coordinates, or Escape.
# - State is reset only after verified navigation away from the score screen.
# - Fixed Memory Manager displaying literal \n text and reduced duplicate release entries.
# - Fixed false overlay-close failure logs by verifying the lesson across every frame and by not retrying hidden stale X elements.
# - Fixed AMD VRAM detection: Windows AdapterRAM is 32-bit and falsely reports 4 GB on modern 16 GB cards.
# - Added 64-bit driver-registry VRAM detection with DirectX fallback.
# - Added animated collapsible sidebar, friendly settings/memory views, adaptive-context toggle, verified overlay closing, and multi-method Windows GPU detection.
# - Rebuilt feature navigation as a persistent left sidebar.
# - Fixed hierarchy completion: child/module/skill records no longer complete their parent topic.
# - Added strict level-aware completion keys and legacy-memory migration; top-level completion uses explicit THEME :: title markers.
# - Fixed unavailable-transcript deathloops with persistent skill quarantine and same-session reopen blocking.
# - Added dashboard, decision inspector, memory/lock calendar, diagnostic bundles, hardware detection, adaptive context, image selection, pre-submit validation, and repeated-action circuit breaking.
# - Redesigned the desktop UI as a compact "Midnight Glass" control center.
# - Added GPU Memory Mode: Eco, Balanced, and Performance.
# - Eco mode uses a 4096-token context and unloads the model after each response.
# - Balanced mode uses an 8192-token context with a short 2-minute cache.
# - Performance mode keeps the prior 16384-token context and a 10-minute cache.
# - Added an explicit Release VRAM control and automatic release after sessions.
# - Fixed Ollama HTTP 400 failures with adaptive context/image retries and error-body logging.
# - Added 32K and 64K Overkill context modes.
# - Added release-date lock memory so unavailable exercises are skipped until their date.
# - Fixed locked-skill detection: prior code searched for "blocked", omitted the locked field, and still attached click targets.
# - Added a page-level future-release gate before any skill-card click plus a defensive click circuit breaker.
# - Fixed multi-word phrase truncation and added post-type value verification/retry.
# - AI model selector uses gemma4:e4b as the preferred/default model.
# - Removed the lesson-run cap and all max-lessons UI/runtime handling.
# - Ollama processes started by this app are terminated during application shutdown.
# - Fixed false completion from partial progress percentages; only 100% is complete.
# - Transcript failures are no longer saved as completed lessons.
# - Added safe ZIP path checks and atomic memory-file writes.
# - Completion records prefer scoped theme/module/skill keys.

import base64
import datetime
import json
import math
import os
import queue
import random
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import urllib.error
import zipfile
import platform
import atexit
import signal
import tempfile
import traceback
import uuid
import html
from urllib.parse import urlsplit, parse_qs, unquote
from collections import defaultdict, deque
from pathlib import Path


# Prefer Patchright (patches Playwright's Runtime.enable CDP leak) with automatic fallback to Playwright
try:
    from patchright.sync_api import sync_playwright
    USING_PATCHRIGHT = True
except ImportError:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        sync_playwright = None
    USING_PATCHRIGHT = False

try:
    from youtube_transcript_api import YouTubeTranscriptApi
except ImportError:
    YouTubeTranscriptApi = None

# === CONFIGURATION ===
CDP_HOST = "127.0.0.1"
CDP_PORT = 9222
CDP_URL = f"http://{CDP_HOST}:{CDP_PORT}"
OLLAMA_URL = "http://127.0.0.1:11434"
OWNED_OLLAMA_PROCESS = None

PREFERRED_MODEL = "gemma4:e4b"
PREFERRED_MODEL_LABEL = "gemma4:e4b (preferred)"
CUSTOM_MODEL_OPTION = "Custom model tag..."

PRESET_MODELS = (
    "gemma4:e4b",
    "gemma4:12b",
    "gemma4:26b",
    "gemma3:12b",
    "gemma3:27b",
    "qwen3-vl:8b",
    "qwen2.5vl:7b",
)


VRAM_PROFILES = {
    "Eco · lowest VRAM": {"num_ctx": 4096, "keep_alive": "0s", "num_batch": 64, "max_images": 12},
    "Balanced · recommended": {"num_ctx": 8192, "keep_alive": "2m", "num_batch": 128, "max_images": 24},
    "Performance · 16K": {"num_ctx": 16384, "keep_alive": "10m", "num_batch": 256, "max_images": 32},
    "Overkill · 32K": {"num_ctx": 32768, "keep_alive": "10m", "num_batch": 256, "max_images": 48},
    "Overkill · 64K": {"num_ctx": 65536, "keep_alive": "10m", "num_batch": 256, "max_images": 64},
}
DEFAULT_VRAM_PROFILE = "Balanced · recommended"

OLLAMA_GITHUB_API = "https://api.github.com/repos/ollama/ollama/releases/latest"
OLLAMA_GITHUB_DIRECT_ZIP = "https://github.com/ollama/ollama/releases/latest/download/ollama-windows-amd64.zip"

if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).resolve().parent
    BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", BASE_DIR))
else:
    BASE_DIR = Path(__file__).resolve().parent
    BUNDLE_DIR = BASE_DIR

MEMORY_FILE = BASE_DIR / "ui_memory.json"
ISOLATED_PROFILE_DIR = BASE_DIR / "chrome-profile"
LOCAL_OLLAMA_DIR = BASE_DIR / "ollama"
LOCAL_OLLAMA_MODELS = BASE_DIR / "ollama_models"
WISEMAN_START_URL = "https://portal.wiseman.com.hk/"

# Workload & human-pacing guardrails
DEFAULT_INCORRECT_RATE = 15      # Default % chance to intentionally miss a question (~85% score)
SIMULATE_HUMAN_TIMING = True     # Brisk, natural biometric kinematics & reading delays
BRING_TO_FRONT_ON_ACTION = True  # Restores genuine OS focus (document.hasFocus() === true) before input

SKILL_ORDER = ("Listening", "Reading", "Writing", "Speaking")

DEFAULT_RULES = [
    "Start at https://portal.wiseman.com.hk/. Sign in using the portal form; if verification is requested, wait for the user to complete it. Then navigate to the lesson library.",
    "Once inside the Wiseman portal, open 'English Builder' if not already inside it, then click 'Lesson Library' in the left sidebar to open the Themes grid.",
    "Ignore contact/footer boxes like 'Service Hours' or 'Need help? Talk to us.' — they are not themes or modules.",
    "NEVER click anything inside 'Extended Section' (including 'Extended Listening', 'Extended Reading', 'Extended Speaking', 'Extended Writing', or its 'Start Lesson' button).",
    "Pick uncompleted Themes/Modules from bottom to top (largest pos.y first), skipping ANY card whose state contains 'completed' or whose title is in ALREADY COMPLETED ITEMS.",
    "Inside a module, complete only the 4 main skill cards (Listening, Reading, Writing, Speaking) — skip any card marked 'Completed' and NEVER click 'Extended Section'. Only click 'Back to Modules' after all 4 main skills are completed.",
    "When 'LEVEL OF DIFFICULTY' is open, NEVER click 'Close Popup (X)'. First click 'Challenging' (never 'Easy'), then click 'Start Lessons'.",
    "Multiple-choice options (<label> or radio buttons) MUST use action 'click' (only use 'select' on actual <select> dropdowns).",
    "When a sentence has multiple text boxes ([BLANK #1], [BLANK #2], etc.), put ONLY ONE WORD per box — split multi-word answers across consecutive boxes in order before clicking 'Submit'.",
    "NEVER click 'Submit' until all required answers/blanks for the current question are filled. After 'Submit' becomes disabled, NEVER click answer options again — click 'Next Question'.",
    "On 'Student Voice' at the end of a lesson: pick an option + click 'Submit', then click 'Results'. On the 'Your Score:' screen, finish the lesson so 'X' closes back to the submenus.",
]

YT_ID_RE = re.compile(
    r"(?:(?:youtube(?:-nocookie)?\.com/(?:(?:watch|embed|shorts|v|live)/|(?:watch\?[^\"'\s<>#]*&)?v=))|youtu\.be/)([A-Za-z0-9_-]{11})"
)
YT_RAW_ID_RE = re.compile(r'["\'](?:video_id|videoId)["\']\s*:\s*["\']([A-Za-z0-9_-]{11})["\']')
TEXT_REF_RE = re.compile(r"\bText\s+(\d+)\b", re.IGNORECASE)
LESSONS_SUFFIX_RE = re.compile(r"\b\d+\s+lessons?\b", re.IGNORECASE)
EXTENDED_SECTION_RE = re.compile(
    r"\bextended\s+(section|listening|reading|speaking|writing)\b", re.IGNORECASE
)

COMMON_DIGRAPHS = frozenset({
    "th", "he", "in", "er", "an", "re", "on", "at", "en", "nd",
    "ti", "es", "or", "te", "of", "ed", "is", "it", "al", "ar",
    "st", "to", "nt", "ng", "se", "ha", "ou", "io", "le", "ve",
    "co", "me", "de", "hi", "ri", "ro", "ic", "ne", "ea", "ra", "ce",
})

_VISION_CACHE: dict[str, bool] = {}

# === UI THEMES (DARK + WHITE & GREEN LIGHT MODE) ===
THEMES = {
    "dark": {
        "bg_root": "#070B14",
        "bg_card": "#101827",
        "bg_inset": "#0A1120",
        "bg_term": "#050913",
        "border": "#24324A",
        "text_primary": "#f8fafc",
        "text_card": "#f1f5f9",
        "text_secondary": "#94a3b8",
        "text_muted": "#cbd5e1",
        "text_log": "#e2e8f0",
        "accent": "#8B5CF6",
        "accent_hover": "#7C3AED",
        "accent_pill_bg": "#241A43",
        "accent_pill_fg": "#C4B5FD",
        "btn_primary_bg": "#7C3AED",
        "btn_primary_hover": "#8B5CF6",
        "btn_primary_fg": "#ffffff",
        "btn_secondary_bg": "#1e293b",
        "btn_secondary_hover": "#334155",
        "btn_secondary_fg": "#e2e8f0",
        "btn_secondary_border": "#334155",
        "start_bg": "#7C3AED",
        "start_hover": "#8B5CF6",
        "stop_bg": "#dc2626",
        "stop_hover": "#ef4444",
        "ok_pill_bg": "#0d281e",
        "ok_pill_fg": "#34d399",
        "warn_pill_bg": "#292111",
        "warn_pill_fg": "#fbbf24",
        "err_pill_bg": "#2c1218",
        "err_pill_fg": "#f87171",
        "idle_pill_bg": "#1e293b",
        "idle_pill_fg": "#94a3b8",
        "switch_progress": "#8B5CF6",
        "switch_btn": "#f8fafc",
        "entry_bg": "#111827",
        "entry_border": "#334155",
        "dropdown_bg": "#111827",
        "dropdown_hover": "#1e293b",
    },
    "light": {
        "bg_root": "#F5F3FF",
        "bg_card": "#FFFFFF",
        "bg_inset": "#F8F7FF",
        "bg_term": "#ffffff",
        "border": "#DDD6FE",
        "text_primary": "#0f172a",
        "text_card": "#2E1065",
        "text_secondary": "#475569",
        "text_muted": "#1e293b",
        "text_log": "#0f172a",
        "accent": "#7C3AED",
        "accent_hover": "#6D28D9",
        "accent_pill_bg": "#EDE9FE",
        "accent_pill_fg": "#6D28D9",
        "btn_primary_bg": "#7C3AED",
        "btn_primary_hover": "#6D28D9",
        "btn_primary_fg": "#ffffff",
        "btn_secondary_bg": "#F5F3FF",
        "btn_secondary_hover": "#EDE9FE",
        "btn_secondary_fg": "#4C1D95",
        "btn_secondary_border": "#C4B5FD",
        "start_bg": "#7C3AED",
        "start_hover": "#6D28D9",
        "stop_bg": "#dc2626",
        "stop_hover": "#b91c1c",
        "ok_pill_bg": "#dcfce7",
        "ok_pill_fg": "#15803d",
        "warn_pill_bg": "#fef3c7",
        "warn_pill_fg": "#b45309",
        "err_pill_bg": "#fee2e2",
        "err_pill_fg": "#b91c1c",
        "idle_pill_bg": "#e2e8f0",
        "idle_pill_fg": "#475569",
        "switch_progress": "#7C3AED",
        "switch_btn": "#ffffff",
        "entry_bg": "#ffffff",
        "entry_border": "#C4B5FD",
        "dropdown_bg": "#ffffff",
        "dropdown_hover": "#EDE9FE",
    },
}


from page_state_helpers import (
    _detect_page_type, summarize_diff, is_login_screen,
    is_score_screen, _is_text_input_tag, has_unfilled_blanks,
    has_existing_answer, is_submit_disabled, is_question_already_complete,
)
from runtime_formatting import hardware_summary, _action_signature
from phase1_compat import bind_function
import browser_manager as _phase2_browser
import screenshot_manager as _phase2_screenshots


def model_to_display_label(model_name: str) -> str:
    clean = (model_name or PREFERRED_MODEL).strip()
    if clean == PREFERRED_MODEL:
        return PREFERRED_MODEL_LABEL
    return clean


def display_label_to_model(label: str) -> str:
    clean = (label or PREFERRED_MODEL).strip()
    if clean.endswith(" (preferred)"):
        return clean[: -len(" (preferred)")].strip()
    return clean


# === OBSERVABILITY, HARDWARE, DIAGNOSTICS & SAFETY ===
DIAGNOSTICS_DIR = BASE_DIR / "diagnostics"
ADAPTIVE_CONTEXT_DEFAULT = True
ADAPTIVE_CONTEXT_ENABLED = True

from diagnostics import RuntimeTelemetry

TELEMETRY = RuntimeTelemetry()

from hardware import _powershell_json as _phase1__powershell_json
_powershell_json = bind_function(_phase1__powershell_json, globals())


from hardware import _detect_registry_vram as _phase1__detect_registry_vram
_detect_registry_vram = bind_function(_phase1__detect_registry_vram, globals())


from hardware import _detect_dxdiag_vram as _phase1__detect_dxdiag_vram
_detect_dxdiag_vram = bind_function(_phase1__detect_dxdiag_vram, globals())


from hardware import detect_hardware_capabilities as _phase1_detect_hardware_capabilities
detect_hardware_capabilities = bind_function(_phase1_detect_hardware_capabilities, globals())


from hardware import choose_adaptive_context as _phase1_choose_adaptive_context
choose_adaptive_context = bind_function(_phase1_choose_adaptive_context, globals())



def circuit_breaker_allows(signature: str, window_sec: int = 45, limit: int = 2) -> bool:
    now = time.time()
    q = TELEMETRY.action_failures[signature]
    while q and now-q[0] > window_sec:
        q.popleft()
    if len(q) >= limit:
        TELEMETRY.blocked_actions += 1
        print(f"[Circuit Breaker] Blocked repeated unchanged action after {len(q)} attempts.")
        return False
    q.append(now)
    return True

def circuit_breaker_clear(signature: str) -> None:
    TELEMETRY.action_failures.pop(signature, None)

from action_executor import validate_pre_submit as _phase3_validate_pre_submit
validate_pre_submit = bind_function(_phase3_validate_pre_submit, globals())

from diagnostics import create_diagnostic_bundle as _phase1_create_diagnostic_bundle
create_diagnostic_bundle = bind_function(_phase1_create_diagnostic_bundle, globals())

# === THREAD-SAFE LOGGING & INTERRUPTIBLE SLEEP ===
from diagnostics import LogRouter


def interruptible_sleep(seconds: float, stop_event: threading.Event | None = None) -> None:
    if seconds <= 0:
        return
    if stop_event is None:
        time.sleep(seconds)
        return
    end_t = time.time() + seconds
    while not stop_event.is_set():
        rem = end_t - time.time()
        if rem <= 0:
            break
        time.sleep(min(0.2, rem))


# === ISOLATED CHROME & GITHUB PORTABLE OLLAMA HELPERS ===


def find_ollama_executable() -> tuple[str | None, bool]:
    """Returns (executable_path, is_portable_folder)."""
    portable_candidates = [
        LOCAL_OLLAMA_DIR / "ollama.exe",
        BUNDLE_DIR / "ollama" / "ollama.exe",
    ]
    for path in portable_candidates:
        if path.exists():
            return str(path), True

    system_candidate = Path(os.path.expandvars(r"%LOCALAPPDATA%\Programs\Ollama\ollama.exe"))
    if system_candidate.exists():
        return str(system_candidate), False

    which_path = shutil.which("ollama")
    if which_path:
        return which_path, False

    return None, False


def _resolve_latest_ollama_github_zip() -> tuple[str, str]:
    """Returns (version_tag, download_url) for ollama-windows-amd64.zip."""
    try:
        req = urllib.request.Request(
            OLLAMA_GITHUB_API,
            headers={
                "User-Agent": "WisemanAgent-Updater/1.0",
                "Accept": "application/vnd.github+json",
            },
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            release = json.loads(resp.read().decode("utf-8"))
        tag = release.get("tag_name", "latest")
        for asset in release.get("assets", []):
            if asset.get("name") == "ollama-windows-amd64.zip":
                url = asset.get("browser_download_url")
                if url:
                    return tag, url
    except Exception:
        pass
    return "latest", OLLAMA_GITHUB_DIRECT_ZIP


def download_and_install_ollama_from_github(
    on_progress,
    stop_event: threading.Event | None = None,
) -> Path:
    """Downloads ollama-windows-amd64.zip from GitHub and extracts into BASE_DIR / 'ollama'."""
    tag, download_url = _resolve_latest_ollama_github_zip()
    print(f"[GitHub Setup] Fetching Ollama ({tag}) from: {download_url}")

    BASE_DIR.mkdir(parents=True, exist_ok=True)
    tmp_zip = BASE_DIR / "ollama-windows-amd64.zip.part"
    if tmp_zip.exists():
        try:
            tmp_zip.unlink()
        except Exception:
            pass

    req = urllib.request.Request(
        download_url,
        headers={"User-Agent": "WisemanAgent-Updater/1.0"},
    )
    start_t = time.time()
    last_emit = 0.0
    downloaded = 0

    with urllib.request.urlopen(req, timeout=60) as resp:
        total = int(resp.headers.get("Content-Length") or 0)
        with open(tmp_zip, "wb") as f_out:
            while True:
                if stop_event and stop_event.is_set():
                    raise RuntimeError("Ollama download cancelled.")
                chunk = resp.read(1024 * 512)
                if not chunk:
                    break
                f_out.write(chunk)
                downloaded += len(chunk)
                now = time.time()
                if now - last_emit >= 0.25 or (total and downloaded >= total):
                    elapsed = max(0.05, now - start_t)
                    speed_mb = (downloaded / (1024 * 1024)) / elapsed
                    on_progress(
                        f"Downloading Ollama ({tag}) from GitHub · {speed_mb:.1f} MB/s",
                        downloaded,
                        total,
                    )
                    last_emit = now

    print("[GitHub Setup] Download complete. Extracting Ollama files...")
    on_progress("Extracting Ollama runtime...", downloaded, downloaded)

    try:
        subprocess.run(
            ["taskkill", "/F", "/IM", "ollama.exe"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        time.sleep(0.5)
    except Exception:
        pass

    LOCAL_OLLAMA_DIR.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(tmp_zip, "r") as zf:
        members = zf.infolist()
        total_files = max(1, len(members))
        for idx, member in enumerate(members, 1):
            if stop_event and stop_event.is_set():
                raise RuntimeError("Ollama extraction cancelled.")
            destination = (LOCAL_OLLAMA_DIR / member.filename).resolve()
            root = LOCAL_OLLAMA_DIR.resolve()
            if destination != root and root not in destination.parents:
                raise RuntimeError(f"Unsafe path in Ollama archive: {member.filename}")
            zf.extract(member, LOCAL_OLLAMA_DIR)
            if idx % 15 == 0 or idx == total_files:
                on_progress(
                    f"Extracting Ollama ({idx}/{total_files} files)...",
                    idx,
                    total_files,
                )

    try:
        tmp_zip.unlink()
    except Exception:
        pass

    exe_path = LOCAL_OLLAMA_DIR / "ollama.exe"
    if not exe_path.exists():
        raise RuntimeError("Extraction finished, but ollama.exe was not found in the archive.")

    print(f"[GitHub Setup] Ollama installed at: {exe_path}")
    return exe_path


# ensure_isolated_chrome moved to browser_manager.py; runtime binding below.


def is_ollama_running() -> bool:
    try:
        with urllib.request.urlopen(f"{OLLAMA_URL}/api/tags", timeout=1.2):
            return True
    except Exception:
        return False


def get_installed_models() -> list[str]:
    try:
        with urllib.request.urlopen(f"{OLLAMA_URL}/api/tags", timeout=2.5) as resp:
            return [m["name"] for m in json.loads(resp.read()).get("models", [])]
    except Exception:
        return []


def is_model_installed(installed: list[str], target: str) -> bool:
    clean = (target or "").strip()
    if not clean:
        return False
    return any(
        m == clean
        or m.startswith(clean + "-")
        or (":" not in clean and m == f"{clean}:latest")
        for m in installed
    )


def build_ollama_env(is_portable: bool = True) -> dict[str, str]:
    env = os.environ.copy()
    if is_portable or LOCAL_OLLAMA_MODELS.exists():
        LOCAL_OLLAMA_MODELS.mkdir(parents=True, exist_ok=True)
        env["OLLAMA_MODELS"] = str(LOCAL_OLLAMA_MODELS)
    if LOCAL_OLLAMA_DIR.exists():
        env["PATH"] = f"{LOCAL_OLLAMA_DIR};{env.get('PATH', '')}"
    return env


def ensure_ollama_server(stop_event: threading.Event | None = None) -> None:
    global OWNED_OLLAMA_PROCESS
    """Starts portable or system 'ollama.exe serve' silently if not running."""
    if is_ollama_running():
        return

    ollama_bin, is_portable = find_ollama_executable()
    if not ollama_bin:
        raise RuntimeError("Ollama engine not installed yet.")

    env = build_ollama_env(is_portable)
    print(f"Starting Ollama background engine ({ollama_bin})...")
    OWNED_OLLAMA_PROCESS = subprocess.Popen(
        [ollama_bin, "serve"],
        env=env,
        cwd=str(Path(ollama_bin).parent),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )

    for _ in range(24):
        if stop_event and stop_event.is_set():
            return
        time.sleep(0.5)
        if is_ollama_running():
            print("Ollama engine is online.")
            return

    raise RuntimeError("Timed out waiting for Ollama engine to start on 127.0.0.1:11434.")


def stop_owned_ollama_server(timeout: float = 6.0) -> None:
    """Stop only an Ollama server launched by this app, releasing its VRAM."""
    global OWNED_OLLAMA_PROCESS
    proc = OWNED_OLLAMA_PROCESS
    OWNED_OLLAMA_PROCESS = None
    if proc is None:
        return
    try:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=2.0)
        print("Ollama background engine stopped; model VRAM released.")
    except Exception as exc:
        print(f"[Shutdown Warning] Could not stop owned Ollama cleanly: {exc}")


def pull_ollama_model_stream(
    model_name: str,
    on_progress,
    stop_event: threading.Event | None = None,
) -> None:
    """Pulls an Ollama model via streaming HTTP API and reports progress callbacks."""
    ensure_ollama_server(stop_event)

    req = urllib.request.Request(
        f"{OLLAMA_URL}/api/pull",
        data=json.dumps({"name": model_name, "stream": True}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=600) as resp:
        for raw_line in resp:
            if stop_event and stop_event.is_set():
                raise RuntimeError("Download cancelled.")
            line = raw_line.decode("utf-8", errors="replace").strip()
            if not line:
                continue
            evt = json.loads(line)
            if "error" in evt:
                raise RuntimeError(evt["error"])
            status = evt.get("status", "Downloading...")
            total = int(evt.get("total") or 0)
            completed = int(evt.get("completed") or 0)
            on_progress(status, completed, total)
            if status == "success":
                return




# === MEMORY, COMPLETED-TITLE NORMALIZATION & LESSON LOGGING ===
from memory_manager import normalize_item_title as _phase1_normalize_item_title
normalize_item_title = bind_function(_phase1_normalize_item_title, globals())


from memory_manager import _canonical_item_key as _phase1__canonical_item_key
_canonical_item_key = bind_function(_phase1__canonical_item_key, globals())


from memory_manager import _split_completion_key as _phase1__split_completion_key
_split_completion_key = bind_function(_phase1__split_completion_key, globals())


from memory_manager import get_completed_title_set as _phase1_get_completed_title_set
get_completed_title_set = bind_function(_phase1_get_completed_title_set, globals())


from memory_manager import is_title_completed as _phase1_is_title_completed
is_title_completed = bind_function(_phase1_is_title_completed, globals())


from memory_manager import migrate_legacy_completion_memory as _phase1_migrate_legacy_completion_memory
migrate_legacy_completion_memory = bind_function(_phase1_migrate_legacy_completion_memory, globals())

from memory_manager import sync_progress_registry as _phase1_sync_progress_registry
sync_progress_registry = bind_function(_phase1_sync_progress_registry, globals())


from memory_manager import load_memory as _phase1_load_memory
load_memory = bind_function(_phase1_load_memory, globals())


from memory_manager import save_memory as _phase1_save_memory
save_memory = bind_function(_phase1_save_memory, globals())





from lms_auth import _protect_secret as _phase4__protect_secret
_protect_secret = bind_function(_phase4__protect_secret, globals())
from lms_auth import _unprotect_secret as _phase4__unprotect_secret
_unprotect_secret = bind_function(_phase4__unprotect_secret, globals())
from lms_auth import try_login_with_saved_credentials as _phase4_try_login_with_saved_credentials
try_login_with_saved_credentials = bind_function(_phase4_try_login_with_saved_credentials, globals())

from memory_manager import _parse_release_date as _phase1__parse_release_date
_parse_release_date = bind_function(_phase1__parse_release_date, globals())


from memory_manager import remember_locked_item as _phase1_remember_locked_item
remember_locked_item = bind_function(_phase1_remember_locked_item, globals())


from memory_manager import is_item_locked as _phase1_is_item_locked
is_item_locked = bind_function(_phase1_is_item_locked, globals())


from memory_manager import _safe_iso_date as _phase1__safe_iso_date
_safe_iso_date = bind_function(_phase1__safe_iso_date, globals())

from memory_manager import quarantine_learning_item as _phase1_quarantine_learning_item
quarantine_learning_item = bind_function(_phase1_quarantine_learning_item, globals())


from memory_manager import is_learning_item_quarantined as _phase1_is_learning_item_quarantined
is_learning_item_quarantined = bind_function(_phase1_is_learning_item_quarantined, globals())


from memory_manager import clear_legacy_transcript_quarantines as _phase1_clear_legacy_transcript_quarantines
clear_legacy_transcript_quarantines = bind_function(_phase1_clear_legacy_transcript_quarantines, globals())


from memory_manager import count_lessons_today as _phase1_count_lessons_today
count_lessons_today = bind_function(_phase1_count_lessons_today, globals())


from memory_manager import is_theme_verified_complete as _phase1_is_theme_verified_complete
is_theme_verified_complete = bind_function(_phase1_is_theme_verified_complete, globals())


from memory_manager import record_verified_theme as _phase1_record_verified_theme
record_verified_theme = bind_function(_phase1_record_verified_theme, globals())


from memory_manager import record_completed as _phase1_record_completed
record_completed = bind_function(_phase1_record_completed, globals())


from memory_manager import annotate_completed_menu_items as _phase1_annotate_completed_menu_items
annotate_completed_menu_items = bind_function(_phase1_annotate_completed_menu_items, globals())


# === HELPERS: MODELS & YOUTUBE TRANSCRIPTS ===
from ai_inference import is_vision_model as _phase1_is_vision_model
is_vision_model = bind_function(_phase1_is_vision_model, globals())


from video_extraction import extract_youtube_id, transcribe_youtube_audio
from video_extraction import resolve_youtube_fallback, resolve_embedded_video_evidence


def transcribe_embedded_audio(page, stop_event):
    from embedded_audio import transcribe_embedded_video
    return transcribe_embedded_video(page, stop_event)


from video_extraction import has_embedded_html5_video as _phase1_has_embedded_html5_video
has_embedded_html5_video = bind_function(_phase1_has_embedded_html5_video, globals())


from video_extraction import capture_embedded_video_frames as _phase1_capture_embedded_video_frames
capture_embedded_video_frames = bind_function(_phase1_capture_embedded_video_frames, globals())


from video_extraction import capture_youtube_video_frames as _phase1_capture_youtube_video_frames
capture_youtube_video_frames = bind_function(_phase1_capture_youtube_video_frames, globals())


from video_extraction import fetch_youtube_transcript_with_duration as _phase1_fetch_youtube_transcript_with_duration
fetch_youtube_transcript_with_duration = bind_function(_phase1_fetch_youtube_transcript_with_duration, globals())


def release_ollama_model(model: str) -> None:
    """Ask Ollama to unload a model immediately and release its GPU allocation."""
    if not model or not is_ollama_running():
        return
    try:
        req = urllib.request.Request(
            f"{OLLAMA_URL}/api/generate",
            data=json.dumps({"model": model, "prompt": "", "keep_alive": 0, "stream": False}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            resp.read()
        print(f"[GPU] Released model memory for {model}.")
    except Exception as exc:
        print(f"[GPU Warning] Could not unload {model}: {exc}")


from ai_inference import _shrink_data_url_image as _phase1__shrink_data_url_image
_shrink_data_url_image = bind_function(_phase1__shrink_data_url_image, globals())


def release_all_ollama_models(timeout: float = 5.0) -> None:
    """Unload every model currently resident in Ollama, including one loaded before the UI opened."""
    if not is_ollama_running():
        return
    names: list[str] = []
    try:
        with urllib.request.urlopen(f"{OLLAMA_URL}/api/ps", timeout=timeout) as resp:
            data = json.loads(resp.read())
        names = [str(m.get("name") or m.get("model") or "").strip() for m in data.get("models", [])]
    except Exception as exc:
        print(f"[Shutdown] Could not list loaded Ollama models: {exc}")
    for name in dict.fromkeys(x for x in names if x):
        try:
            req = urllib.request.Request(
                f"{OLLAMA_URL}/api/generate",
                data=json.dumps({"model": name, "prompt": "", "stream": False, "keep_alive": 0}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                resp.read()
            print(f"[Shutdown] Unloaded {name} from VRAM.")
        except Exception as exc:
            print(f"[Shutdown Warning] Could not unload {name}: {exc}")


def emergency_ollama_cleanup() -> None:
    """Best-effort final cleanup used by window close, atexit, and signals."""
    try:
        release_all_ollama_models(timeout=3.0)
    except Exception:
        pass
    try:
        stop_owned_ollama_server(timeout=3.0)
    except Exception:
        pass


from ai_inference import verify_openrouter_vision_model as _phase1_verify_openrouter_vision_model
verify_openrouter_vision_model = bind_function(_phase1_verify_openrouter_vision_model, globals())


from ai_inference import call_openrouter as _phase1_call_openrouter
call_openrouter = bind_function(_phase1_call_openrouter, globals())


from ai_inference import call_orcarouter as _phase1_call_orcarouter
call_orcarouter = bind_function(_phase1_call_orcarouter, globals())


from ai_inference import call_ollama as _phase1_call_ollama
call_ollama = bind_function(_phase1_call_ollama, globals())

# === BIOMETRIC INPUT KINEMATICS (CURVED POINTER + DIGRAPH TYPING) ===
# HumanKinematics moved to browser_interactions.py; runtime binding below.


# === MEDIA PLAYBACK TELEMETRY MANAGER ===
class MediaSessionTracker:
    def __init__(self):
        self.active = False
        self.started_at = 0.0
        self.track_duration = 0.0
        self.min_required_watch = 0.0

    def reset(self) -> None:
        self.active = False
        self.started_at = 0.0
        self.track_duration = 0.0
        self.min_required_watch = 0.0

    def start_playback(self, page, kinematics: HumanKinematics, estimated_duration: float) -> None:
        self.active = True
        self.started_at = time.time()
        self.track_duration = max(25.0, estimated_duration)
        self.min_required_watch = min(45.0, self.track_duration * random.uniform(0.45, 0.65))

        try:
            for f in page.frames:
                f_url = (f.url or "").lower()
                if "youtube" in f_url or f.locator(".ytp-large-play-button").count() > 0:
                    play_btn = f.locator(".ytp-large-play-button, button[aria-label*='Play' i]").first
                    if play_btn.count() > 0 and play_btn.is_visible():
                        kinematics.click_locator(page, play_btn)
                        print(
                            f"   -> Started YouTube player (track ~{int(self.track_duration)}s, "
                            f"min watch >= {int(self.min_required_watch)}s)."
                        )
                        return

            dur = page.evaluate("""
            () => {
                const m = document.querySelector('video, audio');
                if (!m) return 0;
                m.muted = true;
                if (m.paused) m.play().catch(() => {});
                return Number.isFinite(m.duration) ? m.duration : 0;
            }
            """)
            if dur and dur > 10:
                self.track_duration = float(dur)
                self.min_required_watch = min(45.0, self.track_duration * random.uniform(0.45, 0.65))
        except Exception:
            pass

    def ensure_minimum_watch_completed(self, stop_event: threading.Event | None = None) -> None:
        if not self.active or not SIMULATE_HUMAN_TIMING:
            return
        elapsed = time.time() - self.started_at
        remaining = self.min_required_watch - elapsed
        if remaining > 0:
            wait_sec = min(45.0, remaining)
            print(
                f"   -> Waiting {wait_sec:.1f}s for media playback telemetry "
                f"({elapsed:.0f}s / {self.min_required_watch:.0f}s)..."
            )
            interruptible_sleep(wait_sec, stop_event)


# === DOM OBSERVATION, MENU INSPECTOR, SCROLLER & CLEANUP ===
CLEANUP_IDS_JS = """
() => {
    document.querySelectorAll('[data-ai-id]').forEach(el => el.removeAttribute('data-ai-id'));
}
"""

INSPECT_MENU_CARDS_JS = r"""
(mode) => {
    document.querySelectorAll('[data-menu-nav]').forEach(el => el.removeAttribute('data-menu-nav'));

    const NOISE_RE = /^(new|release|expiry|completed|passed|submitted|4 lessons|\\d+\\s+lessons?|\\d{1,3}%|chevron_right|navigate_next|arrow_forward|>)$/i;
    const EXCLUDE_RE = /(service hours|need help|talk to us|wecare@|\\+852|lesson library|my learning|students' voice|rewards|return to portal|back to modules|current level|extended section|extended listening|extended reading|extended speaking|extended writing)/i;
    const SIDEBAR_EXACT = new Set(['home', 'lesson library', 'my learning', "students' voice", 'rewards', 'return to portal']);

    const cards = [];
    const seenContainers = [];

    const allEls = Array.from(document.querySelectorAll('a, div, section, article, li'));
    for (const el of allEls) {
        const r = el.getBoundingClientRect();
        if (r.left < 180 || r.top < 110) continue;
        if (r.width < 155 || r.width > 480 || r.height < 160 || r.height > 540) continue;

        const st = window.getComputedStyle(el);
        if (st.display === 'none' || st.visibility === 'hidden' || st.opacity === '0') continue;

        const rawText = (el.innerText || '').trim();
        if (!rawText || EXCLUDE_RE.test(rawText)) continue;

        const hasLessonsTag = /\\b\\d+\\s+lessons?\\b/i.test(rawText);
        if (mode === 'module_list' && !hasLessonsTag) continue;

        const hasMediaOrPointer = Boolean(el.querySelector('img, svg, canvas'))
            || st.cursor === 'pointer'
            || el.tagName === 'A'
            || el.hasAttribute('onclick');
        if (!hasMediaOrPointer && !hasLessonsTag) continue;

        if (seenContainers.some(prev => prev.contains(el) || el.contains(prev))) continue;

        const lines = rawText
            .split('\\n')
            .map(s => s.trim())
            .filter(s => s && !NOISE_RE.test(s) && !SIDEBAR_EXACT.has(s.toLowerCase()));

        if (lines.length === 0) continue;
        const title = lines[0].slice(0, 120);
        if (SIDEBAR_EXACT.has(title.toLowerCase())) continue;

        const domCompleted = /\\b(completed|passed|submitted)\\b/i.test(rawText)
            || /\\b100%\\b/.test(rawText);

        seenContainers.push(el);
        cards.push({
            el,
            title,
            domCompleted,
            x: Math.round(r.left),
            y: Math.round(r.top + window.scrollY),
        });
    }

    const pageText = (document.body?.innerText || '').replace(/\\s+/g, ' ');
    const dateMatch = pageText.match(/release\s*date\s*[:\-]?\s*(\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4})/i);
    const pageReleaseDate = dateMatch ? dateMatch[1] : '';
    cards.forEach(c => {
          const raw = (c.el.innerText || '');
          c.locked = /\b(?:locked|blocked)\b/i.test(raw) || Boolean(c.el.querySelector('[class*="lock" i], [aria-label*="lock" i]'));
          c.releaseDate = pageReleaseDate;
    });
    cards.forEach((c, idx) => {
        c.el.setAttribute('data-menu-nav', String(idx));
        c.navIndex = idx;
    });

    return cards.map(c => ({
        navIndex: c.navIndex,
        title: c.title,
        domCompleted: c.domCompleted,
        x: c.x,
        y: c.y,
    }));
}
"""

INSPECT_SKILL_CARDS_JS = """
() => {
    document.querySelectorAll('[data-skill-nav]').forEach(el => el.removeAttribute('data-skill-nav'));
    const SKILLS = ['Listening', 'Reading', 'Writing', 'Speaking'];
    const found = {};

    const isInExtendedSection = (node) => {
        let cur = node;
        const vh = window.innerHeight || 900;
        for (let i = 0; i < 10 && cur && cur !== document.body; i++) {
            const t = (cur.innerText || '');
            if (/\\bextended\\s+section\\b/i.test(t)) {
                const r = cur.getBoundingClientRect();
                if (r.height < vh * 0.78) return true;
            }
            cur = cur.parentElement;
        }
        return false;
    };

    const allNodes = Array.from(document.querySelectorAll('div, span, p, h1, h2, h3, h4, strong, b, label'));
    for (const skill of SKILLS) {
        for (const el of allNodes) {
            const r = el.getBoundingClientRect();
            if (r.width === 0 || r.height === 0) continue;
            const style = window.getComputedStyle(el);
            if (style.display === 'none' || style.visibility === 'hidden') continue;
            if (isInExtendedSection(el)) continue;

            const directTxt = (el.innerText || '').replace(/\\s+/g, ' ').trim();
            if (directTxt.toLowerCase() !== skill.toLowerCase()) continue;

            let bestCard = null;
            let parent = el.parentElement;
            for (let i = 0; i < 8 && parent; i++) {
                const pr = parent.getBoundingClientRect();
                if (pr.width >= 150 && pr.width <= 460 && pr.height >= 160 && pr.height <= 540) {
                    bestCard = parent;
                }
                parent = parent.parentElement;
            }
            if (!bestCard) continue;

            const cardText = (bestCard.innerText || '').replace(/\\s+/g, ' ').trim();
            if (/\\bextended\\s+(section|listening|reading|speaking|writing)\\b/i.test(cardText)) continue;

            const isCompleted = /\\bcompleted\\b/i.test(cardText);
            const isNew = /\\bnew\\b/i.test(cardText);
            const isLocked = /\\b(?:locked|blocked)\\b/i.test(cardText)
                || Boolean(bestCard.querySelector('[class*="lock" i], [aria-label*="lock" i], [title*="lock" i]'));

            let clickTarget = null;
            for (const btn of bestCard.querySelectorAll('button, a, [role="button"], [onclick], div, span')) {
                const br = btn.getBoundingClientRect();
                if (br.width < 18 || br.height < 18 || br.width > 120 || br.height > 120) continue;
                const btxt = (btn.innerText || '').trim();
                const bstyle = window.getComputedStyle(btn);
                if (
                    ['>', 'chevron_right', 'navigate_next', 'arrow_forward'].includes(btxt)
                    || (bstyle.cursor === 'pointer' && br.top > r.top)
                ) {
                    clickTarget = btn;
                    break;
                }
            }
            if (!clickTarget) clickTarget = bestCard;
            if (!isLocked) clickTarget.setAttribute('data-skill-nav', skill);

            found[skill] = {
                name: skill,
                completed: isCompleted,
                locked: isLocked,
                badge: isCompleted ? 'Completed' : (isLocked ? 'Locked' : (isNew ? 'New' : 'Unknown')),
            };
            break;
        }
    }

    const ordered = SKILLS.map(s => found[s]).filter(Boolean);
    return {
        all_four_present: ordered.length === 4,
        skills: ordered,
    };
}
"""

OBSERVE_UI_JS = """
(startId) => {
    document.querySelectorAll('[data-ai-id]').forEach(el => el.removeAttribute('data-ai-id'));

    const isTopWindow = (window === window.top);
    const topCutoff = isTopWindow ? 110 : 0;
    const vw = window.innerWidth || document.documentElement.clientWidth || 1280;
    const vh = window.innerHeight || document.documentElement.clientHeight || 900;
    const midX = vw * 0.52;

    let nextId = startId;
    const elements = [];
    const seenBoxes = new Set();
    const ICON_NAMES = /^(chevron_right|chevron_left|arrow_forward|arrow_back|close|expand_more|navigate_next|bar_chart|equalizer|assessment|>|<|×|✕)$/i;
    const NOISE_LABELS = /^(New|RELEASE|EXPIRY|--|students_pick|teachers_pick)$/i;
    const EXTENDED_RE = /\\bextended\\s+(section|listening|reading|speaking|writing)\\b/i;

    const isInsideExtendedSection = (el) => {
        if (!el) return false;
        const ownTxt = (el.innerText || el.value || el.getAttribute('aria-label') || '').trim();
        if (EXTENDED_RE.test(ownTxt)) return true;
        let cur = el.parentElement;
        for (let i = 0; i < 10 && cur && cur !== document.body && cur !== document.documentElement; i++) {
            const t = (cur.innerText || '');
            if (/\\bextended\\s+section\\b/i.test(t)) {
                const r = cur.getBoundingClientRect();
                if (r.height < vh * 0.78) {
                    return true;
                }
            }
            cur = cur.parentElement;
        }
        return false;
    };

    const isVisibleNode = (node) => {
        if (!node) return false;
        const r = node.getBoundingClientRect();
        if (r.width === 0 || r.height === 0) return false;
        const st = window.getComputedStyle(node);
        return st.display !== 'none' && st.visibility !== 'hidden' && st.opacity !== '0';
    };

    const isFillableControl = (node) => {
        if (!node || !node.tagName) return false;
        const t = node.tagName.toLowerCase();
        if (t === 'select' || t === 'textarea') return true;
        if (t === 'input') {
            const it = (node.type || 'text').toLowerCase();
            return !['radio', 'checkbox', 'submit', 'button', 'hidden', 'file', 'image', 'reset'].includes(it);
        }
        return false;
    };

    const getCardContainer = (el) => {
        let bestCard = null;
        let parent = el.parentElement;
        for (let i = 0; i < 8 && parent; i++) {
            const r = parent.getBoundingClientRect();
            if (r.width >= 150 && r.width <= 460 && r.height >= 160 && r.height <= 540) {
                bestCard = parent;
            }
            parent = parent.parentElement;
        }
        return bestCard;
    };

    const isCardCompleted = (card) => {
        if (!card) return false;
        const txt = (card.innerText || '');
        if (/\\b100%\\b/.test(txt)) return true;
        if (/\\b(completed|passed|submitted)\\b/i.test(txt)) return true;
        const cls = (typeof card.className === 'string' ? card.className : '').toLowerCase();
        if (/complete|done|passed|finished/.test(cls)) return true;
        const icons = Array.from(card.querySelectorAll('i, span, svg')).map(n => (n.innerText || '').trim().toLowerCase());
        if (icons.some(t => ['check', 'check_circle', 'done', 'done_all'].includes(t))) return true;
        return false;
    };

    const isElementDisabled = (el) => {
        if (!el) return false;
        if (el.disabled || el.getAttribute('aria-disabled') === 'true') return true;
        const cls = (typeof el.className === 'string' ? el.className : '').toLowerCase();
        if (/\\b(disabled|btn-disabled|is-disabled|inactive)\\b/.test(cls)) return true;
        const style = window.getComputedStyle(el);
        if (style.pointerEvents === 'none' || style.cursor === 'not-allowed') return true;
        return false;
    };

    const getAssociatedInput = (el) => {
        if (!el) return null;
        if (el.tagName === 'LABEL') {
            if (el.control) return el.control;
            const htmlFor = el.getAttribute('for');
            if (htmlFor) {
                const target = document.getElementById(htmlFor);
                if (target) return target;
            }
            return el.querySelector('input');
        }
        if (el.hasAttribute('option-type') || el.classList.contains('c_entry-field')) {
            return el.querySelector('input');
        }
        return null;
    };

    const getOptionType = (el) => {
        const wrapper = el.closest('[option-type]');
        return wrapper ? (wrapper.getAttribute('option-type') || '').toLowerCase() : '';
    };

    const getState = (el) => {
        const states = [];
        if (isElementDisabled(el)) states.push('disabled');

        const assocInput = getAssociatedInput(el);
        if (el.checked || (assocInput && assocInput.checked) || el.getAttribute('aria-checked') === 'true') {
            states.push('checked');
        }
        if (el.getAttribute('aria-selected') === 'true') states.push('selected');
        if (el.tagName === 'SELECT') {
            const opt = el.options[el.selectedIndex];
            if (opt && opt.text.trim()) states.push(`selected="${opt.text.trim()}"`);
        } else if ((el.tagName === 'INPUT' || el.tagName === 'TEXTAREA') && el.value) {
            states.push(`value="${el.value}"`);
        }
        const cls = (typeof el.className === 'string' ? el.className : '').toLowerCase();
        if (/active|selected|checked|chosen|current/.test(cls) && !cls.includes('c_answer-neutral')) {
            states.push('highlighted');
        }
        if (/complete|done|passed|finished/.test(cls) || isCardCompleted(getCardContainer(el))) {
            states.push('completed');
        }
        return states.join(', ');
    };

    const findSentenceContainer = (el) => {
        let cur = el.parentElement;
        let fallback = cur;
        for (let i = 0; i < 8 && cur; i++) {
            const txt = (cur.innerText || '').replace(/\\s+/g, ' ').trim();
            if (txt.length >= 6) {
                fallback = cur;
                const tag = cur.tagName.toLowerCase();
                if (['p', 'li', 'tr', 'td', 'th'].includes(tag) || txt.length >= 12) {
                    return cur;
                }
            }
            cur = cur.parentElement;
        }
        return fallback;
    };

    const getBlankPositionInfo = (el) => {
        const block = findSentenceContainer(el);
        if (!block) return { index: 1, total: 1, context: '' };

        const origControls = Array.from(block.querySelectorAll('input, select, textarea'))
            .filter(c => isFillableControl(c) && isVisibleNode(c));
        const idx = origControls.indexOf(el);
        const total = Math.max(1, origControls.length);

        const clone = block.cloneNode(true);
        const allOrig = Array.from(block.querySelectorAll('input, select, textarea'));
        const allClone = Array.from(clone.querySelectorAll('input, select, textarea'));

        origControls.forEach((origCtrl, k) => {
            const rawPos = allOrig.indexOf(origCtrl);
            if (rawPos !== -1 && allClone[rawPos]) {
                const isThis = (origCtrl === el);
                const tagHint = origCtrl.tagName === 'SELECT'
                    ? 'DROPDOWN'
                    : (total > 1 ? '1 word' : 'blank');
                const labelToken = isThis
                    ? ` [[[THIS_BLANK #${k + 1} of ${total} (${tagHint})]]] `
                    : ` [BLANK #${k + 1}] `;
                allClone[rawPos].replaceWith(document.createTextNode(labelToken));
            }
        });

        return {
            index: idx === -1 ? 1 : idx + 1,
            total,
            context: (clone.innerText || '').replace(/\\s+/g, ' ').trim().slice(0, 320),
        };
    };

    const getCardContext = (el) => {
        const card = getCardContainer(el);
        if (!card) return '';
        const lines = (card.innerText || '')
            .split('\\n')
            .map(s => s.trim())
            .filter(s => s && !ICON_NAMES.test(s) && !NOISE_LABELS.test(s));
        const skill = lines.find(l => /^(Listening|Reading|Speaking|Writing)$/i.test(l));
        const score = lines.find(l => /\\b\\d{1,3}%?\\b/.test(l));
        if (skill) return score ? `${skill} (${score})` : skill;
        if (lines.length > 0) return lines[0].slice(0, 60);
        return '';
    };

    const getLabel = (el) => {
        if (isFillableControl(el)) {
            const info = getBlankPositionInfo(el);
            if (info.context) return info.context;
        }

        if (el.id) {
            const lbl = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
            if (lbl && lbl.innerText.trim()) return lbl.innerText.trim();
        }
        const parentLbl = el.closest('label');
        if (parentLbl && parentLbl.innerText.trim()) return parentLbl.innerText.trim();

        const cls = (typeof el.className === 'string' ? el.className : '').toLowerCase();
        if (cls.includes('overlay-close') || cls.includes('modal-close') || el.closest('.overlay-close, .modal-close')) {
            return 'Close Popup (X)';
        }

        let text = (el.innerText || el.value || el.getAttribute('aria-label') || el.getAttribute('btn-text') || el.title || '')
            .replace(/\\s+/g, ' ').trim();

        text = text.replace(/^(bar_chart|equalizer|assessment|chevron_right|chevron_left|arrow_forward|arrow_back)\\s+/i, '').trim();

        if (!text || ICON_NAMES.test(text)) {
            const ctx = getCardContext(el);
            if (ctx) return text ? `${ctx} -> ${text}` : ctx;
            const rect = el.getBoundingClientRect();
            const side = rect.left < midX ? 'Left Passage' : 'Right Question';
            if (text) return `${side} -> ${text}`;
        }
        if (text) return text.slice(0, 180);

        const row = el.closest('tr, li, .option, .question, .form-group, p, div');
        return row ? row.innerText.replace(/\\s+/g, ' ').trim().slice(0, 180) : '';
    };

    const progressSteps = [];
    const seenStepLabels = new Set();
    for (const el of document.querySelectorAll('div, span, li, a, button')) {
        const r = el.getBoundingClientRect();
        if (r.top < 0 || r.top > 280 || r.width === 0 || r.height === 0) continue;
        const txt = (el.innerText || '').replace(/\\s+/g, ' ').trim();
        if (/^(Q?\\d+|Student Voice|Summary|Result)$/i.test(txt) && !seenStepLabels.has(txt)) {
            seenStepLabels.add(txt);
            const cls = (typeof el.className === 'string' ? el.className : '').toLowerCase();
            const parentCls = (typeof el.parentElement?.className === 'string' ? el.parentElement.className : '').toLowerCase();
            const combo = cls + ' ' + parentCls;
            const isCurrent = /active|current|selected/.test(combo);
            const isWrong = /wrong|incorrect|red|fail|cross/.test(combo);
            const isCorrect = /correct|green|pass|tick/.test(combo) && !isWrong;
            const isAnswered = isWrong || isCorrect || /done|complete|answered|submitted/.test(combo);
            progressSteps.push({
                label: txt,
                current: isCurrent,
                answered: isAnswered,
                wrong: isWrong,
                correct: isCorrect,
            });
        }
    }

    let overlayLessonBanner = '';
    for (const hdr of document.querySelectorAll('header, [class*="header"], [class*="top-bar"], [class*="overlay"] > div, .c_course-head')) {
        const r = hdr.getBoundingClientRect();
        if (r.top >= 0 && r.top < 110 && r.height >= 36 && r.height <= 140 && r.width > 400) {
            const lines = (hdr.innerText || '').split('\\n').map(s => s.trim()).filter(s => s && !ICON_NAMES.test(s));
            if (lines.length >= 2 && /^(Listening|Reading|Speaking|Writing)$/i.test(lines[0])) {
                overlayLessonBanner = `${lines[0]} :: ${lines[1]}`;
                break;
            }
        }
    }

    const ytUrls = [];
    for (const a of document.querySelectorAll('a[href*="youtube"], a[href*="youtu.be"]')) {
        if (a.href) ytUrls.push(a.href);
    }
    for (const ifr of document.querySelectorAll('iframe[src*="youtube"], iframe[data-src*="youtube"], iframe[src*="youtu.be"]')) {
        if (ifr.src) ytUrls.push(ifr.src);
        const dsrc = ifr.getAttribute('data-src');
        if (dsrc) ytUrls.push(dsrc);
    }
    for (const meta of document.querySelectorAll('link[rel="canonical"][href*="youtube"], meta[property="og:url"][content*="youtube"]')) {
        const val = meta.href || meta.content;
        if (val) ytUrls.push(val);
    }
    if ((window.location.href || '').includes('youtube') || document.querySelector('.ytp-title-link, #movie_player')) {
        const titleLink = document.querySelector('a.ytp-title-link');
        if (titleLink && titleLink.href) ytUrls.push(titleLink.href);
        const htmlSnippet = (document.documentElement?.innerHTML || '').slice(0, 60000);
        const idMatches = htmlSnippet.match(/(?:watch\\?[^"'\\s<>]*v=|embed\\/|youtu\\.be\\/|"video_id"\\s*:\\s*")[A-Za-z0-9_-]{11}/g);
        if (idMatches) ytUrls.push(...idMatches);
    }

    const candidates = document.querySelectorAll(
        'a, button, input, select, textarea, label, [role="button"], [role="radio"], [role="checkbox"], [role="tab"], [onclick], [tabindex], div, span, li'
    );

    let hasDisabledSubmit = false;
    let hasEnabledNextOrResults = false;

    for (const el of candidates) {
        const rect = el.getBoundingClientRect();
        if (rect.width < 12 || rect.height < 12) continue;
        if (rect.width > 950 && rect.height > 500) continue;

        const style = window.getComputedStyle(el);
        if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') continue;

        if (isInsideExtendedSection(el)) continue;

        const tag = el.tagName.toLowerCase();
        const isNativeInteractive = ['a', 'button', 'input', 'select', 'textarea', 'label'].includes(tag)
            || ['button', 'radio', 'checkbox', 'tab'].includes(el.getAttribute('role'))
            || el.hasAttribute('onclick')
            || (el.hasAttribute('tabindex') && el.getAttribute('tabindex') !== '-1');
        const isPointerCard = !isNativeInteractive && style.cursor === 'pointer';

        const rawText = (el.innerText || '').replace(/\\s+/g, ' ').trim();
        const isActionBox = !isNativeInteractive && !isPointerCard
            && rect.width >= 36 && rect.width <= 550
            && rect.height >= 20 && rect.height <= 320
            && /^(Challenging|Easy|Start Lessons?|Begin|Next Question|Next|Continue|Submit|Results?|Finish|Check|Confirm|OK|Back to Modules|Text \\d+|Transcript|Tapescript)\\b/i.test(rawText);

        if (!isNativeInteractive && !isPointerCard && !isActionBox) continue;

        const label = getLabel(el);
        if (!label || EXTENDED_RE.test(label)) continue;

        const boxKey = `${Math.round(rect.left)}_${Math.round(rect.top)}_${Math.round(rect.width)}_${label.slice(0, 30)}`;
        if (seenBoxes.has(boxKey)) continue;
        seenBoxes.add(boxKey);

        const id = nextId++;
        el.setAttribute('data-ai-id', String(id));

        const state = getState(el);
        const lowLbl = label.trim().toLowerCase();
        if (lowLbl.startsWith('submit') && state.includes('disabled')) {
            hasDisabledSubmit = true;
        }
        if ((lowLbl.startsWith('next question') || lowLbl === 'next' || lowLbl.startsWith('results')) && !state.includes('disabled')) {
            hasEnabledNextOrResults = true;
        }

        const normTag = el.getAttribute('role') || (tag === 'input' ? `input:${(el.type || 'text').toLowerCase()}` : tag);
        const item = {
            id,
            tag: normTag,
            text: label,
            pos: { x: Math.round(rect.left), y: Math.round(rect.top + window.scrollY) },
        };
        if (isFillableControl(el)) {
            const bInfo = getBlankPositionInfo(el);
            item.blank_index = bInfo.index;
            item.total_blanks = bInfo.total;
            if (bInfo.total > 1 && tag !== 'select') {
                item.one_word_only = true;
            }
        }
        const cls = (typeof el.className === 'string' ? el.className : '').toLowerCase();
        const optType = getOptionType(el);
        if (cls.includes('c_answer') || optType) {
            item.is_answer_option = true;
            if (optType) item.option_type = optType;
        }
        if (state) item.state = state;
        if (el.name) item.group = el.name;
        if (tag === 'select') {
            item.options = Array.from(el.options).map(o => o.text.trim()).filter(Boolean);
        }
        elements.push(item);
    }

    const wrongNodes = Array.from(document.querySelectorAll(
        '[class*="c_answer-wrong"], [class*="answer-wrong"], [class*="is-wrong"], [class*="incorrect"]'
    )).filter(isVisibleNode);
    const correctNodes = Array.from(document.querySelectorAll(
        '[class*="c_answer-correct"], [class*="answer-correct"], [class*="is-correct"]'
    )).filter(isVisibleNode);

    const hasGradedOption = wrongNodes.length > 0 || correctNodes.length > 0;
    const questionComplete = hasDisabledSubmit || hasEnabledNextOrResults || hasGradedOption;

    let isWrong = wrongNodes.length > 0;
    let isCorrect = correctNodes.length > 0 && !isWrong;
    const submittedValues = [];
    const revealedAnswers = [];

    const curStepObj = progressSteps.find(s => s.current);
    if (curStepObj) {
        if (curStepObj.wrong) isWrong = true;
        else if (curStepObj.correct && !isWrong) isCorrect = true;
    }

    const parseRgb = (rgbStr) => {
        const m = String(rgbStr || '').match(/rgba?\\((\\d+),\\s*(\\d+),\\s*(\\d+)/i);
        return m ? [parseInt(m[1], 10), parseInt(m[2], 10), parseInt(m[3], 10)] : null;
    };

    const qScope = document.querySelector('[name="question"], .c_question-body') || document.body;
    if (qScope) {
        for (const ctrl of qScope.querySelectorAll('input, select, textarea')) {
            if (!isFillableControl(ctrl) || !isVisibleNode(ctrl)) continue;
            let val = '';
            if (ctrl.tagName === 'SELECT') {
                const opt = ctrl.options[ctrl.selectedIndex];
                if (opt) val = opt.text.trim();
            } else {
                val = (ctrl.value || '').trim();
            }
            if (val && !val.startsWith('--') && !submittedValues.includes(val)) {
                submittedValues.push(val);
            }
            if (questionComplete) {
                const st = window.getComputedStyle(ctrl);
                const parentSt = ctrl.parentElement ? window.getComputedStyle(ctrl.parentElement) : null;
                for (const rgb of [parseRgb(st.borderColor), parseRgb(st.color), parentSt && parseRgb(parentSt.borderColor)]) {
                    if (!rgb) continue;
                    const [r, g, b] = rgb;
                    if (r > 175 && g < 110 && b < 110) isWrong = true;
                    else if (g > 135 && r < 110 && !isWrong) isCorrect = true;
                }
            }
        }
        for (const optEl of qScope.querySelectorAll('[class*="c_answer"], [option-type] label')) {
            if (!isVisibleNode(optEl)) continue;
            const cls = (typeof optEl.className === 'string' ? optEl.className : '').toLowerCase();
            const inp = getAssociatedInput(optEl);
            const txt = (optEl.innerText || '').replace(/\\s+/g, ' ').trim();
            if (!txt) continue;
            if ((inp && inp.checked) || /active|selected|checked|chosen/.test(cls)) {
                if (!submittedValues.includes(txt)) submittedValues.push(txt);
            }
            if (/c_answer-correct|answer-correct|is-correct/.test(cls)) {
                if (!revealedAnswers.includes(txt)) revealedAnswers.push(txt);
            }
        }
        for (const rev of qScope.querySelectorAll('[class*="correct-answer"], [class*="answer-key"]')) {
            if (!isVisibleNode(rev)) continue;
            const txt = (rev.innerText || '').replace(/\\s+/g, ' ').trim();
            if (txt && txt.length <= 80 && !revealedAnswers.includes(txt)) {
                revealedAnswers.push(txt);
            }
        }
    }

    const checkedOptionInputs = Array.from(document.querySelectorAll('[option-type] input:checked, .c_entry-field input:checked'));
    const hasCheckedOption = checkedOptionInputs.length > 0;
    const hasCheckedRadio = checkedOptionInputs.some(inp => (inp.type || '').toLowerCase() === 'radio');

    const headings = Array.from(document.querySelectorAll('h1, h2, h3'))
        .map(h => h.innerText.replace(/\\s+/g, ' ').trim())
        .filter(Boolean)
        .slice(0, 8);

    let leftPaneEl = null;
    let rightPaneEl = null;
    let bestLeftScore = -1;
    let bestRightScore = -1;

    const paneCandidates = document.querySelectorAll(
        '[name="resource"], [name="question"], .c_resource-body, .c_question-body, view, part, div, section, article, main'
    );

    for (const el of paneCandidates) {
        const r = el.getBoundingClientRect();
        if (r.top < topCutoff || r.height < 140 || r.width < 200) continue;
        if (r.width > vw * 0.68) continue;

        const style = window.getComputedStyle(el);
        if (style.display === 'none' || style.visibility === 'hidden') continue;

        const centerX = r.left + r.width * 0.5;
        const isResource = el.getAttribute('name') === 'resource' || el.classList.contains('c_resource-body');
        const isQuestion = el.getAttribute('name') === 'question' || el.classList.contains('c_question-body');
        const isScrollable = ['auto', 'scroll', 'overlay'].includes(style.overflowY) && el.scrollHeight > el.clientHeight + 10;
        const textLen = (el.innerText || '').trim().length;
        const hasMedia = Boolean(el.querySelector('img, canvas, svg, iframe'));

        if (centerX < midX || isResource) {
            if (isQuestion) continue;
            const score = (isResource ? 50000 : 0) + (isScrollable ? 10000 : 0) + (hasMedia ? 3000 : 0) + textLen + r.height;
            if (score > bestLeftScore && (textLen > 0 || hasMedia || isResource)) {
                bestLeftScore = score;
                leftPaneEl = el;
            }
        } else {
            if (isResource) continue;
            const score = (isQuestion ? 50000 : 0) + (isScrollable ? 10000 : 0) + textLen + r.height;
            if (score > bestRightScore && textLen > 0) {
                bestRightScore = score;
                rightPaneEl = el;
            }
        }
    }

    const extractPaneWithBlankMarkers = (paneEl) => {
        if (!paneEl) return '';
        const origInputs = Array.from(paneEl.querySelectorAll('input, select, textarea'));
        const visibleFillables = origInputs.filter(c => isFillableControl(c) && isVisibleNode(c));
        if (visibleFillables.length === 0) {
            return (paneEl.innerText || '').replace(/\\n{3,}/g, '\\n\\n').trim();
        }
        const clone = paneEl.cloneNode(true);
        const cloneInputs = Array.from(clone.querySelectorAll('input, select, textarea'));
        const total = visibleFillables.length;
        visibleFillables.forEach((origCtrl, k) => {
            const rawPos = origInputs.indexOf(origCtrl);
            if (rawPos !== -1 && cloneInputs[rawPos]) {
                const valHint = origCtrl.value ? `="${origCtrl.value}"` : '';
                const unitHint = origCtrl.tagName === 'SELECT'
                    ? 'DROPDOWN'
                    : (total > 1 ? '1 word' : 'blank');
                cloneInputs[rawPos].replaceWith(
                    document.createTextNode(` [BLANK #${k + 1} (${unitHint})${valHint}] `)
                );
            }
        });
        return (clone.innerText || '').replace(/\\n{3,}/g, '\\n\\n').trim();
    };

    const leftPaneText = extractPaneWithBlankMarkers(leftPaneEl);
    const rightPaneText = extractPaneWithBlankMarkers(rightPaneEl);

    const leftPaneHasMedia = Boolean(leftPaneEl && leftPaneEl.querySelector('img, canvas, svg, video, audio, iframe'));
    const fullBody = (document.body?.innerText || '').replace(/\\n{3,}/g, '\\n\\n').trim();

    return {
        nextId,
        isTopWindow,
        overlayLessonBanner,
        questionComplete,
        gradingResult: {
            isWrong,
            isCorrect,
            submittedValues,
            revealedAnswers,
        },
        hasCheckedOption,
        hasCheckedRadio,
        ytUrls,
        headings,
        progressSteps,
        leftPaneText: leftPaneText.slice(0, 12000),
        leftPaneHasMedia,
        rightPaneText: rightPaneText.slice(0, 4500),
        fallbackBodyText: fullBody.slice(0, 8000),
        elements,
    };
}
"""

SCROLL_PROBE_JS = """
(args) => {
    const mode = args.mode || 'inspect';
    const delta = args.delta || 0;
    const isTopWindow = (window === window.top);
    const vw = window.innerWidth || document.documentElement.clientWidth || 1280;
    const midX = vw * 0.54;

    const validTargets = [];
    const candidates = Array.from(document.querySelectorAll('view, [name="resource"], .p_body, div, section, article, main, aside'));
    if (!isTopWindow && document.scrollingElement) {
        candidates.push(document.scrollingElement);
    }

    for (const el of candidates) {
        const maxScroll = el.scrollHeight - el.clientHeight;
        if (maxScroll <= 20) continue;

        const isDocRoot = (el === document.scrollingElement || el === document.documentElement || el === document.body);
        const style = window.getComputedStyle(el);
        const oy = (style.overflowY || '').toLowerCase();

        if (!isDocRoot && !['auto', 'scroll', 'overlay'].includes(oy)) continue;
        if (isDocRoot && oy === 'hidden') continue;

        let rect = null;
        if (isDocRoot) {
            rect = { left: 0, top: 0, width: vw, height: window.innerHeight || 600 };
        } else {
            const r = el.getBoundingClientRect();
            if (r.height < 140 || r.width < 180) continue;
            if (r.width > vw * 0.70) continue;
            if ((r.left + r.width * 0.5) > midX) continue;
            rect = { left: r.left, top: r.top, width: r.width, height: r.height };
        }

        const isResource = Boolean(el.querySelector('[name="resource"]') || el.getAttribute('name') === 'resource');
        const score = (isResource ? 20000 : 0) + maxScroll * 5 + rect.height;
        validTargets.push({ el, rect, maxScroll, score });
    }

    if (validTargets.length === 0) return null;
    validTargets.sort((a, b) => b.score - a.score);

    const best = validTargets[0];
    const target = best.el;

    if (mode === 'set_top') {
        target.scrollTop = 0;
    } else if (mode === 'scroll_by') {
        target.scrollTop = Math.max(0, Math.min(target.scrollHeight - target.clientHeight, target.scrollTop + delta));
    }

    const maxScroll = Math.max(1, target.scrollHeight - target.clientHeight);
    return {
        scrollTop: Math.round(target.scrollTop),
        scrollHeight: Math.round(target.scrollHeight),
        clientHeight: Math.round(target.clientHeight),
        pct: Math.round((target.scrollTop / maxScroll) * 100),
        atBottom: (target.scrollTop + target.clientHeight >= target.scrollHeight - 12),
        rect: {
            x: Math.max(0, best.rect.left),
            y: Math.max(0, best.rect.top),
            width: best.rect.width,
            height: best.rect.height,
        },
    };
}
"""

PASSAGE_READY_JS = """
() => {
    const imgs = Array.from(document.querySelectorAll('img'));
    if (imgs.length > 0 && !imgs.every(img => img.complete && img.naturalWidth > 0)) {
        return false;
    }
    const res = document.querySelector('[name="resource"], .c_resource-body');
    if (res) {
        const hasText = (res.innerText || '').trim().length > 20;
        const hasLoadedImg = Array.from(res.querySelectorAll('img')).some(i => i.complete && i.naturalWidth > 40);
        const hasCanvasOrSvg = Boolean(res.querySelector('canvas, svg'));
        return hasText || hasLoadedImg || hasCanvasOrSvg;
    }
    return true;
}
"""


def cleanup_dom_markers(page) -> None:
    for f in page.frames:
        try:
            f.evaluate(CLEANUP_IDS_JS)
        except Exception:
            continue




def wait_for_passage_ready(page) -> None:
    for _ in range(15):
        all_ready = True
        for f in page.frames:
            if "youtube" in (f.url or "").lower():
                continue
            try:
                if not f.evaluate(PASSAGE_READY_JS):
                    all_ready = False
            except Exception:
                continue
        if all_ready:
            return
        time.sleep(0.25)








# capture_passage_with_natural_scroll moved to screenshot_manager.py; runtime binding below.


def ensure_referenced_text_tab(
    page,
    state: dict,
    frame_map: dict,
    kinematics: HumanKinematics,
    current_text_tab: str,
) -> tuple[bool, str]:
    q_text = state.get("right_question_pane") or state.get("full_page_fallback") or ""
    match = TEXT_REF_RE.search(q_text)
    if not match:
        return False, current_text_tab

    wanted = f"text {match.group(1)}".lower()
    if current_text_tab == wanted:
        return False, current_text_tab

    for el in state.get("elements", []):
        lbl = (el.get("text") or "").strip().lower()
        if lbl == wanted or lbl.startswith(wanted + " "):
            if any(k in el.get("state", "") for k in ("active", "selected", "highlighted")):
                return False, wanted
            frame = frame_map.get(el["id"])
            if frame:
                try:
                    loc = frame.locator(f'[data-ai-id="{el["id"]}"]').first
                    kinematics.click_locator(page, loc)
                    print(f"   -> Switched passage tab to '{el['text']}' as referenced by question.")
                    time.sleep(0.45)
                    return True, wanted
                except Exception:
                    pass
    return False, current_text_tab


from video_extraction import try_open_builtin_transcript as _phase1_try_open_builtin_transcript
try_open_builtin_transcript = bind_function(_phase1_try_open_builtin_transcript, globals())


def simulate_reading_delay(
    text_content: str,
    image_count: int,
    reading_wpm: int,
    pacing_style: str,
    stop_event: threading.Event | None = None,
) -> None:
    if not SIMULATE_HUMAN_TIMING:
        return
    words = len((text_content or "").split())
    wpm = float(max(220, reading_wpm))
    if pacing_style == "relaxed":
        wpm *= 0.90
    elif pacing_style == "focused":
        wpm *= 1.15

    if words > 0:
        est = (words / wpm) * 60.0
        wait_sec = max(7.0, min(16.0, est * random.uniform(0.75, 1.0)))
    else:
        wait_sec = random.uniform(7.5, 11.5) + min(4.0, image_count * 0.8)

    print(f"Skimming passage ({wait_sec:.1f}s, style={pacing_style})...")
    interruptible_sleep(wait_sec, stop_event)


def get_question_think_delay(pacing_style: str) -> float:
    if pacing_style == "focused":
        mean_sec = 2.0
    elif pacing_style == "relaxed":
        mean_sec = 3.4
    else:
        mean_sec = 2.6
    delay = random.lognormvariate(math.log(mean_sec), 0.28)
    return max(1.4, min(4.8, delay))




# scan_once moved to page_observer.py; runtime binding below.


# observe_browser moved to page_observer.py; runtime binding below.






from lesson_navigation import is_difficulty_modal_open as _phase4_nav_is_difficulty_modal_open
is_difficulty_modal_open = bind_function(_phase4_nav_is_difficulty_modal_open, globals())


from lesson_navigation import handle_difficulty_modal as _phase4_nav_handle_difficulty_modal
handle_difficulty_modal = bind_function(_phase4_nav_handle_difficulty_modal, globals())


from lesson_navigation import manage_submenu_navigation as _phase4_nav_manage_submenu_navigation
manage_submenu_navigation = bind_function(_phase4_nav_manage_submenu_navigation, globals())


from lesson_navigation import manage_module_skills as _phase4_nav_manage_module_skills
manage_module_skills = bind_function(_phase4_nav_manage_module_skills, globals())




from lesson_navigation import is_student_voice_terminal as _phase4_nav_is_student_voice_terminal
is_student_voice_terminal = bind_function(_phase4_nav_is_student_voice_terminal, globals())






from lesson_completion import is_lesson_already_finished as _phase4_is_lesson_already_finished
is_lesson_already_finished = bind_function(_phase4_is_lesson_already_finished, globals())








from lesson_completion import is_answer_already_chosen as _phase4_is_answer_already_chosen
is_answer_already_chosen = bind_function(_phase4_is_answer_already_chosen, globals())


from action_executor import submit_chosen_answer as _phase3_submit_chosen_answer
submit_chosen_answer = bind_function(_phase3_submit_chosen_answer, globals())


from action_executor import advance_completed_question as _phase3_advance_completed_question
advance_completed_question = bind_function(_phase3_advance_completed_question, globals())


from lesson_navigation import _lesson_overlay_evidence as _phase4_nav__lesson_overlay_evidence
_lesson_overlay_evidence = bind_function(_phase4_nav__lesson_overlay_evidence, globals())


from lesson_navigation import _overlay_still_open as _phase4_nav__overlay_still_open
_overlay_still_open = bind_function(_phase4_nav__overlay_still_open, globals())


from lesson_navigation import _click_score_screen_x_by_position as _phase4_nav__click_score_screen_x_by_position
_click_score_screen_x_by_position = bind_function(_phase4_nav__click_score_screen_x_by_position, globals())


from lesson_navigation import close_overlay_and_exit as _phase4_nav_close_overlay_and_exit
close_overlay_and_exit = bind_function(_phase4_nav_close_overlay_and_exit, globals())


# === LLM DECISION ENGINE ===
# Phase 3: keep the existing public entry point bound to the live engine state.
from decision_engine import decide_next_actions as _phase3_decide_next_actions
decide_next_actions = bind_function(_phase3_decide_next_actions, globals())
from decision_engine import process_decision as _phase3_process_decision
process_decision = bind_function(_phase3_process_decision, globals())


from action_executor import _expand_multiword_blank_actions as _phase3__expand_multiword_blank_actions
_expand_multiword_blank_actions = bind_function(_phase3__expand_multiword_blank_actions, globals())


from action_executor import _is_explicit_nav_control as _phase3__is_explicit_nav_control
_is_explicit_nav_control = bind_function(_phase3__is_explicit_nav_control, globals())


from action_executor import capitalize_sentence_initial_blank
from action_executor import execute_actions as _phase3_execute_actions
execute_actions = bind_function(_phase3_execute_actions, globals())


# === AGENT WORKER ===
# Passive, metadata-only network audit. No request bodies, cookies, headers,
# query strings, response bodies, or credentials are persisted.
NETWORK_AUDIT_FILE = BASE_DIR / "network-audit.jsonl"

from diagnostics import install_network_audit as _phase1_install_network_audit
install_network_audit = bind_function(_phase1_install_network_audit, globals())

def run_agent_session(
    selected_model: str,
    stop_event: threading.Event,
    on_lesson_count_changed,
    on_pull_progress=None,
    get_incorrect_rate_pct=DEFAULT_INCORRECT_RATE,
    vram_profile: str = DEFAULT_VRAM_PROFILE,
    thinking_mode: bool = False,
) -> None:
    if sync_playwright is None:
        raise RuntimeError(
            f"Playwright is not installed in {sys.executable}. "
            f"Run: \"{sys.executable}\" -m pip install playwright youtube-transcript-api"
        )

    model = (selected_model or PREFERRED_MODEL).strip()
    memory = load_memory()

    if model.startswith("openrouter/"):
        verify_openrouter_vision_model(model[len("openrouter/"):])

    ensure_isolated_chrome(stop_event)
    if not model.startswith(("openrouter/", "orcarouter/")):
        ensure_ollama_server(stop_event)
    if stop_event.is_set():
        return

    installed = get_installed_models() if not model.startswith(("openrouter/", "orcarouter/")) else []
    if not model.startswith(("openrouter/", "orcarouter/")) and not is_model_installed(installed, model):
        print(f"Selected model '{model}' is not installed locally yet — pulling automatically...")
        pull_ollama_model_stream(
            model,
            on_pull_progress or (lambda s, c, t: None),
            stop_event,
        )
        print(f"Model '{model}' downloaded and ready!")
        if stop_event.is_set():
            return

    vision_enabled = model.startswith(("openrouter/", "orcarouter/")) or is_vision_model(model)
    profile = memory.get("student_profile", {})

    def _current_err_rate() -> int:
        val = get_incorrect_rate_pct() if callable(get_incorrect_rate_pct) else get_incorrect_rate_pct
        return max(0, min(100, int(val)))

    kinematics = HumanKinematics(typing_wpm=int(profile.get("typing_wpm_mean", 62)))
    media_tracker = MediaSessionTracker()
    history: list[str] = []
    session_verified_skills: set[str] = set()
    session_completed: set[str] = set()
    question_miss_decisions: dict[str, bool] = {}

    def _idiom_key(value: str) -> str:
        return re.sub(r"\s+", " ", str(value).strip().casefold().strip(" .!?"))

    def _one_use_word_bank(state_obj: dict) -> bool:
        # Only activate when the lesson explicitly requires unique answers.
        content = " ".join(str(state_obj.get(k) or "") for k in
                           ("left_passage_pane", "right_question_pane", "lesson_banner"))
        return bool(re.search(r"each\s+(?:idiom|word|phrase|expression)\s+can\s+be\s+used\s+only\s+once|"
                              r"(?:use|used)\s+each\s+(?:idiom|word|phrase|expression)\s+only\s+once", content, re.I))

    def _selected_word_bank_values(actions: list[dict]) -> list[str]:
        return [str(a.get("value", "")).strip() for a in actions
                if a.get("action") in ("select", "fill", "type") and str(a.get("value", "")).strip()]

    def _idiom_bank(state_obj: dict) -> list[str]:
        left = str(state_obj.get("left_passage_pane") or "")
        # The left pane contains the instructions followed by one idiom per line.
        lines = [re.sub(r"\s+", " ", line).strip() for line in left.splitlines()]
        start = next((i for i, line in enumerate(lines) if "used only once" in line.lower()), -1)
        if start < 0:
            return []
        candidates = [line for line in lines[start + 1:] if line]
        return candidates[:32]

    def _invalid_idiom_values(state_obj: dict, values: list[str]) -> list[str]:
        if not _one_use_word_bank(state_obj):
            return []
        bank = {_idiom_key(w) for w in _idiom_bank(state_obj)}
        locked = reserved_used_words | {_idiom_key(w) for w in confirmed_used_words}
        return [w for w in values if (bank and _idiom_key(w) not in bank) or _idiom_key(w) in locked]

    confirmed_used_words: list[str] = []
    reserved_used_words: set[str] = set()
    reusable_wrong_words: list[dict] = []
    graded_q_keys: set[str] = set()
    last_submitted_words: list[str] = []
    last_submitted_step: str = ""

    def _record_grading_outcome(
        state_obj: dict,
        fallback_words: list[str],
        fallback_step: str,
        writing_active: bool,
        was_intentional_miss: bool = False,
    ) -> None:
        gr = state_obj.get("grading_result") or {}
        is_wrong = bool(gr.get("is_wrong"))
        is_correct = bool(gr.get("is_correct"))
        if not is_wrong and not is_correct:
            return

        step_label = state_obj.get("lesson_progress", {}).get("current_step") or fallback_step or "Unknown"
        q_sig = f"{step_label}::{(state_obj.get('right_question_pane') or '')[:60]}"
        if q_sig in graded_q_keys:
            return
        graded_q_keys.add(q_sig)

        dom_vals = [v for v in gr.get("submitted_values", []) if v]
        used_words = dom_vals if dom_vals else list(fallback_words)
        revealed = [v for v in gr.get("revealed_answers", []) if v]
        feedback_text = re.sub(r"\s+", " ", gr.get("feedback_text", "") or "").strip()

        TELEMETRY.questions += 1
        if is_wrong:
            TELEMETRY.incorrect += 1
            for w in used_words:
                confirmed_used_words[:] = [x for x in confirmed_used_words if x.lower() != w.lower()]
                if not any(item.get("word", "").lower() == w.lower() for item in reusable_wrong_words):
                    reusable_wrong_words.append({
                        "question": step_label,
                        "word": w,
                        "note": "Submitted on an INCORRECT question — still available to reuse!",
                    })
            for rev in revealed:
                if not any(x.lower() == rev.lower() for x in confirmed_used_words):
                    confirmed_used_words.append(rev)
                reusable_wrong_words[:] = [
                    item for item in reusable_wrong_words
                    if item.get("word", "").lower() != rev.lower()
                ]
            if not was_intentional_miss:
                question_text = (state_obj.get("right_question_pane") or "").strip()
                learned = memory.setdefault("learned_answer_corrections", [])
                dedupe_key = normalize_item_title(f"{active_lesson_id} {step_label} {question_text[:160]}")
                learned[:] = [item for item in learned if item.get("dedupe_key") != dedupe_key]
                learned.append({
                    "dedupe_key": dedupe_key,
                    "lesson": active_lesson_id,
                    "question": step_label,
                    "question_text": question_text[:700],
                    "submitted": used_words,
                    "correct_answer": revealed,
                    "explanation": feedback_text[:1800],
                    "learned_at": datetime.datetime.now().isoformat(timespec="seconds"),
                })
                if len(learned) > 250:
                    del learned[:-250]
                save_memory(memory)
                print(f"   -> [Correction Learning] Genuine mistake on {step_label}: wrong={used_words}, correct={revealed or ['shown in feedback']}.")
                if feedback_text:
                    print(f"      Lightbulb/answer feedback: {feedback_text[:420]}")
                history.append(
                    f"[LEARNED GENUINE ERROR] question={question_text[:350]!r}; wrong={used_words}; "
                    f"correct={revealed}; explanation={feedback_text[:900]!r}"
                )
            else:
                print(f"   -> [Intentional Miss] {step_label}: not added to correction memory.")

            if writing_active and used_words:
                print(
                    f"   -> [Writing Word-Bank Recovery] {step_label} graded WRONG — "
                    f"word(s) {used_words} released and ALLOWED FOR REUSE!"
                )
                history.append(
                    f"[GRADED WRONG on {step_label}] Word(s) {used_words} were INCORRECT — "
                    f"DO NOT lock them out; they are STILL UNUSED and CAN be reused!"
                )
        elif is_correct:
            TELEMETRY.correct += 1
            for w in used_words:
                reusable_wrong_words[:] = [
                    item for item in reusable_wrong_words
                    if item.get("word", "").lower() != w.lower()
                ]
                if not any(x.lower() == w.lower() for x in confirmed_used_words):
                    confirmed_used_words.append(w)
            if writing_active and used_words:
                print(
                    f"   -> [Writing Word-Bank] {step_label} graded CORRECT — "
                    f"locking used word(s) {used_words}."
                )

    cached_images: list[str] = []
    cached_yt_id = ""
    cached_yt_transcript = ""
    embedded_audio_attempted = False
    active_text_tab = ""
    active_lesson_id = ""
    active_theme = ""
    submenu_bounce_counter: dict = {}
    active_module = ""
    active_skill = ""
    active_skill_category = ""
    pacing_style = "focused"
    lesson_started_at = 0.0
    submitted_in_lesson = 0
    student_voice_submitted = False
    student_voice_option_chosen = False
    lessons_completed_this_run = 0
    simulated_reading_done = False
    login_notice_shown = False

    init_err_rate = _current_err_rate()
    print(
        f"Driver: {'Patchright (stealth CDP)' if USING_PATCHRIGHT else 'Playwright'} | "
        f"Selected Model: {model} (vision={'on' if vision_enabled else 'off'}) | "
        f"Run mode: unlimited | GPU mode: {vram_profile} | AI thinking: {'on' if thinking_mode else 'off'} | Error rate: {init_err_rate}%"
    )

    with sync_playwright() as p:
        with _phase2_browser.managed_lms_connection(
            p, CDP_URL, WISEMAN_START_URL, cleanup_dom_markers
        ) as (browser, context):
            install_network_audit(context)

            step = 0
            stalled_next_clicks = 0
            pending_submitted_step = None
            pending_submit_waits = 0
            while True:
                step += 1
                if stop_event.is_set():
                    print("\nAgent stopped by user.")
                    break


                page, state, frame_map = observe_browser(
                    context, memory, active_theme, session_completed
                )

                if is_login_screen(state):
                    if try_login_with_saved_credentials(page, state, memory, kinematics):
                        login_notice_shown = True
                        cleanup_dom_markers(page)
                        interruptible_sleep(2.0, stop_event)
                        continue
                    if not login_notice_shown:
                        print("\n[Login Required] Please log in to your Wiseman account in Chrome...")
                        login_notice_shown = True
                    cleanup_dom_markers(page)
                    interruptible_sleep(1.5, stop_event)
                    continue
                login_notice_shown = False

                prog = state["lesson_progress"]
                total_q = prog["total_questions_detected"]
                modal_open = is_difficulty_modal_open(state)
                in_exercise = (total_q > 0 or bool(state["lesson_banner"])) and not modal_open

                if not in_exercise and not modal_open:
                    if state["page_type"] == "theme_list":
                        active_module = ""
                    if state["page_type"] == "module_list" and state["headings"]:
                        active_theme = state["headings"][0]
                        annotate_completed_menu_items(state, memory, active_theme, session_completed)
                    elif state["page_type"] == "skill_list" and state["headings"]:
                        active_module = state["headings"][0]

                if state["lesson_banner"]:
                    active_skill = state["lesson_banner"]
                    prefix = state["lesson_banner"].split("::")[0].strip().capitalize()
                    if prefix in SKILL_ORDER:
                        active_skill_category = prefix

                is_writing_task = (
                    active_skill_category.lower() == "writing"
                    or state.get("lesson_banner", "").strip().lower().startswith("writing")
                )

                lesson_id = state["lesson_banner"] or (f"{active_module}::{total_q}" if in_exercise else "")
                if in_exercise and lesson_id and lesson_id != active_lesson_id:
                    student_voice_submitted = False
                    student_voice_option_chosen = False
                    active_lesson_id = lesson_id
                    submitted_in_lesson = 0
                    cached_images = []
                    cached_yt_id = ""
                    cached_yt_transcript = ""
                    embedded_audio_attempted = False
                    active_text_tab = ""
                    simulated_reading_done = False
                    question_miss_decisions.clear()
                    confirmed_used_words.clear()
                    reserved_used_words.clear()
                    reusable_wrong_words.clear()
                    graded_q_keys.clear()
                    last_submitted_words.clear()
                    last_submitted_step = ""
                    media_tracker.reset()
                    lesson_started_at = time.time()

                    pacing_style = random.choice(["focused", "relaxed", "careful"])
                    q_label = f" ({total_q} Qs)" if total_q > 0 else ""
                    acc_note = (
                        "100% accuracy (Writing mode + wrong-answer word reuse)"
                        if is_writing_task
                        else f"Error rate: {_current_err_rate()}%"
                    )
                    print(
                        f"\n=== Entered Lesson: {active_lesson_id}{q_label} | "
                        f"Pacing: {pacing_style} | {acc_note} ==="
                    )

                if modal_open:
                    if handle_difficulty_modal(page, state, frame_map, kinematics):
                        cleanup_dom_markers(page)
                        interruptible_sleep(random.uniform(0.70, 1.20), stop_event)
                        continue

                if not in_exercise and not modal_open and state["page_type"] in ("theme_list", "module_list"):
                    handled_menu, chosen_title = manage_submenu_navigation(
                        page,
                        state,
                        frame_map,
                        kinematics,
                        memory,
                        active_theme,
                        session_completed,
                        submenu_bounce_counter,
                    )
                    if handled_menu:
                        if chosen_title:
                            if state["page_type"] == "theme_list":
                                active_theme = chosen_title
                            elif state["page_type"] == "module_list":
                                active_module = chosen_title
                        cleanup_dom_markers(page)
                        history.clear()
                        interruptible_sleep(random.uniform(0.75, 1.25), stop_event)
                        continue

                if not in_exercise and not modal_open and state["page_type"] == "skill_list":
                    handled, chosen_skill = manage_module_skills(
                        page,
                        state,
                        frame_map,
                        kinematics,
                        memory,
                        active_theme,
                        active_module,
                        session_verified_skills,
                        session_completed,
                    )
                    if handled:
                        if chosen_skill:
                            active_skill_category = chosen_skill
                        cleanup_dom_markers(page)
                        history.clear()
                        interruptible_sleep(random.uniform(0.65, 1.15), stop_event)
                        continue

                if in_exercise:
                    already_done, reason = is_lesson_already_finished(state, submitted_in_lesson)
                    if already_done:
                        print(f"\n[Bailout] Task already finished ({reason}). Clicking 'X' to pick another task...")
                        full_tag = " :: ".join(x for x in (active_theme, active_module, active_skill) if x)
                        record_completed(
                            memory,
                            [full_tag or active_skill],
                            session_completed=session_completed,
                        )
                        if active_skill_category:
                            session_verified_skills.add(f"{active_theme}::{active_module}::{active_skill_category}")
                        if not close_overlay_and_exit(page, state, frame_map, kinematics):
                            create_diagnostic_bundle("score-screen X close failed", state, TELEMETRY.last_decision, page=page)
                            stop_event.set()
                            break
                        cleanup_dom_markers(page)
                        media_tracker.reset()
                        active_lesson_id = ""
                        cached_images = []
                        cached_yt_transcript = ""
                        history.clear()
                        interruptible_sleep(random.uniform(1.0, 1.8), stop_event)
                        continue

                if in_exercise and submitted_in_lesson > 0 and is_score_screen(state):
                    lessons_completed_this_run += 1
                    elapsed_lesson = time.time() - lesson_started_at if lesson_started_at else 0.0
                    full_tag = " :: ".join(x for x in (active_theme, active_module, active_skill) if x)
                    print(
                        f"\n=== Lesson #{lessons_completed_this_run} Complete ({elapsed_lesson:.0f}s)! "
                        f"Clicking 'X' to return to submenus... ==="
                    )
                    record_completed(
                        memory,
                        [full_tag or active_skill],
                        lesson_name=full_tag or active_lesson_id,
                        duration_sec=elapsed_lesson,
                        session_completed=session_completed,
                    )
                    on_lesson_count_changed(count_lessons_today(memory))
                    if active_skill_category:
                        session_verified_skills.add(f"{active_theme}::{active_module}::{active_skill_category}")
                    if not close_overlay_and_exit(page, state, frame_map, kinematics):
                        create_diagnostic_bundle("score-screen X close failed", state, TELEMETRY.last_decision, page=page)
                        stop_event.set()
                        break
                    cleanup_dom_markers(page)
                    media_tracker.reset()
                    active_lesson_id = ""
                    cached_images = []
                    cached_yt_transcript = ""
                    history.clear()
                    if SIMULATE_HUMAN_TIMING:
                        interruptible_sleep(random.uniform(2.0, 4.5), stop_event)
                    continue

                # Student Voice is a terminal survey, not another graded question.
                # LMS sometimes fails to mark its progress bubble as current (Unknown).
                if in_exercise and is_student_voice_terminal(state) and not is_score_screen(state):
                    print("[Student Voice] Terminal step detected; handling without AI navigation.")
                    terminal_elements = state.get("elements") or []
                    results_visible = any(
                        e.get("text", "").strip().lower().startswith(("results", "result"))
                        and "disabled" not in e.get("state", "")
                        for e in terminal_elements
                    )
                    if results_visible:
                        advanced = advance_completed_question(page, state, frame_map, kinematics, media_tracker, stop_event)
                        if not advanced:
                            create_diagnostic_bundle("Student Voice Results click failed", state, TELEMETRY.last_decision, page=page)
                            stop_event.set()
                            break
                        cleanup_dom_markers(page)
                        continue
                    # Choose an arbitrary available poll option, if one exists.
                    choices = [e for e in terminal_elements if e.get("tag", "").lower() in ("input:radio", "input:checkbox") and "disabled" not in e.get("state", "")]
                    if choices and not student_voice_option_chosen:
                        choice = random.choice(choices)
                        frame = frame_map.get(choice.get("id"))
                        if frame:
                            try:
                                kinematics.click_locator(page, frame.locator(f'[data-ai-id="{choice["id"]}"]').first)
                                student_voice_option_chosen = True
                                print("[Student Voice] Selected an available survey option.")
                                cleanup_dom_markers(page)
                                continue
                            except Exception as exc:
                                print(f"[Student Voice] Option click failed: {exc}")
                    if not student_voice_submitted:
                        sent = submit_chosen_answer(page, state, frame_map, kinematics, media_tracker, stop_event)
                        if sent:
                            student_voice_submitted = True
                            print("[Student Voice] Submitted; waiting for Results/score screen.")
                            cleanup_dom_markers(page)
                            continue
                    else:
                        # Allow asynchronous results rendering, but do not resubmit or exit blindly.
                        for _ in range(5):
                            interruptible_sleep(1.0, stop_event)
                            _, refreshed, _ = observe_browser(context, memory, active_theme, session_completed)
                            if is_score_screen(refreshed) or any(e.get("text", "").strip().lower().startswith("results") for e in refreshed.get("elements", [])):
                                break
                        else:
                            refreshed = None
                        if refreshed is not None:
                            cleanup_dom_markers(page)
                            continue
                    create_diagnostic_bundle("Student Voice did not reach Results", state, TELEMETRY.last_decision, page=page)
                    print("[Student Voice] No confirmed Results transition; stopping rather than looping or closing X.")
                    stop_event.set()
                    break

                if in_exercise and is_question_already_complete(state):
                    _record_grading_outcome(
                        state, last_submitted_words, last_submitted_step, is_writing_task
                    )
                    print(f"\n--- Step {step} | Question already complete -> advancing ---")
                    next_el = advance_completed_question(
                        page, state, frame_map, kinematics, media_tracker, stop_event
                    )
                    if next_el:
                        # The completed-question path already advanced; invalidate the
                        # one-shot Submit guard for the previous question immediately.
                        pending_submitted_step = None
                        pending_submit_waits = 0
                        cleanup_dom_markers(page)
                        if SIMULATE_HUMAN_TIMING:
                            interruptible_sleep(random.uniform(0.45, 0.90), stop_event)
                        _, after_state, _ = observe_browser(context, memory, active_theme, session_completed)
                        diff_summary = summarize_diff(state, after_state)
                        history.append(f"Step {step}: Pressed ['{next_el.get('text', '')[:35]}'] -> {diff_summary}")
                        print(f"Verified Result: {diff_summary}")
                        if diff_summary == "No major DOM/URL change detected.":
                            stalled_next_clicks += 1
                            print(f"[Navigation Guard] Next Question did not advance ({stalled_next_clicks}/2).")
                            if stalled_next_clicks >= 2:
                                create_diagnostic_bundle("Next Question did not advance", after_state, TELEMETRY.last_decision, page=page)
                                print("[Navigation Guard] Pausing session instead of clicking Next indefinitely.")
                                stop_event.set()
                                break
                        else:
                            stalled_next_clicks = 0
                        cleanup_dom_markers(page)
                        continue

                # Submit Guard disabled: normal observation and navigation decide next action.
                current_question_step = (prog.get("current_step") or "").strip()

                if in_exercise and is_answer_already_chosen(state):
                    print(f"\n--- Step {step} | Answer already chosen -> submitting ---")
                    pre_vals = list((state.get("grading_result") or {}).get("submitted_values", []))
                    if is_writing_task and _one_use_word_bank(state):
                        bad = _invalid_idiom_values(state, pre_vals)
                        if bad:
                            print(f"[Writing Word-Bank Guard] Submission stopped: invalid/reused idiom {bad}")
                            create_diagnostic_bundle("Invalid or reused writing idiom", state, TELEMETRY.last_decision, page=page)
                            stop_event.set()
                            break
                    sub_el = submit_chosen_answer(
                        page, state, frame_map, kinematics, media_tracker, stop_event
                    )
                    if sub_el:
                        if is_writing_task and _one_use_word_bank(state):
                            reserved_used_words.update(_idiom_key(w) for w in pre_vals if w)
                        submitted_in_lesson += 1
                        last_submitted_words = pre_vals
                        last_submitted_step = prog["current_step"]
                        cleanup_dom_markers(page)
                        if SIMULATE_HUMAN_TIMING:
                            interruptible_sleep(random.uniform(0.45, 0.90), stop_event)
                        _, after_state, _ = observe_browser(context, memory, active_theme, session_completed)
                        _record_grading_outcome(
                            after_state, last_submitted_words, last_submitted_step, is_writing_task
                        )
                        diff_summary = summarize_diff(state, after_state)
                        history.append(f"Step {step}: Submitted already-chosen answer ['{sub_el.get('text', '')[:35]}'] -> {diff_summary}")
                        print(f"Verified Result: {diff_summary}")
                        cleanup_dom_markers(page)
                        continue

                yt_id = state.get("youtube_video_id")
                if in_exercise and yt_id:
                    # Caption failure is not a hard media failure and must never block an entire skill.
                    quarantined_now, retry_now, reason_now = is_learning_item_quarantined(memory, f"youtube::{yt_id}")
                    if quarantined_now and reason_now != "transcript_unavailable":
                        print(f"[Media Guard] This exact video is unavailable until {retry_now} ({reason_now}).")
                        if not close_overlay_and_exit(page, state, frame_map, kinematics):
                            create_diagnostic_bundle("overlay close verification failed", state, TELEMETRY.last_decision, page=page)
                            stop_event.set(); break
                        cleanup_dom_markers(page); media_tracker.reset(); active_lesson_id = ""; cached_yt_id = ""; cached_yt_transcript = ""; history.clear()
                        continue
                    if yt_id != cached_yt_id:
                        cached_yt_id = yt_id
                        print(f"Detected YouTube video ({yt_id}). Fetching English transcript & duration...")
                        try:
                            cached_yt_transcript, est_dur = fetch_youtube_transcript_with_duration(yt_id)
                            print(f"Fetched transcript ({len(cached_yt_transcript)} chars, ~{int(est_dur)}s).")
                            media_tracker.start_playback(page, kinematics, est_dur)
                            # No artificial listening lead-in delay.
                            simulated_reading_done = True
                        except Exception as e:
                            page, state, frame_map, cached_yt_transcript, cached_images, fallback_done = resolve_youtube_fallback(
                                error=e, page=page, state=state, frame_map=frame_map,
                                kinematics=kinematics, video_id=yt_id, model=model,
                                stop_event=stop_event, vision_enabled=vision_enabled,
                                transcript=cached_yt_transcript, images=cached_images,
                                open_builtin=try_open_builtin_transcript,
                                observe=lambda: observe_browser(context, memory, active_theme, session_completed),
                                transcribe=transcribe_youtube_audio,
                                start_playback=lambda p, seconds: media_tracker.start_playback(p, kinematics, seconds),
                                capture_frames=capture_youtube_video_frames,
                                wait_passage=wait_for_passage_ready,
                                capture_passage=lambda p: capture_passage_with_natural_scroll(p, kinematics),
                            )
                            if fallback_done:
                                simulated_reading_done = True
                elif in_exercise and not modal_open and not is_question_already_complete(state):
                    # Embedded HTML5 videos have no YouTube ID. Sample actual player frames
                    # once per lesson instead of repeatedly photographing the paused poster.
                    if not embedded_audio_attempted and has_embedded_html5_video(page):
                        embedded_audio_attempted = True
                        cached_yt_transcript, cached_images, simulated_reading_done = resolve_embedded_video_evidence(
                            page=page, model=model, stop_event=stop_event,
                            vision_enabled=vision_enabled, existing_images=cached_images,
                            transcribe=lambda p, event: transcribe_embedded_audio(p, event),
                            capture_frames=capture_embedded_video_frames,
                        )
                    switched_tab, active_text_tab = ensure_referenced_text_tab(
                        page, state, frame_map, kinematics, active_text_tab
                    )
                    if switched_tab:
                        cached_images = []
                        page, state, frame_map = observe_browser(context, memory, active_theme, session_completed)

                    need_capture = (
                        not cached_images
                        and (vision_enabled or state.get("left_has_media") or not state.get("left_passage_pane"))
                    )
                    if need_capture:
                        wait_for_passage_ready(page)
                        page, state, frame_map = observe_browser(context, memory, active_theme, session_completed)
                        print("Capturing passage screenshots...")
                        cached_images = capture_passage_with_natural_scroll(page, kinematics)
                        print(f"Captured {len(cached_images)} passage screenshot(s).")
                        if not simulated_reading_done:
                            simulate_reading_delay(
                                state["left_passage_pane"],
                                len(cached_images),
                                int(profile.get("reading_wpm_mean", 300)),
                                pacing_style,
                                stop_event,
                            )
                            simulated_reading_done = True
                elif not in_exercise and not modal_open:
                    cached_images = []
                    cached_yt_id = ""
                    cached_yt_transcript = ""
                    active_text_tab = ""
                    active_lesson_id = ""
                    media_tracker.reset()

                cur_step_raw = prog["current_step"]
                is_student_voice = "student voice" in cur_step_raw.lower()
                in_gradable_q = (
                    in_exercise
                    and not modal_open
                    and not is_student_voice
                    and not is_writing_task
                )
                intentional_miss = False
                if in_gradable_q:
                    q_step_id = (
                        cur_step_raw
                        if cur_step_raw.lower() != "unknown"
                        else (state.get("right_question_pane") or "")[:90]
                    )
                    q_key = f"{active_lesson_id}::{q_step_id}"
                    if q_key not in question_miss_decisions:
                        err_rate = _current_err_rate()
                        roll = random.random() * 100.0
                        should_miss = (err_rate > 0) and (roll < err_rate)
                        question_miss_decisions[q_key] = should_miss
                        if should_miss:
                            print(
                                f"[Humanize] Intentional error triggered on {cur_step_raw} "
                                f"(rate={err_rate}%, roll={roll:.1f}) -> selecting plausible distractor"
                            )
                    intentional_miss = question_miss_decisions[q_key]

                prog_str = f" | {cur_step_raw}/{total_q} Qs" if total_q else ""
                miss_tag = " [INTENTIONAL MISS]" if intentional_miss else (" [WRITING 100%]" if is_writing_task and in_exercise else "")
                print(f"\n--- Step {step}{prog_str}{miss_tag} | {len(state['elements'])} elements ---")

                if in_exercise and not modal_open and not state.get("right_question_pane", "").strip():
                    # No question was extracted. Do not let the LLM invent navigation
                    # targets or revisit previously completed numbered tabs.
                    print("[Navigation Guard] Blank exercise pane: refusing AI question-tab navigation.")
                    create_diagnostic_bundle("Blank question pane, no safe navigation", state, TELEMETRY.last_decision, page=page)
                    stop_event.set()
                    break

                decision = process_decision(
                    model, state, history, memory, cached_images, cached_yt_transcript,
                    intentional_miss, is_writing_task, confirmed_used_words, reusable_wrong_words,
                    vram_profile, thinking_mode,
                )

                if decision.get("status") == "lesson_finished":
                    lessons_completed_this_run += 1
                    elapsed_lesson = time.time() - lesson_started_at if lesson_started_at else 0.0
                    full_tag = " :: ".join(x for x in (active_theme, active_module, active_skill) if x)
                    print(
                        f"\n=== Lesson #{lessons_completed_this_run} Complete ({elapsed_lesson:.0f}s)! "
                        f"Clicking 'X' to return to submenus... ==="
                    )
                    record_completed(
                        memory,
                        [full_tag or active_skill],
                        lesson_name=full_tag or active_lesson_id,
                        duration_sec=elapsed_lesson,
                        session_completed=session_completed,
                    )
                    on_lesson_count_changed(count_lessons_today(memory))
                    if active_skill_category:
                        session_verified_skills.add(f"{active_theme}::{active_module}::{active_skill_category}")
                    close_overlay_and_exit(page, state, frame_map, kinematics)
                    cleanup_dom_markers(page)
                    media_tracker.reset()
                    active_lesson_id = ""
                    cached_images = []
                    cached_yt_transcript = ""
                    history.clear()
                    if SIMULATE_HUMAN_TIMING:
                        interruptible_sleep(random.uniform(2.0, 4.5), stop_event)
                    continue

                actions = decision.get("actions", [])
                if not actions:
                    print("No actions returned; stopping.")
                    break

                if is_writing_task and _one_use_word_bank(state):
                    proposed = _selected_word_bank_values(actions)
                    locked = reserved_used_words | {_idiom_key(w) for w in confirmed_used_words}
                    duplicate = _invalid_idiom_values(state, proposed)
                    if len({_idiom_key(w) for w in proposed}) != len(proposed):
                        duplicate.extend(proposed)
                    if duplicate:
                        print(f"[Writing Word-Bank Guard] Refusing repeated idiom(s): {duplicate}; requesting a different answer.")
                        history.append(f"WORD-BANK CONSTRAINT: {duplicate} already used. Each idiom can be used only once. Choose another listed idiom; do not submit the same answer.")
                        continue

                executed, submitted_now, step_sub_vals = execute_actions(
                    page, actions, state, frame_map, kinematics, media_tracker, pacing_style, stop_event,
                    intentional_miss=intentional_miss,
                )
                cleanup_dom_markers(page)

                if submitted_now:
                    # The action executor can submit directly. Arm the same post-submit
                    # navigation guard used by submit_chosen_answer, before the next
                    # observation can mistake the just-reserved answer for a new reuse.
                    if is_writing_task and _one_use_word_bank(state):
                        reserved_used_words.update(_idiom_key(w) for w in step_sub_vals if w)
                        print(f"[Writing Word-Bank Guard] Reserved submitted choices: {step_sub_vals}")
                    submitted_in_lesson += 1
                    last_submitted_words = step_sub_vals
                    last_submitted_step = cur_step_raw
                if SIMULATE_HUMAN_TIMING:
                    interruptible_sleep(random.uniform(0.45, 0.90), stop_event)

                _, after_state, _ = observe_browser(context, memory, active_theme, session_completed)
                if submitted_now:
                    _record_grading_outcome(
                        after_state, last_submitted_words, last_submitted_step, is_writing_task,
                        was_intentional_miss=intentional_miss,
                    )
                diff_summary = summarize_diff(state, after_state)
                pressed_desc = ", ".join(f"'{e.get('text', '')[:35]}'" for e in executed)
                history.append(f"Step {step}: Pressed [{pressed_desc}] -> {diff_summary}")
                print(f"Verified Result: {diff_summary}")
                cleanup_dom_markers(page)


# Phase 2 compatibility: preserve original callable names and dynamic runtime globals.
find_chrome_executable = bind_function(_phase2_browser.find_chrome_executable, globals())
ensure_foreground_focus = bind_function(_phase2_browser.ensure_foreground_focus, globals())
select_relevant_images = bind_function(_phase2_screenshots.select_relevant_images, globals())
clamp_clip = bind_function(_phase2_screenshots.clamp_clip, globals())
get_left_pane_clip = bind_function(_phase2_screenshots.get_left_pane_clip, globals())
find_left_scroll_target = bind_function(_phase2_screenshots.find_left_scroll_target, globals())
_safe_passage_screenshot = bind_function(_phase2_screenshots._safe_passage_screenshot, globals())

# Phase 2 runtime adapters: keep the existing live globals and call contracts.
import page_observer as _phase2_observer
import browser_interactions as _phase2_interactions
ensure_isolated_chrome = bind_function(_phase2_browser.ensure_isolated_chrome, globals())
capture_passage_with_natural_scroll = bind_function(_phase2_screenshots.capture_passage_with_natural_scroll, globals())
scan_once = bind_function(_phase2_observer.scan_once, globals())
observe_browser = bind_function(_phase2_observer.observe_browser, globals())
HumanKinematics = _phase2_interactions.HumanKinematics
for _method_name, _descriptor in vars(HumanKinematics).copy().items():
    if isinstance(_descriptor, staticmethod):
        setattr(HumanKinematics, _method_name, staticmethod(bind_function(_descriptor.__func__, globals())))
    elif isinstance(_descriptor, classmethod):
        setattr(HumanKinematics, _method_name, classmethod(bind_function(_descriptor.__func__, globals())))
    elif callable(_descriptor) and hasattr(_descriptor, '__code__'):
        setattr(HumanKinematics, _method_name, bind_function(_descriptor, globals()))

