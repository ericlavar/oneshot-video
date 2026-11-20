# Security

cutroom runs on your Mac with your agent's permissions. It reads the recordings you point it at and writes only into the job's folder (`./cutroom/<name>/` beside where you work, unless you name another). Its runtime lives in `~/.cutroom`, or in `$(brew --prefix)/var/cutroom` when Homebrew installed it.

## What it fetches

- **`cutroom setup`:** Python packages from PyPI into its own environment (pinned in `requirements.lock`), Remotion's npm packages with its headless Chrome (pinned in `renderer/package-lock.json`) and four model files from Hugging Face, GitHub (opencv_zoo) and jsDelivr, each kept only when its sha256 matches. Every address is in `cutroom/install.py`.
- **While it works,** only what a job asks for:
  - stock footage and stills from Pexels, Pixabay, Coverr, Wikimedia Commons, NASA, the Internet Archive and Openverse, when a job searches for B-roll;
  - a published video's replay graph from YouTube, when you pass `--youtube`;
  - map outlines from jsDelivr, for the route map graphic;
  - ElevenLabs, for a narration, a music bed or a sound effect, only with your key.
- **Keys** are read from the environment or from `~/.config/cutroom/keys.env` and never printed or written into a job's files.
- **No telemetry.** `cutroom report` writes a bug report into the job's folder with your paths, user name, e-mail addresses and anything that looks like a key taken out. It sends nothing anywhere.

## Reporting a vulnerability

Use GitHub's private vulnerability reporting ("Report a vulnerability" on the Security tab), or e-mail kvrancic11@gmail.com. Please don't open a public issue for a security problem. You'll get a reply within a week.
