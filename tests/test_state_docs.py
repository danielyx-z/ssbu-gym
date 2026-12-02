"""docs/STATES.md must match what tools/gen_state_docs.py produces."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location(
    "gen_state_docs", ROOT / "tools" / "gen_state_docs.py")
gen_state_docs = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(gen_state_docs)


def test_states_doc_is_up_to_date():
    assert gen_state_docs.check(), (
        "docs/STATES.md is stale; run python tools/gen_state_docs.py")
