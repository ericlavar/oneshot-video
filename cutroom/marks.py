"""cutroom marks: where viewers and the room reacted, in picture time (DESIGN.md 4.1 item 1).

  cutroom marks DIR [--sound FILE] [--words FILE] [--replay FILE] [--clips FILE] [--chat FILE]

It writes two files: DIR/marks.json holds the moments with their kind and strength;
DIR/transcript.marked.txt is the transcript with each mark beside the sentence it falls in, so a
reader sees where viewers and the room reacted. For a recording whose content is in the words, the
marks rank what the reading found. For a stream, the marks come first and the words around each
give it a head and a tail.

The transcript is --words, else the one *.words.json in DIR. Each source is optional and runs
where what it needs is there:

- `replay`: the "most replayed" graph of a published version. --replay names a yt-dlp .info.json
  or a heatmap.json; else DIR/heatmap.json, which `cutroom ingest --youtube` writes. A mark is a run
  of peak segments, where a peak is Rhapsody's (see peaks()).
- `loud`: the loud seconds, from ffmpeg's EBU R128 loudness by second against the minute around it,
  measured on the sound: --sound, else the microphone DIR/project.json names, on the picture's clock.
- `audience`: where DIR/project.json's microphone is another file than the picture, the picture's
  own sound is the room. The turns where the room is loud and the microphone is not (laughter,
  applause, a question) are signals.py's audience turns, read from DIR/signals.json, which
  cutroom/signals.py writes there where none exists.
- `clip`: a stream's own clips, --clips FILE: one a line as START or START-END, the most viewed first.
- `chat`: the speed of chat, --chat FILE: one message time a line. Chat answers what it saw a few
  seconds late, so a burst's mark sits just after its moment.

Times are seconds (1512.5) or minutes and seconds (25:12, 0:25:12.5). Each mark has its kind, its
span (`from`, `to`), its strength and what was measured. A loud mark also has its `peak`: the start
of its loudest second, the one its `lu` measures, in picture time like `from` and `to`. A run of loud
seconds can start seconds before its loudest, so a stream's punch-in at the reaction lands on the
peak (cutroom/pace.py). Strength runs from 0 to 1 inside each kind: 1 is that kind's strongest mark
in the recording.

  python -m cutroom.marks score CANDIDATES.json REPLAY WORDS.json [--top 5]

scores a selection against the replay graph by Rhapsody's measure (see landed()).
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
PY = ROOT / ".venv" / "bin" / "python"
KINDS = ["replay", "clip", "chat", "audience", "loud"]  # viewers' own actions first, then the room, then the sound

# The replay graph's peaks, as Rhapsody defines its highlights (arXiv 2505.19429): the graph's first value
# is set equal to the second, which corrects the bias of its start; a peak is a segment whose value is above
# 0.5 (Rhapsody's tau); at most 20 count (its K), here the highest. The graph's own scale puts its most
# replayed segment at 1.
PEAK_ABOVE = 0.5
PEAKS_MOST = 20

# The loud seconds. A second's loudness is the mean energy of ffmpeg's momentary loudness (400 ms, every
# 100 ms) inside it. Against the minute around it, a second sits above the louder of the median seconds of
# the half minute before it and the half minute after it, so the start of speech after a silence is not
# loud. The loud seconds are the LOUD_SHARE of a recording's seconds that sit furthest above their minute,
# and LOUD_FLOOR or more above it. A share and not a fixed step, since recordings differ: the stream's
# screams sit 20 to 30 LU above their minute, while a mastered podcast holds its hour within about 6 LU and
# no second of it sits 5 LU above its minute. A mark is a run of loud seconds with at most LOUD_JOIN quieter
# seconds inside it. Set on a game stream, a recorded lecture and a podcast.
LOUD_SHARE = 0.01
LOUD_FLOOR = 3      # LU
LOUD_HALF = 30      # s each side
LOUD_JOIN = 2       # s

# The speed of chat: the messages in each CHAT_WINDOW seconds against the median of the five minutes
# around them. A burst runs at least CHAT_TIMES as fast and holds at least CHAT_MIN messages. Starting
# values: no chat log has been measured yet.
CHAT_WINDOW = 10
CHAT_AROUND = 150   # s each side
CHAT_TIMES = 2
CHAT_MIN = 5

# How a selection is scored against the replay graph: the share of its TOP_PICKS first picks that land
# on a peak (landed()).
TOP_PICKS = 5

SENTENCE_PAUSE = 1.5  # s: transcribe.py ends a sentence at a pause longer than this, as at a full stop


class MarksError(Exception):
    """A wrong call: a file that is missing or cannot be read."""


# ---------------------------------------------------------------- reading

def seconds(text):
    """A time as seconds: 1512.5, 25:12 or 0:25:12.5."""
    parts = text.strip().split(":")
    try:
        if len(parts) > 3:
            raise ValueError
        return sum(float(p) * 60 ** k for k, p in enumerate(reversed(parts)))
    except ValueError:
        raise MarksError(f"`{text.strip()}` is not a time: write it as 1512.5, 25:12 or 0:25:12.5") from None


def clock(t):
    """h:mm:ss, as a person reads a time in a recording."""
    t = int(round(t))
    return f"{t // 3600}:{t // 60 % 60:02d}:{t % 60:02d}"


def stamp(t):
    """h:mm:ss.s, as transcribe.py writes a sentence's start."""
    h, r = divmod(t, 3600)
    m, s = divmod(r, 60)
    return f"{int(h)}:{int(m):02d}:{s:04.1f}"


def lines_of(path):
    """The lines of a text file that hold something, without the ones that start with #."""
    try:
        text = Path(path).read_text()
    except OSError as e:
        raise MarksError(f"cannot read {path}: {e.strerror}") from None
    return [line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith("#")]


def read_json(path):
    try:
        return json.loads(Path(path).read_text())
    except OSError as e:
        raise MarksError(f"cannot read {path}: {e.strerror}") from None
    except ValueError as e:
        raise MarksError(f"{path} is not JSON: {e}") from None


def sentences(words):
    """The transcript's sentences as transcribe.py writes them: a sentence ends at a word that ends
    one (`eos`) or before a pause longer than SENTENCE_PAUSE."""
    out, cur = [], []
    for w in words:
        cur.append(w)
        if w.get("eos") or w.get("pause", 0) > SENTENCE_PAUSE:
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return out


def line_of(sentence):
    """A sentence as one line of transcript.txt: [h:mm:ss.s #first word] the words, ? after a doubtful one."""
    return f"[{stamp(sentence[0]['s'])} #{sentence[0]['i']}] " + " ".join(w["w"] + ("?" if w.get("?") else "") for w in sentence)


# ---------------------------------------------------------------- the replay graph

def replay_graph(path):
    """The "most replayed" graph as [{start_time, end_time, value}]: from a yt-dlp .info.json (its
    `heatmap`) or from a heatmap.json, which is that list alone."""
    data = read_json(path)
    graph = data.get("heatmap") if isinstance(data, dict) else data
    if not graph:
        raise MarksError(f"{path} holds no replay graph: YouTube shows one only once a video has enough views")
    return graph


def corrected(graph):
    """The graph's values with the first set equal to the second."""
    values = [float(g["value"]) for g in graph]
    return values[1:2] + values[1:] if len(values) > 1 else values


def peaks(graph):
    """Rhapsody's highlights: the indices of the graph's peak segments, in time order. The first value is set
    equal to the second; a peak is above PEAK_ABOVE; at most the PEAKS_MOST highest count."""
    values = corrected(graph)
    above = [i for i, v in enumerate(values) if v > PEAK_ABOVE]
    return sorted(sorted(above, key=lambda i: -values[i])[:PEAKS_MOST])


def replay_marks(graph):
    """A mark for each run of neighbouring peak segments, its strength the graph's own value."""
    values = corrected(graph)
    runs = []
    for i in peaks(graph):
        if runs and i == runs[-1][-1] + 1:
            runs[-1].append(i)
        else:
            runs.append([i])
    return [{"kind": "replay", "from": float(graph[r[0]]["start_time"]), "to": float(graph[r[-1]]["end_time"]),
             "value": round(max(values[i] for i in r), 3), "segments": len(r)} for r in runs]


# ---------------------------------------------------------------- the loud seconds

def loudness(path, stream=None):
    """ffmpeg's momentary loudness (EBU R128, 400 ms) every 100 ms of the file: (times, LUFS)."""
    log = subprocess.run(["ffmpeg", "-nostats", "-hide_banner", "-v", "verbose", "-i", str(path),
                          "-map", f"0:a:{stream or 0}", "-af", "ebur128=framelog=verbose", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    found = re.findall(r"\bt: *([\d.]+) +TARGET:\S+ LUFS +M: *(-?[\d.]+)", log)
    if not found:
        raise MarksError(f"ffmpeg measured no sound in {path}")
    t, m = np.array(found, float).T
    return t, m


def by_second(t, m):
    """The loudness of each second of the file: the mean energy of the momentary values inside it."""
    sec = np.floor(t - 1e-6).astype(int)
    out = np.full(int(sec.max()) + 1, -120.0)
    for s in np.unique(sec):
        out[s] = 10 * np.log10(np.mean(10 ** (m[sec == s] / 10)))
    return out


def loud_seconds(level):
    """How far each second sits above the louder of the median seconds of the half minute before it and the
    half minute after it, in LU."""
    above = np.zeros(len(level))
    for s in range(len(level)):
        sides = [x for x in (level[max(0, s - LOUD_HALF):s], level[s + 1:s + 1 + LOUD_HALF]) if len(x)]
        above[s] = level[s] - max(float(np.median(x)) for x in sides) if sides else 0.0
    return above


def loud_marks(level, to_picture=lambda a: a):
    """(a mark for each run of loud seconds, the LU a loud second sits above its minute at least);
    `to_picture` turns the file's seconds into picture time. Each mark's `peak` is the start of the
    second of its run that sits furthest above its minute."""
    above = loud_seconds(level)
    least = max(float(np.percentile(above, 100 * (1 - LOUD_SHARE))), LOUD_FLOOR)
    runs = []
    for s in np.flatnonzero(above >= least):
        if runs and s - runs[-1][-1] <= LOUD_JOIN + 1:
            runs[-1].append(int(s))
        else:
            runs.append([int(s)])
    out = []
    for r in runs:
        a, b = to_picture(r[0]), to_picture(r[-1] + 1)
        peak = r[0] + int(np.argmax(above[r[0]:r[-1] + 1]))
        if b > 0:
            out.append({"kind": "loud", "from": round(max(float(a), 0.0), 2), "to": round(float(b), 2),
                        "peak": round(max(float(to_picture(peak)), 0.0), 2), "lu": round(float(above[peak]), 1)})
    return out, round(least, 1)


# ---------------------------------------------------------------- the room, the clips and the chat

def audience_marks(signals):
    """A mark for each of signals.py's audience turns: the room loud while the speaker's microphone is not."""
    return [{"kind": "audience", "from": float(t["a"]), "to": float(t["b"]), "seconds": round(t["b"] - t["a"], 2)}
            for t in signals.get("audience", [])]


def clip_marks(lines):
    """A mark for each of a stream's clips, given most viewed first: START or START-END."""
    out = []
    for rank, line in enumerate(lines, 1):
        a, _, b = line.partition("-")
        start = seconds(a)
        out.append({"kind": "clip", "from": start, "to": seconds(b) if b.strip() else start, "rank": rank})
    return out


def chat_marks(times):
    """A mark for each burst of chat: a run of windows that hold at least CHAT_TIMES the messages of the
    median window of the five minutes around them and at least CHAT_MIN."""
    if not times:
        return []
    times = np.sort(np.array(times, float))
    starts = np.arange(0, int(times[-1]) + 1)
    rate = np.searchsorted(times, starts + CHAT_WINDOW) - np.searchsorted(times, starts)
    out, run = [], None
    for s in starts:
        usual = max(float(np.median(rate[max(0, s - CHAT_AROUND):s + CHAT_AROUND + 1])), 1.0)
        burst = rate[s] >= CHAT_MIN and rate[s] >= CHAT_TIMES * usual
        if burst:
            times_usual = rate[s] / usual
            if run and s <= run["last"] + 1:
                run.update(last=int(s), messages=max(run["messages"], int(rate[s])), times=max(run["times"], times_usual))
            else:
                run = {"first": int(s), "last": int(s), "messages": int(rate[s]), "times": times_usual}
                out.append(run)
    return [{"kind": "chat", "from": float(r["first"]), "to": float(r["last"] + CHAT_WINDOW),
             "messages": r["messages"], "times": round(r["times"], 1)} for r in out]


# ---------------------------------------------------------------- strength and the marked transcript

MEASURE = {"replay": "value", "loud": "lu", "audience": "seconds", "chat": "times"}


def strengthen(marks):
    """Each mark's strength from 0 to 1 inside its kind: its measure over the kind's strongest. A stream's clips
    go by their rank in views: the first 1, the last 1/n."""
    for kind in KINDS:
        these = [m for m in marks if m["kind"] == kind]
        if kind == "clip":
            for m in these:
                m["strength"] = round((len(these) - m["rank"] + 1) / len(these), 2)
        elif these:
            top = max(m[MEASURE[kind]] for m in these)
            for m in these:
                m["strength"] = round(m[MEASURE[kind]] / top, 2)
    return marks


def what(m):
    """A mark as the reader sees it beside its sentence."""
    span = clock(m["from"]) if m["to"] - m["from"] < 1 else f"{clock(m['from'])} to {clock(m['to'])}"
    if m["kind"] == "replay":
        measured = f"the graph at {m['value']:.2f}"
    elif m["kind"] == "loud":
        measured = f"+{m['lu']:.1f} LU"
    elif m["kind"] == "audience":
        measured = f"{m['seconds']:.1f} s"
    elif m["kind"] == "clip":
        measured = f"clip {m['rank']} by views"
    else:
        measured = f"{m['messages']} messages in {CHAT_WINDOW} s, {m['times']:.1f} times the usual"
    return f"{m['kind']} {m['strength']:.2f} ({measured}, {span})"


LEGEND = {
    "replay": "replay: YouTube's \"most replayed\" graph of the published version; a mark is a run of segments above "
              f"{PEAK_ABOVE} of the most replayed one.",
    "loud": f"loud: the {LOUD_SHARE * 100:g} percent of seconds that sit furthest above both the half minute before "
            f"them and the half minute after, {LOUD_FLOOR} LU or more.",
    "audience": "audience: the room is loud while the speaker's microphone is not: laughter, applause or a question.",
    "clip": "clip: one of the stream's own clips; the most viewed is 1.00.",
    "chat": f"chat: the chat runs at least {CHAT_TIMES} times as fast as in the five minutes around it.",
}


def marked(words, marks, title, strongest=10):
    """transcript.marked.txt: a short key, the strongest marks, then the transcript with each mark at the end of
    the sentence it falls in: the last sentence that starts before the end of the mark's first second."""
    sents = sentences(words)
    starts = [s[0]["s"] for s in sents]
    beside = {}
    for m in marks:
        k = max(int(np.searchsorted(starts, m["from"] + 1)) - 1, 0)
        m["word"] = sents[k][0]["i"]
        beside.setdefault(k, []).append(m)
    kinds = [k for k in KINDS if any(m["kind"] == k for m in marks)]
    head = [f"# Marks beside the transcript of {title}. Each sits at the end of the sentence it falls in, as",
            "#   << kind strength (what was measured, when)",
            "# Marks are measured in whole seconds, so a sentence that starts inside a mark's first second takes it.",
            "# A mark that falls in a pause sits after the sentence before the pause.",
            *[f"# {LEGEND[k]}" for k in kinds],
            "# Strength runs from 0 to 1 inside each kind: 1.00 is that kind's strongest mark in this recording."]
    if not marks:
        head.append("# No source found a mark.")
    ranked = sorted(marks, key=lambda m: (-m["strength"], KINDS.index(m["kind"]), m["from"]))[:strongest]
    if ranked:
        head += ["#", f"# The {len(ranked)} strongest:"]
        head += [f"#   {n}. {what(m)} at #{m['word']}" for n, m in enumerate(ranked, 1)]
    body = [line_of(s) + "".join(f"  << {what(m)}" for m in sorted(beside.get(k, []), key=lambda m: m["from"]))
            for k, s in enumerate(sents)]
    return "\n".join(head + [""] + body) + "\n"


# ---------------------------------------------------------------- scoring a selection

def landed(candidates, graph, words, top=TOP_PICKS):
    """Rhapsody's measure for a selection: the share of its `top` first picks that land on a replay peak.

    A pick lands on a peak when its middle falls inside a peak segment (peaks()). Its middle is halfway
    between the start of its lowest word and the end of its highest word in its `edit`, so each pick names
    one segment of the graph, as a prediction does in Rhapsody. Picks are taken in the order given, best
    first; a selection with fewer than `top` picks counts the missing ones as misses. `chance` is the share
    a pick placed at random in time would score: the share of the graph's segments that are peaks."""
    at = {w["i"]: w for w in words}
    hits, out = peaks(graph), []
    for rank, c in enumerate(candidates[:top], 1):
        idx = [i for part in c["edit"] for i in part["words"]]
        middle = (at[min(idx)]["s"] + at[max(idx)]["e"]) / 2
        seg = next((k for k, g in enumerate(graph) if g["start_time"] <= middle < g["end_time"]), len(graph) - 1)
        out.append({"rank": rank, "id": c.get("id"), "middle": round(middle, 2), "segment": seg, "peak": seg in hits})
    n = sum(p["peak"] for p in out)
    return {"top": top, "hits": n, "share": round(n / top, 3), "peaks": len(hits), "segments": len(graph),
            "chance": round(len(hits) / len(graph), 3), "picks": out}


# ---------------------------------------------------------------- the call

def parse(argv):
    ap = argparse.ArgumentParser(prog="cutroom marks", description="Write DIR/marks.json and DIR/transcript.marked.txt: "
                                 "the replay graph, the loud seconds, the room, a stream's clips and the chat, each "
                                 "where it exists, beside the transcript.")
    ap.add_argument("dir", metavar="DIR", help="the job's folder, with the transcript and project.json")
    ap.add_argument("--sound", help="the recording whose loud seconds are marked; else project.json's microphone")
    ap.add_argument("--words", help="the transcript (a words.json); else the one in DIR")
    ap.add_argument("--replay", help="a yt-dlp .info.json or a heatmap.json; else DIR/heatmap.json")
    ap.add_argument("--clips", help="a stream's own clips: one a line as START or START-END, the most viewed first")
    ap.add_argument("--chat", help="the chat: one message time a line")
    args = ap.parse_args(argv)
    args.dir = Path(args.dir).expanduser()
    if not args.dir.is_dir():
        raise MarksError(f"{args.dir} is not a folder")
    for name in ("sound", "words", "replay", "clips", "chat"):
        if getattr(args, name) and not Path(getattr(args, name)).expanduser().is_file():
            raise MarksError(f"--{name} {getattr(args, name)} is not a file")
    if not args.words:
        found = sorted(args.dir.glob("*.words.json"))
        if len(found) != 1:
            raise MarksError(f"{args.dir} holds {len(found)} transcripts (*.words.json): " + (
                "name one with --words" if found else "make one with `cutroom words` first, or name it with --words"))
        args.words = found[0]
    return args


def sound_of(args, project):
    """(path, stream, file time to picture time) of the sound whose loud seconds are marked, or None."""
    if args.sound:
        return Path(args.sound).expanduser(), None, lambda a: a
    if not project:
        return None
    a = project["audio"]
    off, drift, ref = float(a.get("offset", 0.0)), float(a.get("drift", 0.0)), float(a.get("ref", 0.0))
    # audio time = picture time + offset + drift * (picture time - ref), as cutroom's AudioSrc reads it
    return Path(a["path"]), a.get("stream"), lambda t: (t - off + drift * ref) / (1 + drift)


def collect(args, project):
    """(marks, what each source did, the files written besides the two outputs)."""
    marks, said, wrote = [], {}, []
    replay = Path(args.replay).expanduser() if args.replay else args.dir / "heatmap.json"
    if replay.is_file():
        graph = replay_graph(replay)
        found = replay_marks(graph)
        marks += found
        said["replay"] = {"read": str(replay), "segments": len(graph), "peaks": len(peaks(graph)), "marks": len(found)}
    else:
        said["replay"] = {"skipped": "no replay graph: --replay, or DIR/heatmap.json from `cutroom ingest --youtube`"}

    sound = sound_of(args, project)
    if sound:
        path, stream, to_picture = sound
        level = by_second(*loudness(path, stream))
        found, least = loud_marks(level, to_picture)
        marks += found
        said["loud"] = {"read": str(path), "seconds": len(level), "least": least, "marks": len(found)}
    else:
        said["loud"] = {"skipped": "no sound: --sound, or DIR/project.json from `cutroom ingest`"}

    room = project and Path(project["audio"]["path"]).resolve() != Path(project["primary"]).resolve()
    if room and not args.sound:
        signals = args.dir / "signals.json"
        if not signals.is_file():
            run = subprocess.run([str(PY), "-P", "-m", "cutroom.signals", str(args.dir / "project.json"),
                                  "--out", str(signals)], capture_output=True, text=True)
            if run.returncode:
                raise MarksError(f"signals.py failed on {args.dir / 'project.json'}: {run.stderr.strip()[-400:]}")
            wrote.append(signals)
        found = audience_marks(read_json(signals))
        marks += found
        said["audience"] = {"read": str(signals), "marks": len(found)}
    elif args.sound:
        said["audience"] = {"skipped": "--sound names the sound, so no room beside it is known"}
    else:
        said["audience"] = {"skipped": "the microphone is the picture's own sound, so no room microphone is beside it"
                                       if project else "no DIR/project.json"}

    if args.clips:
        found = clip_marks(lines_of(args.clips))
        marks += found
        said["clip"] = {"read": str(args.clips), "marks": len(found)}
    else:
        said["clip"] = {"skipped": "no --clips"}

    if args.chat:
        found = chat_marks([seconds(line) for line in lines_of(args.chat)])
        marks += found
        said["chat"] = {"read": str(args.chat), "marks": len(found)}
    else:
        said["chat"] = {"skipped": "no --chat"}
    return marks, said, wrote


def run(argv, as_json):
    from cutroom.cli import emit, fail, tail

    try:
        args = parse(argv)
        words = read_json(args.words)
        project = read_json(args.dir / "project.json") if (args.dir / "project.json").is_file() else None
        marks, said, wrote = collect(args, project)
    except MarksError as e:
        return fail("marks", 2, str(e), as_json)
    marks = sorted(strengthen(marks), key=lambda m: (m["from"], KINDS.index(m["kind"])))
    text = marked(words["words"], marks, Path(words.get("source") or args.words).name)
    data = {"words": str(Path(args.words).resolve()), "sources": said,
            "rules": {"replay": f"Rhapsody's peaks: the first value set to the second, segments above {PEAK_ABOVE}, "
                                f"at most the {PEAKS_MOST} highest",
                      "loud": f"the {LOUD_SHARE * 100:g} percent of seconds furthest above the louder median of the "
                              f"{LOUD_HALF} s before and after, {LOUD_FLOOR} LU or more; runs joined across {LOUD_JOIN} s",
                      "chat": f"{CHAT_MIN} messages or more in {CHAT_WINDOW} s, {CHAT_TIMES} times the median of the "
                              f"{2 * CHAT_AROUND} s around"},
            "marks": marks}
    out, page = args.dir / "marks.json", args.dir / "transcript.marked.txt"
    out.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    page.write_text(text)
    files = [*(f.resolve() for f in wrote), out.resolve(), page.resolve()]
    warnings = [] if marks else ["! no source found a mark"]
    if as_json:
        emit("marks", 0, files, warnings, sources=said, marks=len(marks))
        return 0
    for kind in KINDS:
        s = said[kind]
        print(f"{kind:9s} " + (f"not run: {s['skipped']}" if "skipped" in s else
                                f"{s['marks']} mark{'' if s['marks'] == 1 else 's'} from {Path(s['read']).name}"
                                + (f" ({s['peaks']} peak segments of {s['segments']})" if kind == "replay" else "")
                                + (f" (+{s['least']} LU or more over their minute)" if kind == "loud" else "")))
    tail([str(f) for f in files], warnings)
    return 0


def main(argv):
    ap = argparse.ArgumentParser(prog="python -m cutroom.marks score", description="Score a selection against a replay "
                                 "graph: the share of its first picks whose middle lands on a peak (Rhapsody's measure).")
    ap.add_argument("candidates", help="candidates.json, best first, each with its `edit` as word ranges")
    ap.add_argument("replay", help="a yt-dlp .info.json or a heatmap.json")
    ap.add_argument("words", help="the transcript the word indices refer to")
    ap.add_argument("--top", type=int, default=TOP_PICKS, help=f"how many first picks count (default {TOP_PICKS})")
    args = ap.parse_args(argv)
    try:
        result = landed(read_json(args.candidates), replay_graph(args.replay), read_json(args.words)["words"], args.top)
    except MarksError as e:
        print(e, file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    if sys.argv[1:2] != ["score"]:
        sys.exit("usage: python -m cutroom.marks score CANDIDATES.json REPLAY WORDS.json [--top 5]; "
                 "the marks themselves are `cutroom marks DIR`")
    sys.exit(main(sys.argv[2:]))
