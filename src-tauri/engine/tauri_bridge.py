import argparse, json, os, sys, threading, traceback, re, urllib.request
from pathlib import Path
HERE=Path(__file__).resolve().parent
DATA=Path(os.environ.get('WISEMAN_DATA_DIR', HERE)); DATA.mkdir(parents=True,exist_ok=True)
os.chdir(DATA); sys.path.insert(0,str(HERE))


class LiveStream:
 def __init__(self, stream, prefix=''):
  self.stream=stream; self.prefix=prefix; self._buffer=''
  # Write UTF-8 bytes directly to the redirected pipe. This bypasses the
  # Windows ANSI console code page (for example CP950) used by TextIOWrapper.
  self.binary=getattr(stream, 'buffer', None) if stream is not None else None
 def _emit(self, line):
  text=self.prefix+line+'\n'
  if self.binary is not None:
   self.binary.write(text.encode('utf-8', errors='backslashreplace')); self.binary.flush()
  elif self.stream is not None:
   # Last-resort fallback for unusual hosts without a binary buffer.
   encoding=getattr(self.stream, 'encoding', None) or 'utf-8'
   safe=text.encode(encoding, errors='backslashreplace').decode(encoding, errors='replace')
   self.stream.write(safe); self.stream.flush()
 def write(self, text):
  if not text:return 0
  text=str(text); self._buffer += text
  while '\n' in self._buffer:
   line,self._buffer=self._buffer.split('\n',1)
   if line.strip(): self._emit(line)
  return len(text)
 def flush(self):
  if self._buffer.strip(): self._emit(self._buffer); self._buffer=''
  elif self.binary is not None: self.binary.flush()
  elif self.stream is not None: self.stream.flush()
 def isatty(self): return False

def load_engine():
 import run_ultrafast as e
 e.BASE_DIR=DATA; e.MEMORY_FILE=DATA/'ui_memory.json'; e.DIAGNOSTICS_DIR=DATA/'diagnostics'; e.ISOLATED_PROFILE_DIR=DATA/'chrome-profile'; e.LOCAL_OLLAMA_DIR=DATA/'ollama'; e.LOCAL_OLLAMA_MODELS=DATA/'ollama_models'
 return e

def main():
 p=argparse.ArgumentParser(); p.add_argument('command'); p.add_argument('--model',default='gemma4:e4b'); p.add_argument('--vram-profile',default='Balanced · recommended'); p.add_argument('--incorrect-rate',type=int,default=15); p.add_argument('--context',type=int,default=8192); p.add_argument('--thinking',dest='thinking',action='store_true'); p.add_argument('--no-thinking',dest='thinking',action='store_false'); p.set_defaults(thinking=False); a=p.parse_args(); e=load_engine()
 if a.command=='save-setup':
  payload=json.loads(sys.stdin.read() or '{}'); mem=e.load_memory(); mem['first_launch_complete']=True
  provider=str(payload.get('provider') or mem.get('ai_provider') or 'local')
  if provider not in ('local','openrouter','orcarouter'): raise ValueError('Invalid provider')
  mem['ai_provider']=provider
  for prefix,model_field,key_field in (('openrouter','openrouter_model','openrouter_api_key_dpapi'),('orcarouter','orcarouter_model','orcarouter_api_key_dpapi')):
   incoming=str(payload.get(prefix+'_model') or '').strip()
   if incoming:
    if not re.fullmatch(r'[A-Za-z0-9._:/+\-]+',incoming) or '/' not in incoming: raise ValueError('Invalid '+prefix+' model ID')
    mem[model_field]=incoming
   elif not mem.get(model_field):
    mem[model_field]='openrouter/free' if prefix=='openrouter' else 'z-ai/glm-5.3-flash-free'
   secret=str(payload.get(prefix+'_api_key') or '').strip()
   if secret: mem[key_field]=e._protect_secret(secret)
  mem['wiseman_login_name']=str(payload.get('username') or mem.get('wiseman_login_name') or '').strip()
  password=str(payload.get('password') or '')
  if password: mem['wiseman_password_dpapi']=e._protect_secret(password)
  e.save_memory(mem); print(json.dumps({'ok':True})); return
 if a.command=='provider-status':
  mem=e.load_memory(); print(json.dumps({'provider':mem.get('ai_provider','local'),'model':mem.get('openrouter_model') or 'openrouter/free','has_key':bool(mem.get('openrouter_api_key_dpapi')),'orca_model':mem.get('orcarouter_model') or 'z-ai/glm-5.3-flash-free','orca_has_key':bool(mem.get('orcarouter_api_key_dpapi'))})); return
 if a.command=='save-provider':
  payload=json.loads(sys.stdin.read() or '{}'); mem=e.load_memory()
  model=str(payload.get('model') or '').strip(); key=str(payload.get('key') or '').strip(); provider=str(payload.get('provider') or 'openrouter');
  if provider not in ('openrouter','orcarouter'): raise ValueError('Invalid provider')
  if not model: model='openrouter/free' if provider=='openrouter' else 'z-ai/glm-5.3-flash-free'
  if not re.fullmatch(r'[A-Za-z0-9._:/+\-]+',model) or '/' not in model: raise ValueError('Invalid provider/model ID')
  key_field='orcarouter_api_key_dpapi' if provider=='orcarouter' else 'openrouter_api_key_dpapi'
  model_field='orcarouter_model' if provider=='orcarouter' else 'openrouter_model'
  if key: mem[key_field]=e._protect_secret(key)
  if not mem.get(key_field): raise ValueError(provider+' API key required')
  mem[model_field]=model; mem['ai_provider']=provider; e.save_memory(mem)
  print(json.dumps({'ok':True,'has_key':True,'model':model})); return
 if a.command=='openrouter-models':
  req=urllib.request.Request('https://openrouter.ai/api/v1/models',headers={'Accept':'application/json'})
  with urllib.request.urlopen(req,timeout=25) as resp: data=json.loads(resp.read())
  items=[]
  for m in data.get('data',[]):
   mid=str(m.get('id') or ''); arch=m.get('architecture') or {}
   if 'image' not in (arch.get('input_modalities') or []): continue
   if not re.fullmatch(r'[A-Za-z0-9._:/+\-]+',mid): continue
   items.append({'id':mid,'name':str(m.get('name') or mid)})
  print(json.dumps({'models':sorted(items,key=lambda x:x['name'].lower())[:250]})); return
 if a.command=='hardware': print(json.dumps(e.detect_hardware_capabilities())); return
 if a.command=='diagnostics': print(json.dumps({'path':str(e.create_diagnostic_bundle('manual Tauri export'))})); return
 if a.command=='ensure-runtime': e.ensure_ollama_server(); print(json.dumps({'ok':True,'models':e.get_installed_models()})); return
 if a.command=='run':
  # pythonw is fully buffered by default. Replace both streams with line-flushing
  # wrappers so the Tauri activity console receives logs while the agent runs.
  sys.stdout=LiveStream(sys.__stdout__)
  sys.stderr=LiveStream(sys.__stderr__,'[Python] ')
  print(f'[Engine] Starting session with model={a.model}, context={a.context}, profile={a.vram_profile}',flush=True)
  stop=threading.Event()
  try:
   os.environ['WISEMAN_CONTEXT_TOKENS']=str(a.context)
   e.run_agent_session(a.model,stop,lambda n:print(f'[UI] completed_today={n}',flush=True),lambda status,current,total:print(f'[Download] {status} {current}/{total}',flush=True),lambda:a.incorrect_rate,a.vram_profile,a.thinking)
  except KeyboardInterrupt:stop.set()
  finally:
   print('[Engine] Session is shutting down.',flush=True)
   try:e.release_all_ollama_models();e.stop_owned_ollama_server()
   except Exception:pass
  return
 raise SystemExit('unknown command')
if __name__=='__main__':
 try: main()
 except Exception:
  traceback.print_exc(file=sys.stderr);sys.exit(1)
