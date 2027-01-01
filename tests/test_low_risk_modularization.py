import ast, importlib, sys, zipfile
from pathlib import Path
sys.path.insert(0,'/mnt/data/wiseman_work/src-tauri/engine')
import page_state_helpers as page
import runtime_formatting as fmt
archive=Path('/mnt/data/Wiseman-Provider-Credential-Isolation-Fix.zip')
with zipfile.ZipFile(archive) as z:
 source=z.read('src-tauri/engine/run_ultrafast.py').decode()
tree=ast.parse(source)
names=[n for n in dir(page) if not n.startswith('__')]+[n for n in dir(fmt) if not n.startswith('__')]
nodes=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in names]
ns={}
exec(compile(ast.Module(body=nodes,type_ignores=[]),'baseline','exec'),ns)
fixtures={
 '_detect_page_type':[('https://portal.wiseman.com.hk/select_skill',),('abc/select_module',),('abc/select_theme',),('',)],
 'is_login_screen':[({'elements':[{'tag':'input:password'}]},),({'elements':[]},)],
 'is_score_screen':[({'full_page_fallback':'Your Score: 80%'},),({'full_page_fallback':'Lesson'},)],
 '_is_text_input_tag':[('textarea',),('input:text',),('input:radio',),('button',)],
 'has_unfilled_blanks':[({'elements':[{'tag':'input:text','state':''}]},),({'elements':[{'tag':'input:text','state':'value=hello'}]},)],
 'has_existing_answer':[({'elements':[{'tag':'input:checkbox','state':'checked'}]},),({'elements':[]},)],
 'is_submit_disabled':[({'elements':[{'text':'Submit','state':'disabled'}]},),({'elements':[{'text':'Submit','state':''}]},)],
 'is_question_already_complete':[({'elements':[{'text':'Next question','state':''}]},),({'elements':[]},)],
 'hardware_summary':[({'gpu':'Test GPU','vram_total_gb':10,'vram_free_gb':8,'ram_gb':16,'recommended_ctx':8192},)],
 '_action_signature':[({'url':'a'}, {'id':'1'}, 'click'),({'url':'b'}, {'text':'hi'}, 'fill')],
}
base={'url':'one','headings':['A'],'lesson_progress':{'current_step':1},'elements':[{'text':'Submit','state':''}]}
after={'url':'two','headings':['B'],'lesson_progress':{'current_step':2},'elements':[{'text':'Submit','state':'disabled'},{'text':'Next','state':''}]}
fixtures['summarize_diff']=[(base,base),(base,after)]
count=0
for name,cases in fixtures.items():
 moved=getattr(page,name,None) or getattr(fmt,name)
 for args in cases:
  assert moved(*args)==ns[name](*args),(name,args)
  count+=1
# Import compatibility: old callers can still import names from run_ultrafast.
engine=importlib.import_module('run_ultrafast')
for name in fixtures:
 assert getattr(engine,name) is (getattr(page,name,None) or getattr(fmt,name)),name
print('PASS:',count,'behavior parity cases; 11 original entrypoints preserved; engine imports')
