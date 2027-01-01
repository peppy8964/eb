"""Guard regression for the Q3 civic self-rejection in the diagnostic pack."""
import ast
from pathlib import Path
s=(Path(__file__).resolve().parents[1]/'src-tauri/engine/run_ultrafast.py').read_text()
ast.parse(s)
a=s.index('                    if pending_submit_waits >= 12:')
b=s.index('                    interruptible_sleep(1.0, stop_event)',a)
block=s[a:b]
assert 'pending_submitted_step = None' not in block
assert 'pending_submit_waits = 0' not in block
assert 'stop_event.set()' in block
assert 'create_diagnostic_bundle' in block
assert 'current_question_step and current_question_step != pending_submitted_step' in s
print('PASS: waiting for Next cannot clear submitted state or resubmit civic')
