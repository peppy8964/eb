from __future__ import annotations
"""YouTube URL normalization and optional local audio transcription.
No AI provider receives downloaded audio. Temporary files are removed after use.
"""
import html
import re
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import unquote, urlsplit, parse_qs

YT_RAW_ID_RE = re.compile(r'["\'](?:video_id|videoId)["\']\s*:\s*["\']([A-Za-z0-9_-]{11})["\']')

def extract_youtube_id(text: str) -> str | None:
    """Handle broken HTML, wrapped links, query suffixes, and YouTube embed URLs."""
    if not text:
        return None
    raw = html.unescape(str(text)).replace('\u200b', '').replace('\u00ad', '')
    raw = re.sub(r'(?<=\w)\s*\n\s*(?=\w)', '', raw)
    raw = unquote(raw.replace('\\/', '/'))
    # A page may concatenate the URL with other prose; accept only exact 11-char IDs.
    for match in re.finditer(r'(?:youtube(?:-nocookie)?\.com|youtu\.be)[^\s<>"\']{0,400}', raw, re.I):
        candidate = match.group(0).rstrip('.,);')
        if candidate.lower().startswith('youtu.be/'):
            ident = candidate.split('/', 1)[1].split('?', 1)[0].split('&', 1)[0]
        else:
            url = candidate if '://' in candidate else 'https://' + candidate
            parsed = urlsplit(url)
            ident = (parse_qs(parsed.query).get('v') or [''])[0]
            if not ident:
                m = re.search(r'/(?:embed|shorts|live|v)/([A-Za-z0-9_-]{11})(?![A-Za-z0-9_-])', parsed.path)
                ident = m.group(1) if m else ''
        m = re.match(r'^([A-Za-z0-9_-]{11})(?![A-Za-z0-9_-])', ident)
        if m:
            return m.group(1)
    raw_match = YT_RAW_ID_RE.search(raw)
    return raw_match.group(1) if raw_match else None


def transcribe_youtube_audio(video_id: str, stop_event=None) -> str:
    """Fallback when the YouTube captions endpoint returns no transcript.

    Requires yt-dlp, imageio-ffmpeg and faster-whisper. Fail closed rather than
    silently presenting general knowledge as a video transcript.
    """
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id or ""):
        return ""
    if stop_event is not None and stop_event.is_set():
        return ""
    try:
        import yt_dlp
        import imageio_ffmpeg
        from faster_whisper import WhisperModel
    except ImportError as exc:
        print(f"[Video Audio] Local transcription dependencies unavailable: {exc.name}")
        return ""
    try:
        with tempfile.TemporaryDirectory(prefix="wiseman-yt-") as temp:
            folder = Path(temp)
            options = {
                "format": "bestaudio[ext=m4a]/bestaudio[ext=webm]/bestaudio",
                "outtmpl": str(folder / "source.%(ext)s"),
                "quiet": True, "no_warnings": True, "noplaylist": True,
                "max_filesize": 80 * 1024 * 1024,
                "socket_timeout": 20, "retries": 1,
                "match_filter": yt_dlp.utils.match_filter_func("duration < 1200"),
            }
            with yt_dlp.YoutubeDL(options) as ydl:
                ydl.download([f"https://www.youtube.com/watch?v={video_id}"])
            files = [x for x in folder.glob("source.*") if x.is_file()]
            if not files or files[0].stat().st_size > 80 * 1024 * 1024:
                return ""
            if stop_event is not None and stop_event.is_set():
                return ""
            wav = folder / "audio.wav"
            result = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-i", str(files[0]), "-t", "1200", "-ar", "16000", "-ac", "1", str(wav)], timeout=100, capture_output=True)
            if result.returncode != 0:
                raise RuntimeError("ffmpeg audio conversion failed")
            model = WhisperModel("tiny.en", device="cpu", compute_type="int8")
            segments, _ = model.transcribe(str(wav), language="en", vad_filter=True)
            text = " ".join(x.text.strip() for x in segments).strip()
            print(f"[Video Audio] Local speech transcription: {len(text)} chars")
            return text[:24000]
    except Exception as exc:
        print(f"[Video Audio] Transcription unavailable: {type(exc).__name__}: {str(exc)[:180]}")
        return ""


# Additional video extraction implementations migrated from run_ultrafast.py
def has_embedded_html5_video(page) -> bool:
    """Detect actual HTML5 media across frames, independently of pane heuristics."""
    for frame in page.frames:
        if 'youtube' in (frame.url or '').lower():
            continue
        try:
            if frame.locator('video').count() > 0:
                return True
        except Exception:
            continue
    return False


def capture_embedded_video_frames(page, model: str, stop_event=None) -> list[str]:
    """Sample an HTML5 video inside the LMS (not a YouTube player).

    Video frames are visual evidence only; they do not contain spoken audio.
    Restores playback position/state after sampling and never downloads protected media.
    """
    if not is_vision_model(model):
        print('[Embedded Video] Model is not vision-capable; cannot inspect frames.')
        return []
    for frame in page.frames:
        try:
            videos = frame.locator('video')
            if not videos.count():
                continue
            video = videos.first
            metadata = video.evaluate('''v => ({duration: v.duration, currentTime: v.currentTime, paused: v.paused, readyState: v.readyState})''')
            duration = float(metadata.get('duration') or 0)
            if not 1 < duration < 7200 or not math.isfinite(duration):
                print('[Embedded Video] Duration unavailable; skipping frame sampling.')
                continue
            print(f'[Embedded Video] HTML5 player detected ({duration:.0f}s). Sampling visual frames.')
            images = []
            try:
                # Pause only while sampling, and restore the original position.
                video.evaluate('(v) => v.pause()')
                for fraction in (0.08, 0.24, 0.40, 0.56, 0.72, 0.90):
                    if stop_event is not None and stop_event.is_set():
                        break
                    target = max(0, min(duration - 0.2, duration * fraction))
                    video.evaluate('''(v, t) => new Promise(resolve => {let done=false;const finish=()=>{if(!done){done=true;v.removeEventListener('seeked',finish);resolve();}};v.addEventListener('seeked',finish,{once:true});v.currentTime=t;setTimeout(finish,2500);})''', target)
                    frame.wait_for_timeout(120)
                    raw = video.screenshot(type='jpeg', quality=65, timeout=6000)
                    if raw and len(raw) > 1500:
                        images.append(base64.b64encode(raw).decode('ascii'))
            finally:
                try:
                    video.evaluate('''(v, state) => {v.currentTime=state.currentTime; if(!state.paused) v.play().catch(()=>{}); }''', metadata)
                except Exception:
                    pass
            print(f'[Embedded Video] Captured {len(images)} frames (visual only; narration not transcribed).')
            return images
        except Exception as exc:
            print(f'[Embedded Video] Player capture unavailable: {type(exc).__name__}: {str(exc)[:180]}')
    return []


def capture_youtube_video_frames(video_id: str, model: str, stop_event=None) -> list[str]:
    """Last resort: sample actual video frames for an Ollama vision model.

    Does not claim to hear audio. Download and decode are bounded and temporary.
    """
    if not re.fullmatch(r'[A-Za-z0-9_-]{11}', video_id or ''):
        print('[Video Vision] Invalid video ID; skipping.'); return []
    if not is_vision_model(model):
        print('[Video Vision] Selected model has no verified image capability; skipping video frames.'); return []
    try:
        import yt_dlp
        import imageio_ffmpeg
    except ImportError as exc:
        print(f'[Video Vision] Optional video tools unavailable ({exc}); using reasoning fallback.')
        return []
    if stop_event is not None and stop_event.is_set(): return []
    print(f'[Video Vision] Attempting actual video frame analysis for {video_id}.')
    try:
        with tempfile.TemporaryDirectory(prefix='wiseman_video_') as tmp:
            target = str(Path(tmp) / 'clip.%(ext)s')
            opts = {'format':'best[height<=480][ext=mp4]/best[height<=480]/worst',
                    'outtmpl':target, 'quiet':True, 'no_warnings':True,
                    'noplaylist':True, 'socket_timeout':15, 'retries':1,
                    'max_filesize':100*1024*1024, 'extract_flat':False}
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info('https://www.youtube.com/watch?v='+video_id, download=False)
                duration = float(info.get('duration') or 0)
                if not 0 < duration <= 1200:
                    print('[Video Vision] Unknown/long video duration; skipping bounded capture.'); return []
                if stop_event is not None and stop_event.is_set(): return []
                ydl.download(['https://www.youtube.com/watch?v='+video_id])
            candidates = [f for f in Path(tmp).glob('clip.*') if f.is_file() and f.stat().st_size <= 100*1024*1024]
            if not candidates: return []
            video = candidates[0]
            ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
            samples = [duration*x for x in (0.08,0.23,0.40,0.57,0.74,0.90)]
            frames=[]
            for second in samples:
                if stop_event is not None and stop_event.is_set(): break
                result = subprocess.run([ffmpeg,'-nostdin','-hide_banner','-loglevel','error',
                    '-ss',str(round(second,2)),'-i',str(video),'-frames:v','1',
                    '-vf','scale=960:-2','-f','image2pipe','-vcodec','mjpeg','-'],
                    capture_output=True,timeout=25,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                if result.returncode == 0 and result.stdout.startswith(b'\xff\xd8'):
                    frames.append(base64.b64encode(result.stdout).decode('ascii'))
            print(f'[Video Vision] Extracted {len(frames)} sampled frames from {duration:.0f}s video (visual only; audio unavailable).')
            return frames
    except Exception as exc:
        print(f'[Video Vision] Download/decode failed: {type(exc).__name__}: {str(exc)[:250]}')
        return []


def fetch_youtube_transcript_with_duration(video_id: str) -> tuple[str, float]:
    if YouTubeTranscriptApi is None:
        raise RuntimeError("youtube-transcript-api is not installed.")

    langs = ["en", "en-US", "en-GB", "en-AU", "en-CA"]
    api = YouTubeTranscriptApi()

    if hasattr(api, "fetch"):
        fetched = None
        try:
            fetched = list(api.fetch(video_id, languages=langs))
        except Exception:
            try:
                t_list = api.list(video_id)
                chosen = None
                for t in t_list:
                    if str(getattr(t, "language_code", "")).startswith("en"):
                        chosen = t
                        break
                if chosen is None:
                    first_t = next(iter(t_list))
                    chosen = first_t.translate("en") if getattr(first_t, "is_translatable", False) else first_t
                fetched = list(chosen.fetch())
            except Exception:
                fetched = list(api.fetch(video_id))

        parts = [getattr(s, "text", str(s)) for s in fetched]
        if fetched:
            last = fetched[-1]
            est_dur = float(getattr(last, "start", 0.0)) + float(getattr(last, "duration", 5.0))
        else:
            est_dur = 120.0
    else:
        try:
            fetched = YouTubeTranscriptApi.get_transcript(video_id, languages=langs)
        except Exception:
            fetched = YouTubeTranscriptApi.get_transcript(video_id)
        parts = [s["text"] for s in fetched]
        if fetched:
            last = fetched[-1]
            est_dur = float(last.get("start", 0.0)) + float(last.get("duration", 5.0))
        else:
            est_dur = 120.0

    cleaned = " ".join(p.replace("\n", " ").strip() for p in parts if p)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned:
        raise RuntimeError("Transcript returned empty text.")
    return cleaned, max(30.0, est_dur)


def try_open_builtin_transcript(page, state: dict, frame_map: dict, kinematics: HumanKinematics) -> bool:
    for el in state.get("elements", []):
        lbl = (el.get("text") or "").strip().lower()
        if lbl in ("transcript", "tapescript", "show transcript", "view transcript"):
            frame = frame_map.get(el["id"])
            if frame:
                try:
                    loc = frame.locator(f'[data-ai-id="{el["id"]}"]').first
                    kinematics.click_locator(page, loc)
                    print(f"   -> Opened Wiseman built-in '{el['text']}' panel.")
                    time.sleep(0.5)
                    return True
                except Exception:
                    pass
    return False



def _youtube_ad_request(route):
    """Conservative per-tab ad filtering; never block YouTube video or captions."""
    from urllib.parse import urlsplit
    host = (urlsplit(route.request.url).hostname or '').lower()
    blocked = ('doubleclick.net', 'googlesyndication.com', 'googleadservices.com',
               'adservice.google.com', 'pagead2.googlesyndication.com')
    if any(host == domain or host.endswith('.' + domain) for domain in blocked):
        print('[YouTube Ad Filter] Blocked advertising host: ' + host)
        route.abort()
    else:
        route.continue_()


def fetch_captions_in_browser(page, video_id: str) -> str:
    """Try the public YouTube transcript panel in an isolated temporary tab."""
    tab = None
    try:
        print('[YouTube Browser Captions] Opening temporary YouTube tab.')
        tab = page.context.new_page()
        try:
            tab.route('**/*', _youtube_ad_request)
            print('[YouTube Ad Filter] Temporary-tab network filter active.')
        except Exception as exc:
            print(f'[YouTube Ad Filter] Could not enable filtering: {type(exc).__name__}')
        tab.goto(f'https://www.youtube.com/watch?v={video_id}', wait_until='domcontentloaded', timeout=20000)
        try:
            tab.locator('ytd-watch-flexy').first.wait_for(timeout=12000)
        except Exception:
            print('[YouTube Browser Captions] Watch page did not finish rendering.')
        # Detect player ads without confusing them with the requested video.
        try:
            if tab.locator('.ad-showing, .ytp-ad-player-overlay').count():
                print('[YouTube Ad Filter] YouTube player advertisement detected; network filter may not block in-stream ads.')
        except Exception:
            pass
        # Expand the video description, not an unrelated #expand button.
        for selector in ('ytd-watch-metadata #description-inline-expander #expand',
                         'ytd-text-inline-expander #expand',
                         'ytd-watch-metadata tp-yt-paper-button#expand'):
            try:
                item = tab.locator(selector).first
                if item.count() and item.is_visible():
                    item.click(timeout=2500)
                    print('[YouTube Browser Captions] Expanded video description.')
                    break
            except Exception:
                continue
        opened = False
        selectors = ('ytd-video-description-transcript-section-renderer button',
                     'ytd-video-description-transcript-section-renderer',
                     'button:has-text("Show transcript")',
                     'button:has-text("Transcript")',
                     'yt-button-shape button[aria-label*="transcript" i]')
        for attempt in range(3):
            for selector in selectors:
                try:
                    item = tab.locator(selector).first
                    if item.count() and item.is_visible():
                        item.click(timeout=2500)
                        print(f'[YouTube Browser Captions] Clicked transcript control: {selector}')
                        opened = True
                        break
                except Exception:
                    continue
            if opened:
                break
            tab.wait_for_timeout(1200)
        if not opened:
            print('[YouTube Browser Captions] No visible transcript control; captions may be unavailable or YouTube may require verification.')
            return ''
        # YouTube's newer chaptered transcript UI uses view-model elements,
        # not only the legacy ytd-transcript-segment-renderer.
        selectors = (
            'ytd-transcript-segment-renderer .segment-text',
            'yt-transcript-segment-view-model .yt-core-attributed-string',
            'yt-transcript-segment-view-model',
            'transcript-segment-view-model',
            'ytd-transcript-segment-renderer yt-formatted-string',
        )
        segments = []
        for retry in range(8):
            for selector in selectors:
                try:
                    locator = tab.locator(selector)
                    if locator.count():
                        values = locator.all_text_contents()
                        values = [v.strip() for v in values if v.strip()]
                        if values:
                            segments = values
                            print(f'[YouTube Browser Captions] Found {len(values)} segments via {selector}')
                            break
                except Exception:
                    continue
            if segments:
                break
            tab.wait_for_timeout(1500)
        if not segments:
            print('[YouTube Browser Captions] Panel clicked but no matching segments (legacy or chaptered view-model).')
            return ''
        cleaned = [re.sub(r'\s+', ' ', x).strip() for x in segments if x.strip()]
        # Avoid duplicates if both a wrapper and a child match.
        cleaned = [x for i, x in enumerate(cleaned) if i == 0 or x != cleaned[i-1]]
        text = ' '.join(cleaned).strip()
        if len(text) >= 40:
            print(f'[YouTube Browser Captions] Retrieved {len(text)} characters from temporary tab.')
            return text
        print(f'[YouTube Browser Captions] Caption panel contained only {len(text)} characters.')
    except Exception as exc:
        print(f'[YouTube Browser Captions] Failed: {type(exc).__name__}: {str(exc)[:180]}')
    finally:
        if tab is not None:
            try:
                tab.close()
            except Exception:
                pass
    return ''


def resolve_youtube_fallback(*, error, page, state, frame_map, kinematics, video_id,
                             model, stop_event, vision_enabled, transcript, images,
                             open_builtin, observe, transcribe, start_playback,
                             capture_frames, wait_passage, capture_passage):
    """Unified caption -> built-in transcript -> local audio -> visual fallback.

    Browser/session operations are explicit callbacks, not hidden engine globals.
    Returns updated page, state, frame_map, transcript, images, and whether
    a visual fallback completed. Never skips a lesson on missing captions.
    """
    print(f"[Warning] Could not fetch YouTube transcript ({error}). Trying built-in transcript...")
    if open_builtin(page, state, frame_map, kinematics):
        page, state, frame_map = observe()
        transcript = state.get("left_passage_pane", "")
    if not transcript:
        transcript = fetch_captions_in_browser(page, video_id)
    if not transcript:
        print("[Video Audio] Captions unavailable; attempting local speech transcription.")
        speech = transcribe(video_id, stop_event)
        if speech:
            transcript = "[YOUTUBE AUDIO - locally transcribed speech]\n" + speech
    fallback_done = False
    if not transcript:
        print("[Video Fallback] Captions unavailable. Keeping the lesson open and using the visible video frame, question, options, and reasoning.")
        transcript = "[CAPTIONS UNAVAILABLE — use attached screenshot and visible question/options; do not skip or quarantine.]"
        start_playback(page, 180.0)
        video_frames = capture_frames(video_id, model, stop_event)
        if video_frames:
            images = video_frames
            print('[Video Vision] Using sampled video frames for visual reasoning.')
        elif vision_enabled:
            try:
                wait_passage(page)
                images = capture_passage(page)
                print(f"[Video Fallback] Captured {len(images)} visual context image(s).")
            except Exception as capture_exc:
                print(f"[Video Fallback] Visual capture failed ({capture_exc}); continuing with question text.")
        fallback_done = True
    return page, state, frame_map, transcript, images, fallback_done


def resolve_embedded_video_evidence(*, page, model, stop_event, vision_enabled, existing_images,
                                    transcribe, capture_frames):
    """Local HTML5 audio and visual fallback without changing lesson navigation."""
    try:
        speech = transcribe(page, stop_event)
    except Exception as exc:
        print(f'[Embedded Audio] Unexpected failure: {type(exc).__name__}: {str(exc)[:160]}')
        speech = ''
    if speech:
        transcript = '[EMBEDDED VIDEO TRANSCRIPT - locally transcribed speech]\n' + speech
    else:
        transcript = '[EMBEDDED VIDEO: speech transcription unavailable; do not claim to have heard narration.]'
    images = capture_frames(page, model, stop_event) if vision_enabled else existing_images
    print(f'[Embedded Media] Speech={bool(speech)}; visual frames={len(images)}')
    return transcript, images, bool(speech or images)
