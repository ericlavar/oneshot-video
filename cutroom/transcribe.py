#!/usr/bin/env python3
"""Local, offline, word-level transcription from two models that check each other.

Whisper large-v3-turbo (whisper.cpp on Metal) gives the words: it is the better
listener in a reverberant room and takes a vocabulary prompt (names, products).
Parakeet TDT 0.6B v3 (ONNX on CPU) gives the timing: its token timestamps sit on
the actual onsets, where Whisper's run 0.1 to 0.3 s late. The two word streams are
aligned; matched words take Parakeet's times, unmatched Whisper words are spread
over the matching gap. Words the models disagree on are marked `"?": true`; those
are the ones to proofread. Fillers only Parakeet heard ("uh", "um") are kept in
`fillers` so the editor can cut them.

The language is found from the recording by Whisper itself and written into words.json;
--lang (an ISO code such as en or hr) sets it instead. Parakeet hears the 25 European languages
of its v3 model without being told which.

  transcribe.py SOURCE --out DIR/transcript [--from S --to S] [--lang hr]
                [--context "A conference talk on AI agents. It mentions Sam Altman and Anthropic."]
                [--fix "Entropic=Anthropic"] [--fix "Yann LeCoult=Yann LeCun"]

Outputs <out>.words.json and <out>.transcript.txt (one sentence per line:
[h:mm:ss.s #wordindex] text, with ? after doubtful words).

  transcribe.py DIR --out DIR/transcript [--context ...] [--fix ...] [--lang hr]

DIR (or DIR/project.json) is a project of takes that `cutroom ingest --takes` laid end to end
(cutroom/takes.py). Each take is transcribed on its own with the language heard in it and kept in
DIR/transcripts/ under the hash of its content and of the call, so a take is transcribed once however
often the project is. The transcript then lays the takes' words end to end on the project's clock:
each word's times are the take's plus its `at` and each word names its `file`. words.json lists the
takes with their stretch of the clock, their language and their first and last word (`takes`); its
`language` is the one most of the words are in. transcript.txt starts each take with a line that names it.
"""
import argparse, difflib, hashlib, json, os, re, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parent.parent
MODELS = ROOT / "models"
WHISPER_MODEL = MODELS / "ggml-large-v3-turbo-q8_0.bin"
WHISPER_VAD = MODELS / "ggml-silero-v5.1.2.bin"
# Parakeet and its voice detector: $CR/models (where cutroom setup puts them) first, then the
# Handy app's download, then onnx_asr's own fetch into the user's Hugging Face cache.
PARAKEET = MODELS / "parakeet-tdt-0.6b-v3-int8"
HANDY = Path.home() / "Library/Application Support/com.pais.handy/models/parakeet-tdt-0.6b-v3-int8"
SILERO_ONNX = MODELS / "silero-vad-onnx"
FRAME = 0.08  # Parakeet encoder frame
FILLERS = {"uh", "um", "uhm", "erm", "er", "ah", "hmm", "mm", "mhm"}
ASR = "whisper-large-v3-turbo text + parakeet-tdt-0.6b-v3 timing"


def fmt(t):
    h, r = divmod(t, 3600)
    m, s = divmod(r, 60)
    return f"{int(h)}:{int(m):02d}:{s:04.1f}"


def norm(w):
    return re.sub(r"[^a-z0-9']", "", w.lower().replace("’", "'"))


# ---------------------------------------------------------------- whisper

def run_whisper(wav, prompt, lang="auto", threads=8):
    """Whisper's words with their probabilities, and the language it heard (or was given)."""
    out = wav + ".whisper"
    cmd = ["whisper-cli", "-m", str(WHISPER_MODEL), "-f", wav, "-l", lang, "-t", str(threads), "-nfa",
           "--dtw", "large.v3.turbo", "-ojf", "-of", out, "-np"]
    if WHISPER_VAD.exists():
        cmd += ["--vad", "-vm", str(WHISPER_VAD), "-vsd", "300", "-vp", "200"]
    if prompt:
        cmd += ["--prompt", prompt]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    data = json.loads(Path(out + ".json").read_text())
    words = []
    for seg in data["transcription"]:
        for tok in seg["tokens"]:
            txt = tok["text"]
            if txt.startswith("[_") or txt.startswith("<|"):
                continue
            t = tok.get("t_dtw", -1)
            t = t / 100 if t is not None and t >= 0 else tok["offsets"]["from"] / 1000
            if txt.startswith(" ") or not words:
                words.append({"w": txt.strip(), "s": t, "p": [tok.get("p", 1.0)]})
            else:
                words[-1]["w"] += txt
                words[-1]["p"].append(tok.get("p", 1.0))
    for w in words:
        w["p"] = round(float(min(w["p"])), 3)
    return [w for w in words if w["w"]], data.get("result", {}).get("language", lang)


# ---------------------------------------------------------------- parakeet

_PK = {}


def _parakeet(vad):
    import onnx_asr

    if vad not in _PK:
        model_dir = os.environ.get("CUTROOM_ASR_MODEL") or next((str(p) for p in (PARAKEET, HANDY) if p.exists()), None)
        asr = onnx_asr.load_model("nemo-parakeet-tdt-0.6b-v3", model_dir, quantization="int8",
                                  providers=["CPUExecutionProvider"])
        vad_dir = str(SILERO_ONNX) if SILERO_ONNX.exists() else None
        _PK[vad] = (asr.with_vad(onnx_asr.load_vad("silero", vad_dir)) if vad else asr).with_timestamps()
    return _PK[vad]


def _pk_words(r, off, punct_ends=False):
    start = getattr(r, "start", 0.0) or 0.0
    end = getattr(r, "end", None)
    seg = []
    for tok, ts in zip(r.tokens, r.timestamps):
        t = off + start + ts
        if tok.startswith(" ") or not seg:
            seg.append({"w": tok.strip(), "s": t, "last": t})
        else:
            seg[-1]["w"] += tok
            # A token with no letter or digit is the word's punctuation, which Parakeet emits after the word's last
            # letter, seconds after where a scream follows the word: it adds its text and leaves the word's end on its
            # last letter. With `punct_ends` it moves the end too, as a plan that names no profile is re-timed.
            if punct_ends or any(c.isalnum() for c in tok):
                seg[-1]["last"] = t
    seg_end = off + end if end is not None else (t + 3 * FRAME if seg else off)
    for j, w in enumerate(seg):
        nxt = seg[j + 1]["s"] if j + 1 < len(seg) else seg_end
        e = max(w.pop("last") + 2 * FRAME, w["s"] + FRAME)
        if nxt - e < 0.12 or e > nxt:
            e = nxt
        w["e"] = min(e, seg_end + 0.05)
    return [w for w in seg if w["w"]]


def run_parakeet(wav, chunk_s=600):
    rec = _parakeet(vad=True)
    audio, sr = sf.read(wav, dtype="float32")
    words = []
    tmp = wav + ".chunk.wav"
    step = int(chunk_s * sr)
    for i in range(0, len(audio), step):
        sf.write(tmp, audio[i:i + step], sr)
        for r in rec.recognize(tmp):
            words.extend(_pk_words(r, i / sr))
    return words


def realign(words, wav):
    """Re-time every run of words Parakeet's long pass did not confirm by running
    Parakeet (no VAD) on just that stretch of audio. The long pass sometimes drops a
    region; interpolated times there can be a second off, which ruins a cut."""
    audio, sr = sf.read(wav, dtype="float32")
    rec = _parakeet(vad=False)
    tmp = wav + ".win.wav"
    n = len(words)
    k = 0
    fixed = 0
    while k < n:
        if words[k]["src"] == "both":
            k += 1
            continue
        j = k
        while j + 1 < n and words[j + 1]["src"] != "both":
            j += 1
        # Give Parakeet about 1.5 s of confirmed speech on each side to hear in context.
        c0, c1 = k, j
        while c0 > 0 and words[k]["s"] - words[c0 - 1]["s"] < 1.5:
            c0 -= 1
        while c1 + 1 < n and words[c1 + 1]["e"] - words[j]["e"] < 1.5:
            c1 += 1
        lo = words[c0]["s"] - 0.15
        hi = words[c1]["e"] + 0.15
        if 0 < hi - lo < 30:
            sf.write(tmp, audio[int(max(lo, 0) * sr):int(hi * sr)], sr)
            pk = _pk_words(rec.recognize(tmp), max(lo, 0))
            ctx = list(range(c0, c1 + 1))
            a = [norm(words[i]["w"]) for i in ctx]
            b = [norm(w["w"]) for w in pk]
            sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
            for tag, i1, i2, j1, j2 in sm.get_opcodes():
                if tag == "equal":
                    for d in range(i2 - i1):
                        wi = ctx[i1 + d]
                        if words[wi]["src"] != "both":
                            words[wi]["s"], words[wi]["e"] = pk[j1 + d]["s"], pk[j1 + d]["e"]
                            words[wi]["src"] = "realigned"
                            words[wi]["?"] = False
                            fixed += 1
                elif tag == "replace" and j2 > j1:
                    s0, e0 = pk[j1]["s"], pk[j2 - 1]["e"]
                    idx = [ctx[i] for i in range(i1, i2) if words[ctx[i]]["src"] != "both"]
                    if idx:
                        lens = np.array([max(len(words[i]["w"]), 2) for i in idx], float)
                        edges = s0 + (e0 - s0) * np.concatenate([[0], np.cumsum(lens) / lens.sum()])
                        for d, wi in enumerate(idx):
                            words[wi]["s"], words[wi]["e"] = float(edges[d]), float(edges[d + 1])
                            words[wi]["src"] = "realigned~"
                            fixed += 1
        k = j + 1
    for i in range(1, n):
        if words[i]["s"] < words[i - 1]["s"]:
            words[i]["s"] = words[i - 1]["s"]
        if words[i - 1]["e"] > words[i]["s"]:
            words[i - 1]["e"] = words[i]["s"]
        if words[i]["e"] <= words[i]["s"]:
            words[i]["e"] = words[i]["s"] + 0.05
    return fixed


# ---------------------------------------------------------------- merge

def merge(wh, pk):
    a = [norm(w["w"]) for w in wh]
    b = [norm(w["w"]) for w in pk]
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    out = [None] * len(wh)
    used_pk = set()
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                p = pk[j1 + k]
                out[i1 + k] = {"w": wh[i1 + k]["w"], "s": p["s"], "e": p["e"], "src": "both"}
                used_pk.add(j1 + k)
        elif tag in ("replace", "delete"):  # delete = words only Whisper heard
            n = i2 - i1
            if n == 0:
                continue
            if tag == "replace" and j2 > j1:
                s, e = pk[j1]["s"], pk[j2 - 1]["e"]
                used_pk.update(range(j1, j2))
                src = "whisper"
            else:
                s, e = wh[i1]["s"], (wh[i2]["s"] if i2 < len(wh) else wh[i2 - 1]["s"] + 0.4)
                src = "whisper-only"
            lens = np.array([max(len(wh[k]["w"]), 2) for k in range(i1, i2)], float)
            edges = s + (e - s) * np.concatenate([[0], np.cumsum(lens) / lens.sum()])
            for k in range(n):
                out[i1 + k] = {"w": wh[i1 + k]["w"], "s": float(edges[k]), "e": float(edges[k + 1]), "src": src}
    fillers = [{"w": pk[j]["w"], "s": round(pk[j]["s"], 3), "e": round(pk[j]["e"], 3)}
               for j in range(len(pk)) if j not in used_pk and norm(pk[j]["w"]) in FILLERS]
    # Whisper-only words right after a gap where Parakeet heard nothing are the
    # classic hallucination (text in silence); keep them but mark them.
    for k, w in enumerate(out):
        w["?"] = w["src"] == "whisper-only" or (w["src"] != "both" and wh[k]["p"] < 0.5)
    # Monotonic and non-overlapping.
    for k in range(1, len(out)):
        if out[k]["s"] < out[k - 1]["s"]:
            out[k]["s"] = out[k - 1]["s"]
        if out[k - 1]["e"] > out[k]["s"]:
            out[k - 1]["e"] = out[k]["s"]
        if out[k]["e"] <= out[k]["s"]:
            out[k]["e"] = out[k]["s"] + 0.05
    return out, fillers


def apply_fixes(words, fixes):
    table = dict(f.split("=", 1) for f in fixes)
    multi = {k: v for k, v in table.items() if " " in k}
    for w in words:
        core = re.sub(r"^[\"'(\[]+|[\"')\].,!?;:]+$", "", w["w"])
        if core in table:
            w["w"] = w["w"].replace(core, table[core])
    for k, v in multi.items():  # phrase fixes: "Yann LeCoult=Yann LeCun"
        ks, vs = k.split(), v.split()
        for i in range(len(words) - len(ks) + 1):
            if [re.sub(r"[.,!?;:]$", "", words[i + j]["w"]) for j in range(len(ks))] == ks:
                tail = re.search(r"[.,!?;:]$", words[i + len(ks) - 1]["w"])
                for j in range(len(ks)):
                    words[i + j]["w"] = vs[j] if j < len(vs) else ""
                if tail:
                    words[i + len(ks) - 1]["w"] += tail.group(0)
    return [w for w in words if w["w"]]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("source")
    ap.add_argument("--out", required=True)
    ap.add_argument("--from", dest="a", type=float)
    ap.add_argument("--to", dest="b", type=float)
    ap.add_argument("--context", default="", help='one or two plain sentences naming the talk, people and terms, '
                    'e.g. "A conference talk on AI agents. It mentions Sam Altman, Dario Amodei and Anthropic."')
    ap.add_argument("--fix", action="append", default=[], help='"wrong=Right" (word or phrase), repeatable')
    ap.add_argument("--lang", default="auto", help="the language as an ISO code (en, hr, de ...); "
                    "by default Whisper finds it from the recording")
    ap.add_argument("--whisper-only", action="store_true")
    ap.add_argument("--stream", type=int, help="audio stream index in SOURCE (the microphone track)")
    ap.add_argument("--offset", type=float, default=0.0,
                    help="SOURCE is a separate recording: its time = picture time + offset (from ingest.py); "
                         "words are written in picture time")
    args = ap.parse_args()
    project = Path(args.source) / "project.json" if Path(args.source).is_dir() else Path(args.source)
    if project.suffix == ".json":
        takes(project, args)
    else:
        transcribe(args.source, args.out, args)


def transcribe(source, out, args):
    """Transcribe one recording to <out>.words.json and <out>.transcript.txt; returns what words.json holds."""
    t0 = time.time()
    tmp = tempfile.mkdtemp(prefix="cutroom-asr-")
    wav = os.path.join(tmp, "audio.wav")
    cmd = ["ffmpeg", "-v", "error", "-y"]
    if args.a is not None or args.offset:
        cmd += ["-ss", str(max((args.a or 0) + args.offset, 0))]
    if args.b is not None:
        cmd += ["-t", str(args.b - (args.a or 0))]
    cmd += ["-i", source, *(["-map", f"0:a:{args.stream}"] if args.stream is not None else ["-vn"]),
            "-ac", "1", "-ar", "16000", wav]
    subprocess.run(cmd, check=True)
    base = max((args.a or 0.0) + args.offset, 0.0) - args.offset  # picture time of the first sample
    total = sf.info(wav).duration

    prompt = args.context.strip()
    with ThreadPoolExecutor(2) as ex:
        fw = ex.submit(run_whisper, wav, prompt, args.lang)
        fp = None if args.whisper_only else ex.submit(run_parakeet, wav)
        wh, lang = fw.result()
        print(f"  whisper: {len(wh)} words, language {lang} ({time.time() - t0:.0f}s)", file=sys.stderr)
        pk = fp.result() if fp else []
        if fp:
            print(f"  parakeet: {len(pk)} words ({time.time() - t0:.0f}s)", file=sys.stderr)

    if pk:
        words, fillers = merge(wh, pk)
        fixed = realign(words, wav)
        print(f"  realigned {fixed} words ({time.time() - t0:.0f}s)", file=sys.stderr)
    else:
        words, fillers = [{"w": w["w"], "s": w["s"], "e": w["s"] + 0.3, "src": "whisper", "?": w["p"] < 0.4}
                          for w in wh], []
        for k in range(len(words) - 1):
            words[k]["e"] = min(words[k]["e"], words[k + 1]["s"])
    words = apply_fixes(words, args.fix)

    for i, w in enumerate(words):
        w["s"] = round(w["s"] + base, 3)
        w["e"] = round(w["e"] + base, 3)
        w["i"] = i
        if re.search(r"[.!?][\"')\]]?$", w["w"]):
            w["eos"] = True
    for i, w in enumerate(words[:-1]):
        gap = words[i + 1]["s"] - w["e"]
        if gap >= 0.35:
            w["pause"] = round(gap, 2)
    for f in fillers:
        f["s"] += base
        f["e"] += base

    agree = sum(w["src"] == "both" for w in words) / max(len(words), 1)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    data = {"source": str(Path(source).resolve()), "from": base, "duration": round(total, 3), "language": lang,
            "asr": ASR, "agreement": round(agree, 3), "context": args.context, "words": words, "fillers": fillers}
    Path(f"{out}.words.json").write_text(json.dumps(data, ensure_ascii=False))
    lines = write_text(out, words)
    print(f"{len(words)} words in {lang}, {lines} sentences, {len(fillers)} fillers, models agree on {agree:.0%}; "
          f"{total / 60:.1f} min in {time.time() - t0:.0f}s -> {out}.words.json")
    return data


def write_text(out, words, takes=()):
    """<out>.transcript.txt: one sentence a line, [h:mm:ss.s #first word] and its words, with ? after a doubtful one;
    a project's takes each start with a line that names the take. Returns the number of sentences."""
    ends = {t["words"][1] for t in takes if t["words"]}
    lines, cur = [], []
    for w in words:
        cur.append(w)
        if w.get("eos") or w.get("pause", 0) > 1.5 or w["i"] in ends:
            lines.append(cur)
            cur = []
    if cur:
        lines.append(cur)
    heads = {t["words"][0]: f"[{fmt(t['at'])}] take {k + 1}: {Path(t['path']).name}, {t['duration']:.2f} s, {t['language']}"
             for k, t in enumerate(takes) if t["words"]}
    txt = []
    for l in lines:
        if l[0]["i"] in heads:
            txt.append(heads[l[0]["i"]])
        txt.append(f"[{fmt(l[0]['s'])} #{l[0]['i']}] " + " ".join(x["w"] + ("?" if x["?"] else "") for x in l))
    Path(f"{out}.transcript.txt").write_text("\n".join(txt) + "\n")
    return len(lines)


def takes(project, args):
    """A project of takes (cutroom/takes.py): each take transcribed once with the language heard in it and kept in
    the project's transcripts/ folder under the hash of its content and of the call; then one transcript whose words
    run end to end on the project's clock, each naming its `file`."""
    if args.a is not None or args.b is not None or args.stream is not None or args.offset:
        print("--from, --to, --stream and --offset read one recording; a project of takes is transcribed take by take",
              file=sys.stderr)
        raise SystemExit(2)
    if not project.is_file():
        print(f"{project} is missing: lay the takes on the project's clock first with `cutroom ingest TAKE ... "
              f"--project {project.parent} --takes`", file=sys.stderr)
        raise SystemExit(2)
    laid = json.loads(project.read_text()).get("takes")
    if not laid:
        print(f"{project} holds no takes: transcribe its recording, as `cutroom ingest` printed", file=sys.stderr)
        raise SystemExit(2)
    cache = project.parent / "transcripts"
    cache.mkdir(exist_ok=True)
    call = [args.lang, args.context, args.fix, args.whisper_only, WHISPER_MODEL.name, PARAKEET.name]
    words, fillers, entries = [], [], []
    for k, take in enumerate(laid):
        h = hashlib.sha256()
        with open(take["path"], "rb") as f:
            for block in iter(lambda: f.read(1 << 22), b""):
                h.update(block)
        key = hashlib.sha256(json.dumps([h.hexdigest(), call], ensure_ascii=False).encode()).hexdigest()[:16]
        kept = cache / f"{key}.words.json"
        name = Path(take["path"]).name
        if kept.is_file():
            data = json.loads(kept.read_text())
            print(f"take {k + 1} ({name}): {len(data['words'])} words in {data['language']}, kept from {kept.name}")
        else:
            print(f"take {k + 1} ({name}):")
            data = transcribe(take["path"], cache / key, args)
        at, end = float(take["at"]), float(take["duration"])
        first = len(words)
        for w in data["words"]:
            words.append({**w, "s": round(min(w["s"], end) + at, 3), "e": round(min(w["e"], end) + at, 3), "i": len(words),
                          "file": take["path"]})
        fillers += [{**f, "s": round(f["s"] + at, 3), "e": round(f["e"] + at, 3), "file": take["path"]} for f in data["fillers"]]
        entries.append({**take, "language": data["language"], "agreement": data["agreement"],
                        "words": [first, len(words) - 1] if len(words) > first else []})
    counts = {}
    for e in entries:
        counts[e["language"]] = counts.get(e["language"], 0) + (e["words"][1] - e["words"][0] + 1 if e["words"] else 0)
    lang = max(counts, key=counts.get)
    if len(counts) > 1:
        print("! the takes are in several languages: " + ", ".join(f"take {k + 1} in {e['language']}"
                                                                  for k, e in enumerate(entries))
              + f"; the transcript's language is {lang}, the language of most of its words")
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    agree = sum(e["agreement"] * (e["words"][1] - e["words"][0] + 1) for e in entries if e["words"]) / max(len(words), 1)
    total = laid[-1]["at"] + laid[-1]["duration"]
    Path(f"{out}.words.json").write_text(json.dumps({
        "source": str(project.resolve()), "from": 0.0, "duration": round(total, 3), "language": lang, "asr": ASR,
        "agreement": round(agree, 3), "context": args.context, "takes": entries, "words": words, "fillers": fillers},
        ensure_ascii=False))
    lines = write_text(out, words, entries)
    print(f"{len(words)} words in {lang}, {lines} sentences, {len(fillers)} fillers, from {len(laid)} takes laid end to "
          f"end over {total:.2f} s -> {out}.words.json")


if __name__ == "__main__":
    main()
