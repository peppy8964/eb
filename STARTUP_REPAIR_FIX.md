# Startup repair completion fix

Confirmed cause: Rust install_python_runtime() emitted a Python progress event at 95% from ensure_video_dependencies(), then returned successfully without a final 100% event. Frontend boot() required the Python progress event to reach 100% even after run_setup() succeeded and Ollama/models verified, triggering a misleading failure.

Changes:
- Rust: emit Python stage 100% after successful Python package and Chromium installation.
- JS: after run_setup resolves, treat its successful completion as proof that Python/browser checks succeeded, while independently rechecking Ollama and both models through system_status.
- JS: report the actual final Ollama/model status if verification fails.

Scope: Phase 1 modularization source; no Phase 2 changes included.
Tests: node --check, Python compilation and 25 helper parity cases. Windows Tauri runtime not tested here.
