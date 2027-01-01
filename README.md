# Wiseman AI Launcher, Tauri 2 edition

This package replaces the CustomTkinter window with a LeviLauncher-inspired Tauri 2 interface while preserving the original automation engine through a headless Python bridge.

## Implemented
- Tauri 2 frameless Windows shell, native taskbar/app icon and custom title controls
- LeviLauncher-style white launcher layout, compact left rail, rounded cards, large launch hero, soft shadows and optional dark theme
- Original browser automation, Ollama model calls, vision capture, human-paced input, completion memory, lock calendar, diagnostics, hardware detection, adaptive context, thinking mode, intentional miss controls and shutdown cleanup
- Rust commands for status, memory, hardware, runtime setup, model pull, VRAM release, diagnostics, start/stop and data-folder access
- Live log streaming from the Python engine to the Tauri Activity and Console pages
- NSIS custom installer icon, header and sidebar images

## Build
Double-click `build.bat`. It checks Node.js, npm, Rust/Cargo and Python, installs dependencies, installs the Patchright/Playwright Chromium runtime, then creates the NSIS installer.

Output: `src-tauri\target\release\bundle\nsis\`

## Runtime requirements
The generated application currently expects Python 3.11+ on PATH because the complete existing automation engine remains a Python sidecar. This avoids an unsafe partial rewrite of the browser and AI logic. Ollama can remain system-installed or be installed by the original runtime setup path.

## 4.0.0 launch-command correction
The Tauri `start_engine` payload uses JavaScript camelCase keys (`vramProfile`, `thinkingMode`, and `incorrectRate`). Rust now deserializes `StartOptions` with `#[serde(rename_all = "camelCase")]`, preventing the previous `missing field vram_profile` launch error.

## First-install setup behavior
Version 4.0.0 now records an installation fingerprint based on the installed executable path, size, and modification time. Reinstalling or replacing the executable invalidates the previous completion marker and shows setup again, while ordinary launches of the same installed build skip setup. Existing DPAPI-protected Wiseman credentials remain in app data and can be replaced during the new setup.

## Overwrite-install first-run behavior
The NSIS post-install hook writes `wiseman-first-run.flag` beside the installed executable on every installer run, including overwrite installs. The first-start setup remains mandatory while that marker exists. `Save and continue` removes it only after credentials and setup state save successfully. This does not depend on old AppData, executable timestamps, or whether the binary changed.

## New-PC and overwrite-install setup marker
The installer now writes `%APPDATA%\hk.edu.keilong.wiseman-ai-launcher\setup-required.flag` during both NSIS pre-install and post-install. The application checks that exact Tauri AppData path before startup. This ensures first-run setup appears on a new PC and after every overwrite installation. The marker is removed only after Save and continue succeeds.
