"""Fill data/llm_cache.json with AI recommendations + summaries for every run (needs the provider's API key, OPENAI_API_KEY by default).

Run once locally before deploying; the deployed app then serves these from cache with zero API calls:
  python scripts/precompute.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from drone_agent import llm  # noqa: E402
from drone_agent.build import build_all  # noqa: E402
from drone_agent.index import Index  # noqa: E402

if not llm.available():
    sys.exit(f"{llm.key_env_name()} not set (put it in .env at the repo root)")
idx = Index(":memory:")
runs = build_all(idx, live_llm=True)
for r in idx.runs():
    print(f"{r['run_id']:22s} summary[{r['summary_source']}]: {r['summary']}")
    for a in idx.alerts(r["run_id"]):
        print(f"   {a['rule_id']:20s} [{a['recommendation_source']}] {a['recommendation']}")
t = llm.usage_totals
print(f"\nlive LLM calls: {t['calls']}, input tokens: {t['input_tokens']}, output tokens: {t['output_tokens']}")
