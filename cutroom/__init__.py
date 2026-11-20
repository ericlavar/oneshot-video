"""cutroom: one video tool that starts from who is watching."""
import os
from pathlib import Path

# A module of cutroom runs another as a program with `python -P -m cutroom.<name>`, as cli/cutroom runs the package:
# -P keeps the caller's folder off the path, so the program finds the package through PYTHONPATH alone. Every program
# cutroom starts gets the source folder there.
_SOURCE = str(Path(__file__).resolve().parent.parent)
if _SOURCE not in os.environ.get("PYTHONPATH", "").split(os.pathsep):
    os.environ["PYTHONPATH"] = os.pathsep.join(p for p in (_SOURCE, os.environ.get("PYTHONPATH")) if p)
