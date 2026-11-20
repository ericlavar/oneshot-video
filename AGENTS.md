# Working on cutroom

This repository is an agent skill and the command behind it. `SKILL.md` is what an agent follows when someone uses cutroom; this file is for an agent that changes it.

## Layout

- `SKILL.md`: the one page a session reads first (check the machine, write the brief, read the workflow for the job, the rules every job keeps). `edit/SKILL.md` sends a session that loads the `cutroom-edit` skill to the edit job.
- `workflows/`: one page for each job (`cut.md`, `edit.md`, `make.md`), each step naming the reference to read at that step.
- `references/`: the craft and the mechanics, one page for each part (`references/audiences.md` for the profiles and placements, `references/plan.md` for the plan).
- `cli/cutroom`: the command, a short launcher that runs `python -m cutroom` from this folder. `cutroom/cli.py` holds the table of verbs.
- `cutroom/`: the Python package. `cutroom/profiles.py` is the one table of numbers, `cutroom/plan.py` the plan's schema. Every verb runs a module of the package; `cutroom/matte.swift` is the source of the matte tool, which `cutroom setup` compiles.
- `renderer/`: the Remotion project. `src/Clip.tsx` draws a plan, `src/captions/` the captions, `src/graphics/` and `src/kit/` the graphics.
- `tests/`: the suite, on the fixture in `tests/fixtures/`. It renders stills and sound, never whole videos.
- `.claude-plugin/`, `.codex-plugin/`, `.cursor-plugin/`, `gemini-extension.json`: the manifests that let the public install cutroom as a plugin. Check the Claude Code one with `claude plugin validate . --strict`.
- The runtime (the Python environment, the models, Remotion's packages, the matte tool) lives in `~/.cutroom` or the folder `cutroom setup --prefix` names, linked into this folder. Never commit it.

## Rules

- **One table of numbers.** Every default lives in `cutroom/profiles.py`. A new one is a row there, with `calm`'s value first so a plan that names no profile renders as before. A page that states a number from the table keys it in a table with a column "In `cutroom/profiles.py`"; `tests/test_pages.py` fails when the two differ.
- **A new capability** is a field of the plan's schema in `cutroom/plan.py`, a verb or an option the code understands, a test that fails without it and a paragraph in the workflow or reference that tells a session when to use it. Behaviour a session cannot find in the pages does not exist.
- **Every verb reports the same way:** the files it wrote, then its warnings, `--json` for one object, exit codes 0 done, 1 failed, 2 a wrong call, 3 a missing key with the command that gets it, 4 a check that warns.
- **A job's files live in the job's folder.** The tool's own folder is never written by a job.
- **Run the suite** from the top: `.venv/bin/python -m unittest discover -s tests -t .`. Check changes on real footage and look at what they make: stills, sheets, the reports.
- **The pages** are plain English in full sentences, with no em dashes and never a comma before "and" that joins a clause or ends a list. A page states what is, never what an earlier version did. A page names verbs, never a module's path.
- **Never commit** media, transcripts, work folders, keys or personal paths.
