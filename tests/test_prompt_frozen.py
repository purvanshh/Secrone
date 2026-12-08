"""The v2 VLM prompt was frozen before hand-labelling (see PROCESS.md). Any edit to the prompt template,
the site file it reads, or the output schema changes these hashes and fails this test, so the prompt
can't be quietly tuned against the labels. A deliberate new version needs a new PROMPT_VERSION and tag."""
import hashlib
import json
import os

os.environ["LLM_ENABLED"] = "0"

import pytest

from drone_agent import config
from drone_agent.video import PROMPT_VERSION, VLM_SYSTEM, _schema_hash

META = config.DATA_DIR / "eval" / "runs" / "v2" / "meta.json"


@pytest.mark.skipif(not META.exists(), reason="v2 run not frozen in this checkout")
def test_v2_prompt_is_frozen():
    meta = json.loads(META.read_text())
    assert PROMPT_VERSION == meta["prompt_version"] == "v2"
    assert hashlib.sha256(VLM_SYSTEM.encode()).hexdigest() == meta["prompt_sha256"]


# hash of the strict JSON schema sent with every v2 call (part of the cache key); recorded at freeze time
FROZEN_V2_SCHEMA_HASH = "80f278d20a8f"


@pytest.mark.skipif(not META.exists(), reason="v2 run not frozen in this checkout")
def test_v2_schema_is_frozen():
    assert _schema_hash() == FROZEN_V2_SCHEMA_HASH
