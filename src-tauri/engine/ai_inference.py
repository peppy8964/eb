from __future__ import annotations
DEFAULT_VRAM_PROFILE = "Balanced · recommended"
def is_vision_model(model: str) -> bool:
    if model in _VISION_CACHE:
        return _VISION_CACHE[model]

    detected = False
    try:
        req = urllib.request.Request(
            f"{OLLAMA_URL}/api/show",
            data=json.dumps({"name": model}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            info = json.loads(resp.read())
        caps = [str(c).lower() for c in info.get("capabilities", [])]
        if "vision" in caps:
            detected = True
        elif any(k in json.dumps(info.get("model_info", {})).lower() for k in ("vision", "mmproj", "siglip", "clip")):
            detected = True
    except Exception:
        pass

    if not detected:
        m = model.lower()
        detected = any(
            k in m
            for k in ("gemma4", "gemma3", "vl", "vision", "llava", "minicpm-v", "pixtral", "mistral-small3")
        )

    _VISION_CACHE[model] = detected
    return detected


def verify_openrouter_vision_model(model: str) -> None:
    """Fail before browser automation when a remote model cannot read images."""
    try:
        req=urllib.request.Request("https://openrouter.ai/api/v1/models",headers={"Accept":"application/json"})
        with urllib.request.urlopen(req,timeout=25) as response:
            catalog=json.loads(response.read()).get("data",[])
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        print(f"[OpenRouter Preflight] Catalog unavailable ({type(exc).__name__}); live API request will determine availability.")
        return
    entry=next((m for m in catalog if m.get("id")==model),None)
    if not entry:
        raise RuntimeError(f"OpenRouter model ID {model!r} is not in the current model catalog. Select an available model in Model environment.")
    modalities=(entry.get("architecture") or {}).get("input_modalities") or []
    if "image" not in modalities:
        raise RuntimeError(f"OpenRouter model {model!r} is TEXT-ONLY and cannot read Wiseman Reading screenshots. Select a vision-capable model.")
    print(f"[OpenRouter Preflight] Vision model verified: {model}")


def call_openrouter(prompt: str, model: str, images_b64: list[str] | None = None) -> dict:
    """OpenRouter chat completions with JSON decisions and optional image evidence."""
    memory = load_memory()
    key = _unprotect_secret(memory.get("openrouter_api_key_dpapi", ""))
    if not key:
        raise RuntimeError("OpenRouter API key is missing. Enter it in setup.")
    content = [{"type": "text", "text": prompt}]
    for image in images_b64 or []:
        url = image if image.startswith("data:image/") else "data:image/jpeg;base64," + image
        content.append({"type": "image_url", "image_url": {"url": url}})
    body = json.dumps({"model": model, "messages": [{"role": "user", "content": content}],
                       "response_format": {"type": "json_object"}, "temperature": 0.1}).encode("utf-8")
    request = urllib.request.Request("https://openrouter.ai/api/v1/chat/completions", data=body,
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json",
                 "HTTP-Referer": "https://portal.wiseman.com.hk/", "X-Title": "Wiseman AI"})
    # A 429 can come from the free-model quota or from its upstream host.
    # Retry only short transient throttles; never loop through an exhausted quota.
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=300) as response:
                data = json.loads(response.read())
            break
        except urllib.error.HTTPError as exc:
            error_body = exc.read().decode('utf-8', 'replace')
            try:
                error = json.loads(error_body).get('error', {})
                metadata = error.get('metadata') or {}
                provider = metadata.get('provider_name') or 'upstream provider'
                message = error.get('message') or ''
            except (ValueError, AttributeError, TypeError):
                provider, message = 'upstream provider', ''
            if exc.code == 429:
                # Only allowlisted diagnostics. Never print the API key, raw
                # provider body, request prompt, screenshots, or account IDs.
                safe_headers = {}
                for name, value in exc.headers.items():
                    lower = name.lower()
                    if lower == 'retry-after' or lower.startswith(('x-ratelimit-', 'x-rate-limit-')):
                        safe_headers[lower] = str(value)[:160]
                error_code = error.get('code') if isinstance(error, dict) else None
                safe_metadata = {}
                if isinstance(metadata, dict):
                    for name in ('limit_type', 'limit_source', 'rate_limit_type', 'retry_after', 'status'):
                        value = metadata.get(name)
                        if isinstance(value, (int, float, bool)) or (isinstance(value, str) and len(value) <= 100):
                            safe_metadata[name] = value
                print('[OpenRouter Diagnostics] ' + json.dumps({
                    'status': 429, 'model': model, 'provider': provider,
                    'error_code': error_code if isinstance(error_code, int) else None,
                    'rate_headers': safe_headers, 'rate_metadata': safe_metadata,
                }, ensure_ascii=False), flush=True)
                from email.utils import parsedate_to_datetime
                retry_header = exc.headers.get('Retry-After', '')
                delay = None
                if retry_header:
                    try:
                        delay = max(0, float(retry_header))
                    except ValueError:
                        try:
                            delay = max(0, (parsedate_to_datetime(retry_header) - datetime.datetime.now(datetime.timezone.utc)).total_seconds())
                        except (ValueError, TypeError, OverflowError):
                            pass
                # Unknown rate-limit source: conservative short backoff, maximum two retries.
                if attempt < 2 and (delay is None or delay <= 30):
                    wait = delay if delay is not None else (3 * (2 ** attempt))
                    print(f'[OpenRouter] HTTP 429 from {provider}; retry {attempt + 1}/2 after {wait:.0f}s.', flush=True)
                    time.sleep(wait)
                    continue
                reason = 'Retry-After exceeds 30 seconds' if delay is not None and delay > 30 else 'rate limit or provider capacity'
                raise RuntimeError(
                    f'OpenRouter HTTP 429 ({reason}) for {model!r}, provider: {provider}. '
                    'Free-model quotas or upstream capacity may be exhausted. '
                    'Wait for the limit to reset or select another vision-capable model. '
                    'No automatic paid-model fallback was used.'
                ) from exc
            if exc.code == 404 and 'Provider returned error' in message:
                raise RuntimeError(f"OpenRouter model {model!r} was routed to {provider}, but that provider returned HTTP 404. The model ID may be valid; its upstream endpoint is unavailable. Choose a different available vision model.") from exc
            raise RuntimeError(f"OpenRouter HTTP {exc.code}: {message or error_body[:300]}") from exc
    answer = data["choices"][0]["message"]["content"]
    if isinstance(answer, list):
        answer = "".join(part.get("text", "") for part in answer if isinstance(part, dict))
    answer = str(answer).strip()
    if answer.startswith("```"):
        answer = re.sub(r"^```(?:json)?\s*|\s*```$", "", answer).strip()
    return json.loads(answer)


def call_orcarouter(prompt: str, model: str, images_b64: list[str] | None = None) -> dict:
    """OrcaRouter is a separate OpenAI-compatible provider with its own key."""
    memory = load_memory()
    key = _unprotect_secret(memory.get("orcarouter_api_key_dpapi", ""))
    if not key:
        raise RuntimeError("OrcaRouter API key missing. Configure it in Model environment.")
    content = [{"type": "text", "text": prompt}]
    for image in images_b64 or []:
        uri = image if image.startswith("data:image/") else "data:image/jpeg;base64," + image
        content.append({"type": "image_url", "image_url": {"url": uri}})
    payload = json.dumps({"model": model, "messages": [{"role": "user", "content": content}],
                          "response_format": {"type": "json_object"}}).encode("utf-8")
    req = urllib.request.Request("https://api.orcarouter.ai/v1/chat/completions", data=payload,
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=300) as resp:
            data = json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        try:
            msg = json.loads(raw).get("error", {}).get("message", "")
        except (ValueError, AttributeError, TypeError):
            msg = ""
        # Avoid exposing provider raw payloads, keys, or account identifiers.
        raise RuntimeError(f"OrcaRouter HTTP {exc.code}: {str(msg)[:180] if msg else 'Provider request failed'}") from exc
    if data.get("error"):
        raise RuntimeError("OrcaRouter returned an inference error")
    answer = data["choices"][0]["message"]["content"]
    if isinstance(answer, list):
        answer = "".join(part.get("text", "") for part in answer if isinstance(part, dict))
    answer = str(answer).strip()
    if answer.startswith("```"):
        answer = re.sub(r"^```(?:json)?\s*|\s*```$", "", answer).strip()
    return json.loads(answer)


def call_ollama(prompt: str, model: str, images_b64: list[str] | None = None, vram_profile: str = DEFAULT_VRAM_PROFILE, thinking_mode: bool = False) -> dict:
    """Call the configured local or remote inference provider."""
    if model.startswith("openrouter/"):
        return call_openrouter(prompt, model[len("openrouter/"):], images_b64)
    if model.startswith("orcarouter/"):
        return call_orcarouter(prompt, model[len("orcarouter/"):], images_b64)
    selected = int(os.environ.get('WISEMAN_CONTEXT_TOKENS', '0') or 0)
    adaptive_enabled = os.environ.get('WISEMAN_ADAPTIVE_CONTEXT', '1') != '0'
    cfg = VRAM_PROFILES.get(vram_profile, VRAM_PROFILES[DEFAULT_VRAM_PROFILE])
    cfg = dict(cfg)
    if selected in (4096,8192,16384,32768,65536):
        cfg['num_ctx'] = selected
    print(f"[Context] Selected={cfg['num_ctx']} tokens; adaptive={'on' if adaptive_enabled else 'off'}; profile={vram_profile}")
    max_images = int(cfg.get("max_images", 24))
    selected_images = select_relevant_images(images_b64 or [], prompt[-6000:], max_images)
    prepared_images = [_shrink_data_url_image(x) for x in selected_images]
    requested_ctx = int(cfg["num_ctx"])
    adaptive_ctx = choose_adaptive_context(prompt, prepared_images, requested_ctx) if adaptive_enabled else requested_ctx
    TELEMETRY.images_sent += len(prepared_images)
    TELEMETRY.last_context = adaptive_ctx
    print(f"[Context] Effective initial request={adaptive_ctx} tokens; prompt chars={len(prompt)}; images={len(prepared_images)}")
    attempts = [
        (adaptive_ctx, prepared_images, prompt),
        (min(int(cfg["num_ctx"]), 8192), prepared_images[:2], prompt[-45_000:]),
        (4096, prepared_images[:1], prompt[-24_000:]),
        (4096, [], prompt[-16_000:]),
    ]
    last_error = None
    native_thinking = bool(thinking_mode)
    if native_thinking:
        print("[AI Thinking] Native Ollama thinking enabled for deeper inference reasoning.")
    for attempt_no, (ctx, imgs, attempt_prompt) in enumerate(attempts, 1):
        started = time.time()
        if attempt_no > 1: TELEMETRY.ai_retries += 1
        msg: dict = {"role": "user", "content": attempt_prompt}
        if imgs:
            msg["images"] = imgs
        payload = json.dumps({
            "model": model,
            "messages": [msg],
            "format": "json",
            "think": native_thinking,
            "stream": False,
            "keep_alive": cfg["keep_alive"],
            "options": {
                "num_ctx": ctx,
                "temperature": 0.1,
                "num_batch": int(cfg.get("num_batch", 128)),
            },
        }).encode("utf-8")
        req = urllib.request.Request(f"{OLLAMA_URL}/api/chat", data=payload, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=300) as resp:
                data = json.loads(resp.read())
            message = data.get("message", {})
            content = message.get("content", "")
            if native_thinking and message.get("thinking"):
                reasoning_size = len(str(message.get("thinking", "")))
                print(f"[AI Thinking] Reasoning completed ({reasoning_size} internal characters); only the final structured decision is retained.")
            if not content:
                raise RuntimeError("Ollama returned an empty message.")
            TELEMETRY.ai_latencies.append(time.time()-started)
            return json.loads(content)
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")[:1200]
            last_error = RuntimeError(f"Ollama HTTP {exc.code}: {body}")
            if exc.code not in (400, 413, 500, 503):
                raise last_error
            if native_thinking and exc.code == 400 and "think" in body.lower():
                native_thinking = False
                print("[AI Thinking] Selected model does not support native thinking; retrying safely in standard mode.")
            else:
                print(f"[AI Recovery] Attempt {attempt_no} rejected ({exc.code}); reducing context/images and retrying.")
        except urllib.error.URLError as exc:
            last_error = exc
            print(f"[AI Recovery] Ollama connection failed on attempt {attempt_no} ({exc}); restarting if needed and reducing the request.")
            try:
                ensure_ollama_server()
            except Exception:
                pass
        except (json.JSONDecodeError, TimeoutError) as exc:
            last_error = exc
            print(f"[AI Recovery] Attempt {attempt_no} failed ({exc}); retrying with a smaller payload.")
    raise RuntimeError(f"AI request failed after adaptive retries: {last_error}")


def _shrink_data_url_image(image_b64: str, max_bytes: int = 900_000) -> str:
    """Downscale large screenshots before sending them to a vision model."""
    try:
        raw = base64.b64decode(image_b64)
        if len(raw) <= max_bytes:
            return image_b64
        from PIL import Image
        from io import BytesIO
        img = Image.open(BytesIO(raw)).convert("RGB")
        img.thumbnail((1280, 1280))
        out = BytesIO()
        img.save(out, format="JPEG", quality=68, optimize=True)
        return base64.b64encode(out.getvalue()).decode("ascii")
    except Exception:
        return image_b64

