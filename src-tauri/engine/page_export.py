"""Read-only capture of the live LMS tab through the engine's Chrome CDP endpoint."""
import json
import sys
import zipfile
from pathlib import Path

CDP_URL = 'http://127.0.0.1:9222'


def capture(output: Path, appdata: str = '') -> None:
    from playwright.sync_api import sync_playwright
    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp(CDP_URL, timeout=8000)
        try:
            pages = [page for context in browser.contexts for page in context.pages
                     if page.url.startswith(('http://', 'https://'))]
            if not pages:
                raise RuntimeError('No HTTP(S) LMS tab found on Chrome CDP port 9222')
            # Prefer the active LMS tab, not the app's own Tauri webview or a blank tab.
            page = next((p for p in reversed(pages) if not p.is_closed()), None)
            if page is None:
                raise RuntimeError('No open LMS tab available')
            html = page.content()
            if not html.strip():
                raise RuntimeError('LMS page HTML was empty')
            frames = []
            for index, frame in enumerate(page.frames):
                try:
                    controls = frame.evaluate('''() => Array.from(document.querySelectorAll('button,[role="button"],input,select,a,[tabindex]')).slice(0,400).map(el => {const r=el.getBoundingClientRect(),s=getComputedStyle(el);return {tag:el.tagName.toLowerCase(),id:el.id,classes:typeof el.className==='string'?el.className.slice(0,300):'',role:el.getAttribute('role'),ariaLabel:el.getAttribute('aria-label'),text:(el.innerText||el.textContent||'').trim().slice(0,300),type:el.getAttribute('type'),disabled:!!el.disabled||el.getAttribute('aria-disabled')==='true',visible:r.width>0&&r.height>0&&s.visibility!=='hidden'&&s.display!=='none',outerHTML:el.outerHTML.replace(/\\svalue=("[^"]*"|'[^']*')/gi,' value="[REDACTED]"').slice(0,900)}})''')
                    frames.append({'index': index, 'url': frame.url, 'controls': controls})
                except Exception as exc:
                    frames.append({'index': index, 'url': frame.url, 'error': str(exc)})
            screenshot = page.screenshot(full_page=False, timeout=10000)
            if not screenshot.startswith(b'\x89PNG\r\n\x1a\n'):
                raise RuntimeError('Screenshot was not a PNG')
            with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
                archive.writestr('page.html', html)
                archive.writestr('dom.json', json.dumps({'pageUrl': page.url, 'frames': frames}, indent=2, ensure_ascii=False))
                archive.writestr('screenshot.png', screenshot)
                archive.writestr('appdata-path.txt', appdata)
                archive.writestr('README.txt', 'Automatically captured from the Chrome LMS tab via CDP. Includes live page HTML, controls across accessible frames and a viewport screenshot. Review before sharing: page content may include names, answers, tokens or other personal information. Capture is read-only.\n')
            with zipfile.ZipFile(output) as archive:
                assert archive.testzip() is None
                assert {'page.html', 'dom.json', 'screenshot.png'} <= set(archive.namelist())
        finally:
            browser.close()


if __name__ == '__main__':
    try:
        capture(Path(sys.argv[1]), sys.argv[2] if len(sys.argv) > 2 else '')
    except Exception as exc:
        print(f'Automatic LMS page capture failed: {type(exc).__name__}: {exc}', file=sys.stderr)
        sys.exit(1)
