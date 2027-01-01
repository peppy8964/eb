"""Regression: direct executor submissions must enter the post-submit guard."""
import ast
from pathlib import Path

source = Path(__file__).resolve().parents[1] / "src-tauri/engine/run_ultrafast.py"
text = source.read_text(encoding="utf-8")
ast.parse(text)
start = text.index("                if submitted_now:\n                    # The action executor")
end = text.index("                if SIMULATE_HUMAN_TIMING:", start)
block = text[start:end]
assert block.index("pending_submitted_step = current_question_step") < block.index("reserved_used_words.update")
assert "pending_submit_waits = 0" in block
assert "if current_question_step:" in block
print("PASS: direct submission arms navigation guard before word-bank reservation")
