# Optimization pass

Base: live-Windows-tested Student Voice navigation ZIP.

## Changes
- Python agent: shorten repeated action history in Ollama prompts from 10 to 5 entries; retain lesson evidence, transcript and image coverage.
- Python passage capture: measure elapsed capture time for performance diagnosis, without changing scrolling, overlap, screenshots or human pacing.
- Frontend: coalesce overlapping runtime-status requests; append live log lines incrementally and periodically trim to the last 1,000.
- Rust network audit: stream JSONL and retain only the last 300 parsed records in memory rather than loading the whole file.
- Rust runtime status: reuse a single Ollama-online result in one status response.

## Preserved
- HumanKinematics, simulated reading/typing/mouse movement, foreground focus, existing CDP configuration, screenshot coverage, Student Voice handling, completion guards, diagnostics and export commands.

## Validation limits
- Python compilation, JS syntax, deterministic Student Voice tests and ZIP integrity are checked.
- Cargo/Rust toolchain and Windows/Tauri runtime are unavailable here, so full installer and live LMS regression cannot be certified.
