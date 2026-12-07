"""Print alert precision/recall over the scripted scenarios."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from drone_agent.evaluate import evaluate  # noqa: E402

print(json.dumps(evaluate(), indent=2))
