import sys, pathlib, ast, json
root=pathlib.Path(__file__).resolve().parents[1]; engine=root/'src-tauri'/'engine';sys.path.insert(0,str(engine))
import run_ultrafast as e, browser_manager, screenshot_manager, browser_interactions, page_observer
from phase1_compat import bind_function
for name,mod in [('ensure_isolated_chrome',browser_manager),('capture_passage_with_natural_scroll',screenshot_manager),('scan_once',page_observer),('observe_browser',page_observer)]:
    a=getattr(e,name);b=getattr(mod,name)
    assert a.__code__.co_code==b.__code__.co_code,name
    assert a.__globals__ is e.__dict__,name
assert e.HumanKinematics is browser_interactions.HumanKinematics
for name,member in vars(e.HumanKinematics).items():
    fn=member.__func__ if isinstance(member,(staticmethod,classmethod)) else member
    if callable(fn) and hasattr(fn,'__code__'):assert fn.__globals__ is e.__dict__,name
conf=json.loads((root/'src-tauri'/'tauri.conf.json').read_text())
for module in ['browser_interactions.py','page_observer.py']:
 assert module in str(conf)
print('PASS: Phase 2 moved functions, shared globals, class methods, packaging')
