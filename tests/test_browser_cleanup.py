import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src-tauri'/'engine'))
import browser_manager as m
class Page:
    def __init__(self,url):self.url=url;self.closed=False
    def is_closed(self):return self.closed
class Context:
    def __init__(self):self.pages=[Page('https://wiseman.example/lesson'),Page('https://example.org/')]
class Browser:
    def __init__(self,c):self.contexts=[c];self.closed=False
    def close(self):self.closed=True
class Chromium:
    def __init__(self,b):self.browser=b
    def connect_over_cdp(self,url):return self.browser
class Playwright:
    def __init__(self,b):self.chromium=Chromium(b)
for fail in (False,True):
    ctx=Context();browser=Browser(ctx);cleaned=[]
    try:
        with m.managed_lms_connection(Playwright(browser),'http://127.0.0.1:9222','https://wiseman.example',lambda page:cleaned.append(page.url)) as (b,c):
            assert b is browser and c is ctx
            if fail:raise ValueError('test')
    except ValueError:
        assert fail
    assert cleaned==['https://wiseman.example/lesson']
    assert not browser.closed
    assert len(ctx.pages)==2
print('PASS: normal and exceptional cleanup; preserves Chrome and tabs')
