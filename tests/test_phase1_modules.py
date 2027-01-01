import ast, importlib, json, os, pathlib, subprocess, sys, tempfile, zipfile
root=pathlib.Path(__file__).resolve().parents[1]
engine=root/'src-tauri/engine'
sys.path.insert(0,str(engine))
import run_ultrafast as e
import hardware, diagnostics, memory_manager, ai_inference, video_extraction
from types import FunctionType
for mod in [hardware,diagnostics,memory_manager,ai_inference,video_extraction]:
    for n,obj in vars(mod).items():
        if isinstance(obj,FunctionType) and obj.__module__==mod.__name__ and n not in ('extract_youtube_id','transcribe_youtube_audio','resolve_youtube_fallback','resolve_embedded_video_evidence'):
            assert hasattr(e,n),n
            assert getattr(e,n).__code__.co_code==obj.__code__.co_code,n
            assert getattr(e,n).__globals__ is e.__dict__,n
assert e.RuntimeTelemetry is diagnostics.RuntimeTelemetry
assert e.LogRouter is diagnostics.LogRouter
assert e.choose_adaptive_context.__module__=='run_ultrafast'
assert e.has_embedded_html5_video(type('P',(),{'frames':[]})()) is False
assert e._canonical_item_key(' Test  Lesson ') == e._canonical_item_key('test lesson')
with tempfile.TemporaryDirectory() as d:
    old=e.MEMORY_FILE
    try:
        e.MEMORY_FILE=pathlib.Path(d)/'ui_memory.json'
        memory=e.load_memory()
        assert 'completed_items' in memory and 'progress_registry' in memory
        memory['completed_items'].append('test:lesson')
        e.save_memory(memory)
        loaded=e.load_memory()
        assert 'test:lesson' in loaded['completed_items']
        assert not list(pathlib.Path(d).glob('*.tmp'))
    finally:e.MEMORY_FILE=old
manifest=json.loads((root/'src-tauri/tauri.conf.json').read_text())['bundle']['resources']
for f in engine.glob('*.py'):
    assert f'engine/{f.name}' in manifest,f.name
    assert ast.parse(f.read_text(encoding='utf-8-sig'))
assert subprocess.run(['node','--check',str(root/'src/main.js')],capture_output=True).returncode==0
print('PASS: import, migrated function code, shared globals, memory round-trip, video, manifest, Python AST, JS syntax')
