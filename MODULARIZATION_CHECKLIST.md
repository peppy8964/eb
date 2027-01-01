Phase 1: Independent subsystems
These should be modularized first.
1. Video extraction
Target: video_extraction.py
Risk: 🟡 Medium
- [/] YouTube URL identification
- [/] YouTube audio downloading
- [/] Whisper transcription
- [/] YouTube transcript retrieval
- [/] Video duration detection
- [/] YouTube frame extraction
- [/] Embedded HTML5 video detection
- [/] Embedded video-frame capture
- [/] Built-in LMS transcript extraction
- [/] Unified video fallback handling
Existing functions to migrate:
- fetch_youtube_transcript_with_duration()
- capture_youtube_video_frames()
- capture_embedded_video_frames()
- has_embedded_html5_video()
- try_open_builtin_transcript()
Recommendation: Finish this module next.
2. AI inference
Target: ai_inference.py
Risk: 🟢 Low
- [/] OpenRouter API handling
- [/] OrcaRouter API handling
- [/] Ollama API handling
- [/] Request construction
- [/] Response parsing
- [/] Image attachment handling
- [/] Context configuration
- [/] AI thinking-mode configuration
- [/] API error handling
- [/] Provider-specific validation
Existing functions:
- call_openrouter()
- call_orcarouter()
- call_ollama()
- verify_openrouter_vision_model()
- is_vision_model()
This is an excellent extraction candidate because the providers already have identifiable entry points.
3. Memory management
Target: memory_manager.py
Risk: 🟡 Medium
- [/] Memory loading
- [/] Atomic memory saving
- [/] Completion records
- [/] Progress registry synchronization
- [/] Legacy memory migration
- [/] Theme completion verification
- [/] Lesson history
- [/] Temporary skips
- [/] Locked lessons
- [/] Learned answer corrections
Existing functions:
- load_memory()
- save_memory()
- record_completed()
- sync_progress_registry()
- migrate_legacy_completion_memory()
- record_verified_theme()
- quarantine_learning_item()
Important: Preserve the existing ui_memory.json schema. Otherwise, previously completed lessons could disappear from the UI again.
4. Hardware detection
Target: hardware.py
Risk: 🟢 Low
- [/] GPU identification
- [/] VRAM detection
- [/] Windows registry queries
- [/] DirectX fallback
- [/] Hardware capability reporting
- [/] Adaptive context calculation
Existing functions:
- detect_hardware_capabilities()
- _detect_registry_vram()
- _detect_dxdiag_vram()
- choose_adaptive_context()
5. Diagnostics and logging
Target: diagnostics.py
Risk: 🟢 Low
- [/] Runtime telemetry
- [/] Console logging
- [/] Diagnostic bundle generation
- [/] Screenshot diagnostics
- [/] Network auditing
- [/] Error reporting
- [/] Session trace collection
Existing components:
- RuntimeTelemetry
- LogRouter
- create_diagnostic_bundle()
- install_network_audit()
Phase 2: Browser infrastructure
These systems interact with the LMS but are less complicated than lesson navigation.
6. Browser management
Target: browser_manager.py
Risk: 🟡 Medium
- [/] Chrome executable discovery
- [/] Isolated browser startup
- [/] Patchright connections
- [/] Browser context management
- [/] Page and frame management
- [/] Browser cleanup
- [/] Foreground focus handling
Existing functions:
- find_chrome_executable()
- ensure_isolated_chrome()
- ensure_foreground_focus()
7. Screenshot capture
Target: screenshot_manager.py
Risk: 🟡 Medium
- [/] Screenshot capture
- [/] Image resizing
- [/] Screenshot compression
- [/] Passage scrolling
- [/] Scroll position tracking
- [/] Screenshot clipping
- [/] Relevant image selection
Existing functions:
- capture_passage_with_natural_scroll()
- _safe_passage_screenshot()
- get_left_pane_clip()
- find_left_scroll_target()
- select_relevant_images()
This module deserves particular attention because we've previously encountered issues with incomplete passage captures.
8. Human interaction engine
Target: browser_interactions.py
Risk: 🟡 Medium
- [/] Mouse movement
- [/] Clicking
- [/] Typing
- [/] Scrolling
- [/] Interaction timing
- [/] Focus management
- [/] Action retry handling
Existing component:
- HumanKinematics
The main concern is preserving the timing and interaction behavior that the existing automation expects.
9. Browser observation
Target: page_observer.py
Risk: 🔴 High
- [/] DOM extraction
- [/] Element identification
- [/] Page state construction
- [/] Frame scanning
- [/] Page-type detection
- [/] State comparison
- [/] Question identification
Existing functions:
- scan_once()
- observe_browser()
- summarize_diff()
- _detect_page_type()
This is a sensitive subsystem because the AI depends on its observations to understand the LMS.
Phase 3: AI decision and action systems
10. AI decision engine
Target: decision_engine.py
Risk: 🔴 High
- [/] Prompt construction
- [/] AI decision generation
- [/] Decision validation
- [/] Action planning
- [/] Question-context management
- [/] AI response interpretation
- [/] Decision history
Existing function:
- decide_next_actions()
This is one of Wiseman's most important functions.
11. Action execution
Target: action_executor.py
Risk: 🔴 High
- [/] Execute AI-selected actions
- [/] Locate target elements
- [/] Validate actions
- [/] Handle text inputs
- [/] Submit answers
- [/] Recover from failed interactions
- [/] Prevent repeated actions
Existing functions:
- execute_actions()
- validate_pre_submit()
- submit_chosen_answer()
- advance_completed_question()
- _expand_multiword_blank_actions()
I would extract this only after the observation and decision interfaces are stable.
Phase 4: LMS-specific systems
These carry the highest regression risk.
12. Lesson navigation
Target: lesson_navigation.py
Risk: 🔴 High
- [ ] Theme navigation
- [ ] Module navigation
- [ ] Skill selection
- [ ] Difficulty selection
- [ ] Lesson opening
- [ ] Back navigation
- [ ] Overlay handling
Existing functions:
- manage_submenu_navigation()
- manage_module_skills()
- handle_difficulty_modal()
- close_overlay_and_exit()
This should remain untouched until the simpler modules are stable.
13. Lesson completion detection
Target: lesson_completion.py
Risk: 🔴 High
- [ ] Detect completed questions
- [ ] Detect score screens
- [ ] Identify completed lessons
- [ ] Verify completion evidence
- [ ] Handle already-completed tasks
- [ ] Update completion records
- [ ] Prevent duplicate completions
Existing functions:
- is_score_screen()
- is_question_already_complete()
- is_lesson_already_finished()
- is_answer_already_chosen()
This system should be separated from memory storage while retaining a clear interface to it.
14. LMS authentication
Target: lms_auth.py
Risk: 🟡 Medium
- [ ] Login screen detection
- [/] Saved credential handling
- [/] Credential encryption/decryption
- [/] Automatic login
- [/] Login failure handling
Existing functions:
- try_login_with_saved_credentials()
- _protect_secret()
- _unprotect_secret()
- is_login_screen()
Credential handling should remain compatible with the existing Windows DPAPI implementation.
Phase 5: Main orchestration
15. Session controller
Target: session_controller.py
Risk: 🔴 High
- [ ] Session initialization
- [ ] Main automation loop
- [ ] Session state management
- [ ] Stop requests
- [ ] Error recovery
- [ ] Resource cleanup
- [ ] Coordination between modules
Existing function:
- run_agent_session()
This should be the last major extraction.
Its purpose would be to coordinate the modules rather than implement their internal behavior.

update this check list, and then also continue to phase 2

Phase 1 implementation update (2026-12-29)
[/] indicates that the corresponding implementation was extracted into the listed module.
Video fallback selection is now implemented in video_extraction.py using explicit browser callbacks; the session controller still coordinates when it runs.
The extracted functions use phase1_compat.bind_function() to preserve mutable engine globals and legacy function entrypoints; this is transitional coupling, not fully independent dependency injection.
RuntimeTelemetry and LogRouter classes now reside in diagnostics.py. Existing ui_memory.json schema and credential handling are unchanged.
All new sibling modules are listed in Tauri bundle.resources. Phase 2 is not modified.

Phase 1 finalization (2026-12-29)
YouTube and embedded-video fallback handling moved into video_extraction.py. The orchestrator now passes explicit callbacks and receives updated state. All Phase 1 checklist items have extracted implementations; legacy engine-global bindings remain a compatibility bridge until Phase 5 session-controller refactoring.

Phase 2 incremental extraction note: Browser executable discovery and foreground focus, screenshot clipping/scroll-target discovery and image selection moved with unchanged function bytecode and legacy-global bindings. Browser lifecycle, full passage capture, HumanKinematics and observation are deliberately deferred pending Windows/LMS regression tests.

Phase 4 incremental start (2027-01-01)
- [/] is_lesson_already_finished() extracted into lesson_completion.py with the legacy runtime binding preserved.
- Remaining lesson completion, navigation, and authentication work is not marked complete.
- Submit/Next Question and answer typing paths were not modified. Windows/LMS regression test pending.


where is phase 3 notes?
Phase 4 continued (2027-01-01)
- [/] is_answer_already_chosen() extracted into lesson_completion.py using the existing runtime-global binding.
- No Submit/Next Question action code or answer-typing behavior changed.
- Phase 3 notes: decision_engine.py and action_executor.py contain extracted decision/action paths; detailed historical completion claims are not reconstructed here.
- Remaining Phase 4 navigation and completion work stays pending Windows/LMS regression testing.

Phase 4 navigation extraction (2027-01-01)
- [/] Nine LMS navigation/overlay helper functions moved unchanged into lesson_navigation.py with live runtime compatibility bindings.
- [ ] Phase 4 is not fully complete: score/question completion and authentication paths, plus end-to-end LMS regression verification, remain outstanding.
- [ ] Windows/LMS integration validation is required before marking navigation complete.

YouTube caption access: browser-session fallback added to video_extraction.py; LMS navigation and answer flow unchanged. Live YouTube verification pending.

YouTube browser caption repair: scoped description expansion, transcript control retries, explicit failure-stage diagnostics; no LMS answer/navigation edits. Live verification pending.
