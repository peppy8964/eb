"""Local speech extraction for accessible HTML5 lesson videos.

No DRM bypass, credentials logging, persistent media, or external ASR service.
"""
import base64
from pathlib import Path
import subprocess
import tempfile
from urllib.parse import urlsplit

MAX_MEDIA_BYTES = 80 * 1024 * 1024


def _media_source(page):
    for frame in page.frames:
        try:
            locator = frame.locator('video').first
            if not locator.count():
                continue
            info = locator.evaluate('v => ({src:v.currentSrc || v.src || "", duration:v.duration, tracks:[...v.textTracks].map(t=>({kind:t.kind, mode:t.mode}))})')
            if 1 < float(info.get('duration') or 0) < 7200:
                return frame, locator, info
        except Exception:
            continue
    return None


def _download_accessible_media(page, frame, video, src, target):
    """Read the video already accessible to the logged-in browser."""
    parts = urlsplit(src)
    if parts.scheme in ('http', 'https'):
        # Use the authenticated browser request context, not an unauthenticated downloader.
        response = page.context.request.get(src, timeout=45000, headers={'Referer': frame.url})
        if not response.ok:
            raise RuntimeError(f'media HTTP {response.status}')
        length = int(response.headers.get('content-length', '0') or '0')
        if length > MAX_MEDIA_BYTES:
            raise RuntimeError('media exceeds 80 MiB safety limit')
        data = response.body()
        if len(data) > MAX_MEDIA_BYTES:
            raise RuntimeError('media exceeds 80 MiB safety limit')
        target.write_bytes(data)
        return len(data)
    if parts.scheme == 'blob':
        # Blob URLs are bound to the page origin. Read them in that same frame.
        # The size check happens before transferring bytes to Python.
        meta = video.evaluate('''async v => {const b=await (await fetch(v.currentSrc)).blob();window.__wisemanMediaBlob=b;return {size:b.size,type:b.type}}''')
        if int(meta['size']) > MAX_MEDIA_BYTES:
            raise RuntimeError('blob media exceeds 80 MiB safety limit')
        # Bounded 512 KiB chunks avoid a huge base64 string in the JS bridge.
        with target.open('wb') as out:
            for start in range(0, int(meta['size']), 512 * 1024):
                chunk = video.evaluate('''async (v, range) => {
                    const b=window.__wisemanMediaBlob;
                    const bytes=new Uint8Array(await b.slice(range[0],range[1]).arrayBuffer());
                    let s='';for(const x of bytes)s+=String.fromCharCode(x);return btoa(s);
                }''', [start, min(int(meta['size']), start + 512 * 1024)])
                out.write(base64.b64decode(chunk))
        try: video.evaluate('() => {delete window.__wisemanMediaBlob}')
        except Exception: pass
        return target.stat().st_size
    raise RuntimeError('unsupported media URL scheme; stream/DRM capture not available')


def transcribe_embedded_video(page, stop_event=None):
    """Return local transcript or empty string, without stopping the lesson."""
    found = _media_source(page)
    if not found:
        print('[Embedded Audio] No accessible HTML5 video element found.')
        return ''
    frame, video, info = found
    if stop_event is not None and stop_event.is_set():
        return ''
    src = str(info.get('src') or '')
    if not src:
        print('[Embedded Audio] Player has no media source.')
        return ''
    print(f'[Embedded Audio] Found {float(info["duration"]):.0f}s video; preparing local speech transcription.')
    try:
        import imageio_ffmpeg
        from faster_whisper import WhisperModel
    except ImportError as exc:
        print(f'[Embedded Audio] Missing transcription dependency: {exc}')
        return ''
    try:
        with tempfile.TemporaryDirectory(prefix='wiseman_asr_') as directory:
            media = Path(directory) / 'lesson_media.bin'
            wav = Path(directory) / 'speech.wav'
            size = _download_accessible_media(page, frame, video, src, media)
            if size < 2048:
                raise RuntimeError('video source is empty')
            if stop_event is not None and stop_event.is_set():
                return ''
            ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
            result = subprocess.run([ffmpeg, '-nostdin', '-hide_banner', '-loglevel', 'error', '-y',
                                     '-i', str(media), '-vn', '-ac', '1', '-ar', '16000',
                                     '-c:a', 'pcm_s16le', str(wav)],
                                    capture_output=True, timeout=150,
                                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            if result.returncode or not wav.is_file() or wav.stat().st_size < 4096:
                raise RuntimeError('audio decoding failed (media may be a stream or have no audio)')
            print('[Embedded Audio] Running local Whisper speech recognition (first use may download model).')
            # CPU int8 avoids consuming Ollama GPU memory. No cloud transcription.
            model = WhisperModel('small', device='cpu', compute_type='int8')
            segments, _ = model.transcribe(str(wav), beam_size=5, vad_filter=True)
            parts = []
            for seg in segments:
                if stop_event is not None and stop_event.is_set():
                    return ''
                text = str(seg.text).strip()
                if text:
                    parts.append(f'[{seg.start:.1f}s] {text}')
            transcript = '\n'.join(parts)[:18000]
            print(f'[Embedded Audio] Transcribed {len(parts)} speech segments, {len(transcript)} characters.')
            return transcript
    except Exception as exc:
        print(f'[Embedded Audio] Could not transcribe: {type(exc).__name__}: {str(exc)[:240]}')
        return ''
