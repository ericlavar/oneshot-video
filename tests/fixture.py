"""The fixture: forty seconds of a talk and twenty seconds built to the shape of a stream
(tests/fixtures/, credited in CREDITS.md), each with its transcript and a small plan.

  from tests.fixture import FIXTURES, clip
  plan = clip("talk", tmp)      # tmp/talk/plan.json, a working clip folder with absolute paths

The plans in tests/fixtures name their files from the top of the source folder; clip() writes a copy
whose paths are absolute, so the scripts find them from any working folder.
"""
import json
from pathlib import Path

FIXTURES = Path(__file__).resolve().parent / "fixtures"
NAMES = ("talk", "stream")


def clip(name, folder):
    """A clip folder for the fixture `name` ("talk" or "stream") inside `folder`; returns its plan.json."""
    plan = json.loads((FIXTURES / f"{name}.plan.json").read_text())
    plan["source"]["video"] = str(FIXTURES / f"{name}.mp4")
    plan["source"]["words"] = str(FIXTURES / f"{name}.words.json")
    d = Path(folder) / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "plan.json").write_text(json.dumps(plan, indent=2))
    return d / "plan.json"
