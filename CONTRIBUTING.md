# Contributing

cutroom is a skill and the command behind it: the pages an agent follows (`SKILL.md`, `workflows/`, `references/`) and the `cutroom` command it runs (`cutroom/`, `renderer/`). `AGENTS.md` holds the rules for changing it. Three kinds of change are welcome:

1. **Craft:** a better rule for choosing a moment, cutting a sentence, placing a caption or mixing sound. These live in `references/` and `workflows/`. A number lives in `cutroom/profiles.py` with its source. A good craft change says what went wrong on a real video and what the new rule does instead.
2. **Tools:** a fix or a new capability in the package (`cutroom/`) or the renderer (`renderer/src/`).
3. **Reach:** a new export, a new agent, a new caption preset or graphic, Linux support.

## Found a bug?

Ask your agent to "report a cutroom bug". It runs `cutroom report DIR --title "..."`, which writes `bug-report.md` with your versions, what `cutroom doctor` says and the log, with your paths, user name and e-mail addresses taken out. Read it, then open an issue with the bug template and paste it in.

## Make it yours

Forking it to match your own channel's look is the intended use:

| You want | Change |
|---|---|
| Your own caption look | `renderer/src/captions/presets.ts` and `references/captions.md` |
| Your colours and fonts | `renderer/src/theme.ts` and `renderer/public/fonts/` |
| Other lengths, pace or loudness for your audience | the profile's row in `cutroom/profiles.py` and its line in `references/audiences.md` |
| What counts as a good moment | `references/selection.md` |
| A new graphic | a component in `renderer/src/graphics/` or `renderer/src/kit/`, registered and documented in `references/graphics.md` |

The agent reads the pages every run, so a changed rule changes the next video.

## Develop

```bash
git clone https://github.com/<you>/cutroom && cd cutroom
brew install python@3.12 ffmpeg whisper-cpp node
cli/cutroom setup
cli/cutroom doctor
.venv/bin/python -m unittest discover -s tests -t .
```

A new capability is a field of the plan's schema in `cutroom/plan.py` or a verb, a test that fails without it and a paragraph in the page that tells a session when to use it. Keep your recordings and job folders outside the repository.

## Pull requests

- One change a pull request, described by what it changes for the person making the video.
- Say how you checked it: the suite, the job and the source you ran it on. Before and after stills help.
- Do not commit media, transcripts, models or `node_modules`.

By contributing you agree that your work is released under this repository's MIT licence.
