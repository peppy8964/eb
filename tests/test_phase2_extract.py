import pathlib,sys,json
root=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'src-tauri/engine'))
import run_ultrafast as e, browser_manager as b, screenshot_manager as s
for mod,names in [(b,['find_chrome_executable','ensure_foreground_focus']),(s,['select_relevant_images','clamp_clip','get_left_pane_clip','find_left_scroll_target','_safe_passage_screenshot'])]:
 for name in names:
  fn=getattr(e,name); original=getattr(mod,name)
  assert fn.__code__.co_code==original.__code__.co_code,name
  assert fn.__code__.co_consts==original.__code__.co_consts,name
  assert fn.__globals__ is e.__dict__,name
  assert fn.__defaults__==original.__defaults__,name
manifest=json.loads((root/'src-tauri/tauri.conf.json').read_text())['bundle']['resources']
for name in ['browser_manager.py','screenshot_manager.py']:
 assert 'engine/'+name in manifest
assert e.find_chrome_executable() is None or isinstance(e.find_chrome_executable(),str)
print('PASS: 7 moved function bytecode, constants, globals, defaults, manifest, Chrome discovery')
