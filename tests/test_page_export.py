import importlib.util
import json
import sys
import tempfile
import types
import zipfile
from pathlib import Path
from unittest.mock import MagicMock

script = Path(__file__).resolve().parents[1] / 'src-tauri' / 'engine' / 'page_export.py'
spec = importlib.util.spec_from_file_location('page_export', script)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

page = MagicMock()
page.url = 'https://example.test/lesson'
page.is_closed.return_value = False
page.content.return_value = '<html><body><button>Next Question</button></body></html>'
page.screenshot.return_value = b'\x89PNG\r\n\x1a\n' + b'png-test'
frame = MagicMock()
frame.url = page.url
frame.evaluate.return_value = [{'tag': 'button', 'text': 'Next Question', 'visible': True}]
page.frames = [frame]
context = MagicMock()
context.pages = [page]
browser = MagicMock()
browser.contexts = [context]
playwright = MagicMock()
playwright.chromium.connect_over_cdp.return_value = browser
manager = MagicMock()
manager.__enter__.return_value = playwright
sys.modules['playwright'] = types.ModuleType('playwright')
sync = types.ModuleType('playwright.sync_api')
sync.sync_playwright = lambda: manager
sys.modules['playwright.sync_api'] = sync

with tempfile.TemporaryDirectory() as tmp:
    output = Path(tmp) / 'page.zip'
    module.capture(output, 'appdata')
    with zipfile.ZipFile(output) as z:
        assert z.testzip() is None
        assert {'page.html', 'dom.json', 'screenshot.png', 'README.txt', 'appdata-path.txt'} <= set(z.namelist())
        assert 'Next Question' in z.read('page.html').decode()
        assert json.loads(z.read('dom.json'))['frames'][0]['controls'][0]['text'] == 'Next Question'
    assert playwright.chromium.connect_over_cdp.call_args.args == ('http://127.0.0.1:9222',)
    browser.contexts = []
    try:
        module.capture(Path(tmp) / 'empty.zip')
        raise AssertionError('Empty browser must fail')
    except RuntimeError as exc:
        assert 'No HTTP(S) LMS tab' in str(exc)
    assert not (Path(tmp) / 'empty.zip').exists()
print('page export mock capture, ZIP integrity, and missing-tab failure: PASS')
