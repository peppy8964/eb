# OpenRouter integration

Setup offers **Local AI (Ollama)** or **OpenRouter API**. OpenRouter setup accepts a key and model ID, stores the key using the existing Windows DPAPI helper, and selects the remote inference path using `openrouter/<provider/model>`.

OpenRouter requests use `/api/v1/chat/completions`, with JSON answer output and image screenshots supplied as image URLs. Local Ollama remains the default and its code path is retained.

**Limitations:** This source update passed Python compilation and JavaScript syntax checks, but a full Windows/Tauri build and a live OpenRouter API call were not possible here. This archive includes source changes, not a rebuilt installer. Rebuild the frontend using `npm ci && npm run build` before packaging. OpenRouter model IDs must be valid, support the necessary image input and JSON output, and have account credit. API use sends exercise text and screenshots to the provider.
