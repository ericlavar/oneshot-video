"""cutroom voice: a narration spoken line by line with the time of every word (DESIGN-2.md 6.3).

  cutroom voice DIR [--draft]
  cutroom voice find "<how it should sound>" [--language CODE] [--n 10]
  cutroom voice --from READ [--dir DIR] [--voice ID] [--out FILE]
  cutroom voice isolate FILE [--dir DIR] [--out FILE]

`cutroom voice DIR` speaks the script in DIR/plan.json. `voice.script` holds the lines, each {"id", "text"} with an
optional `pause`, the seconds of silence after it. Numbers are written as they should be said. `voice.names` says
how to say a name, {"as written": "as said"}, a name being one word of the script. The verb writes DIR/voice.wav
(48 kHz: the row's lead of silence, then each line followed by its pause), DIR/voice.words.json in the shape of a
transcript, with the voice that spoke, its model and the day, and DIR/voice.transcript.txt. The words are always the
script's words in the script's order; only their times come from the sound. A plan whose `spine` is `voice` reads
them in place of a recording's transcript (spine_words()). The verb marks the plan `voice.synthetic`, which a video's
row reads.

With ELEVENLABS_API_KEY (cutroom/keys.py) each line goes to ElevenLabs' text to speech with timestamps, which returns
the sound with the time of every character; the characters fold into the script's words. Each request carries the
request ids of the lines before it (request stitching) where the model allows it. The model is the first of the
profile's `voice` row that ElevenLabs' model list holds on the day. The voice is the plan's `voice.narrator.id`,
chosen with `cutroom voice find`; cutroom holds no voice id of its own. The MP3 at 192 kbps is brought to 48 kHz.
With --draft, or without the key, the Mac's `say` speaks every line and the transcriber cutroom already has
(cutroom/transcribe.py) times its words. Without the key the verb also prints the `hydra key` line and ends with
exit code 3.

Each made line is transcribed on the Mac and compared with the script word for word. A line from ElevenLabs that
differs is made again, up to the row's `tries` makes in all; a line that still differs is a warning and the verb ends
with exit code 4. `say` makes the same sound every time, so a draft line that differs is a warning at once. Each line
is trimmed to its sound and brought to the row's level.

A line is kept in DIR/voice/ under the hash of the text sent, the voice, the model, its settings and the format, so a
changed line costs that line alone and a second run costs nothing. Where every line is kept under one of the row's
models, the first such model is taken and nothing is asked of ElevenLabs, not even its model list. A kept line that differs from the script stays
kept; delete its two files to make it again.

`find` searches ElevenLabs' shared voice library and warns where a voice's owner has set a date after which it stops,
has set no notice period (so it may stop on any day) or charges a rate above the model's price. `--from` turns a
performed read into the narrator's voice with ElevenLabs' voice changer, timing kept. `isolate` keeps the voice of a
recording with ElevenLabs' voice isolator; without the key the Mac's `rnn` cleaning chain (cutroom/audio.py) does a
rougher version and the verb ends with exit code 3.
"""
import argparse
import base64
import datetime
import difflib
import hashlib
import http.client
import json
import re
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from cutroom import keys, profiles

WORDS, SOUND, TEXT, CACHE = "voice.words.json", "voice.wav", "voice.transcript.txt", "voice"
KEY = "ELEVENLABS_API_KEY"
API = "https://api.elevenlabs.io"
UA = "cutroom/2 (a video editing tool)"
TIMEOUT = 120                 # s for one request
SR = 48000
NO_STITCHING = {"eleven_v3"}  # ElevenLabs' page on request stitching: "not available for the eleven_v3 model"
STITCH_MOST = 3               # request ids a request may carry, the closest last
STITCH_AGE = 2 * 3600         # s a request id may be old
PAUSE_MARK = 0.35             # s: a gap after a word this long is written as its `pause`, as transcribe.py does


class VoiceError(Exception):
    """A step that failed: a request, `say`, ffmpeg."""


class WrongCall(VoiceError):
    """A call that names a folder, a plan, a script or a voice that is not there."""


class MissingKey(Exception):
    """The verb needs ELEVENLABS_API_KEY and this Mac lacks it."""


# ---------------------------------------------------------------- the spine

def spine_words(plan):
    """The words a plan's times are anchored to, as a path the way a plan writes one: the narration's
    voice.words.json where the plan's `spine` is `voice`, else the source's transcript."""
    return WORDS if plan.get("spine") == "voice" else plan["source"]["words"]


def spine_sound(plan, words_path):
    """The sound the cut points are found in, as a plan's `source`: the narration beside its words where the plan's
    `spine` is `voice`, else the plan's own source."""
    return {"audio": str(Path(words_path).with_name(SOUND))} if plan.get("spine") == "voice" else plan["source"]


# ---------------------------------------------------------------- words as they are said

ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
        "seventeen eighteen nineteen").split()
TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()
ORDINAL = {"one": "first", "two": "second", "three": "third", "five": "fifth", "eight": "eighth", "nine": "ninth",
           "twelve": "twelfth"}


def cardinal(n):
    """A whole number in words: 1859 -> "one thousand eight hundred fifty nine"."""
    if n < 20:
        return ONES[n]
    if n < 100:
        return TENS[n // 10] + ("" if n % 10 == 0 else f" {ONES[n % 10]}")
    if n < 1000:
        return f"{ONES[n // 100]} hundred" + ("" if n % 100 == 0 else f" {cardinal(n % 100)}")
    for size, name in ((10 ** 9, "billion"), (10 ** 6, "million"), (1000, "thousand")):
        if n >= size:
            return f"{cardinal(n // size)} {name}" + ("" if n % size == 0 else f" {cardinal(n % size)}")


def year(n):
    """A number from 1100 to 2099 as a year is said: 1859 -> "eighteen fifty nine", 1905 -> "nineteen oh five"."""
    hi, lo = divmod(n, 100)
    return f"{cardinal(hi)} hundred" if lo == 0 else f"{cardinal(hi)} oh {ONES[lo]}" if lo < 10 \
        else f"{cardinal(hi)} {cardinal(lo)}"


def suffixed(words, suffix):
    """The last word of a number made ordinal ("21st") or plural ("1990s")."""
    *head, last = words.split()
    if suffix == "s":
        last = last[:-1] + "ies" if last.endswith("y") else last + "s"
    else:
        last = ORDINAL.get(last) or (last[:-1] + "ieth" if last.endswith("y") else last + "th")
    return " ".join([*head, last])


NUMBER = re.compile(r"\W*(\d[\d,]*?)(?:\.(\d+))?(st|nd|rd|th|s)?\W*")


def readings(word):
    """The ways a written word is said, each a list of lowercase tokens without punctuation: [["ninety", "percent"]]
    for "90%", the cardinal and the year for "1859,", [[]] for punctuation alone."""
    t = word.lower().replace("’", "'").replace("‘", "'")
    t = re.sub(r"[-–—/]", " ", t).replace("%", " percent ").replace("&", " and ")
    alts = [[]]
    for piece in t.split():
        m = NUMBER.fullmatch(piece)
        if m:
            n = int(m[1].replace(",", ""))
            said = [cardinal(n)] + ([year(n)] if 1100 <= n <= 2099 and not m[2] else [])
            if m[2]:
                said = [f"{said[0]} point " + " ".join(ONES[int(d)] for d in m[2])]
            if m[3]:
                said = [suffixed(s, m[3]) for s in said]
            choices = [s.split() for s in said]
        else:
            p = re.sub(r"[^a-z0-9']", "", piece).strip("'")
            choices = [[p] if p else []]
        alts = [a + c for a in alts for c in choices]
    return alts


def script_words(text):
    """A line's words as the script writes them; a piece with no letter or digit (a dash) joins the word before it."""
    out = []
    for piece in text.split():
        if out and not re.search(r"\w", piece):
            out[-1] += f" {piece}"
        else:
            out.append(piece)
    return out


def core(word):
    """A word without the punctuation around it, as a name in `voice.names` is written."""
    return re.sub(r"^\W+|\W+$", "", word)


def sent_text(words, names):
    """The text sent to the voice, with each name as it is said, and each script word's [start, end) in it."""
    pieces, spans, at = [], [], 0
    for w in words:
        c = core(w)
        piece = w.replace(c, names[c], 1) if c in names else w
        spans.append((at, at + len(piece)))
        pieces.append(piece)
        at += len(piece) + 1
    return " ".join(pieces), spans


def expected(words):
    """The script's words as tokens: [(token, index of its word)]."""
    return [(t, k) for k, w in enumerate(words) for t in readings(w)[0]]


def heard_tokens(heard, want, names):
    """What the transcriber heard as tokens [(token, start, end)], each number in the reading the script uses where it
    uses one and each name the transcriber wrote as it is said put back as it is written."""
    out, j = [], 0
    for w in heard:
        alts = readings(w["w"])
        pick, at = alts[0], None
        for a in alts:
            at = next((k for k in range(max(j - 3, 0), j + 6) if a and want[k:k + len(a)] == a), None)
            if at is not None:
                pick = a
                break
        j = at + len(pick) if at is not None else j + len(pick)
        step = (w["e"] - w["s"]) / max(len(pick), 1)
        out += [(t, w["s"] + n * step, w["s"] + (n + 1) * step) for n, t in enumerate(pick)]
    for written, said in names.items():
        w_t, s_t = readings(written)[0], readings(said)[0]
        k = 0
        while s_t and w_t != s_t and k + len(s_t) <= len(out):
            if [t for t, _, _ in out[k:k + len(s_t)]] == s_t:
                s, e = out[k][1], out[k + len(s_t) - 1][2]
                step = (e - s) / len(w_t)
                out[k:k + len(s_t)] = [(t, s + n * step, s + (n + 1) * step) for n, t in enumerate(w_t)]
                k += len(w_t)
            else:
                k += 1
    return out


def compare(words, heard, names):
    """How the transcript of a line differs from its script, word for word: ["heard 'x' for 'y'", ...]; empty when
    they are equal. Also the heard tokens, for timing."""
    want = expected(words)
    a = [t for t, _ in want]
    got = heard_tokens(heard, a, names)
    b = [t for t, _, _ in got]
    out = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "replace":
            out.append(f"heard '{' '.join(b[j1:j2])}' for '{' '.join(a[i1:i2])}'")
        elif tag == "delete":
            out.append(f"did not hear '{' '.join(a[i1:i2])}'")
        elif tag == "insert":
            out.append(f"heard '{' '.join(b[j1:j2])}', which the script does not say")
    return out, want, got


# ---------------------------------------------------------------- the times of the script's words

def filled(times, words, lo, hi):
    """Each word's [start, end], those without a time spread over the gap they sit in by their length."""
    times = [list(t) if t else None for t in times]
    k = 0
    while k < len(times):
        if times[k]:
            k += 1
            continue
        j = k
        while j < len(times) and not times[j]:
            j += 1
        a = times[k - 1][1] if k else lo
        b = times[j][0] if j < len(times) else hi
        b = max(b, a)
        lens = [max(len(core(w)), 1) for w in words[k:j]]
        edge = a
        for n, size in enumerate(lens):
            nxt = a + (b - a) * sum(lens[:n + 1]) / sum(lens)
            times[k + n] = [edge, nxt]
            edge = nxt
        k = j
    return times


def times_from_heard(words, want, got, length):
    """The script's words timed by the transcriber: the tokens it heard as the script has them give their times, the
    rest are spread over their gaps."""
    a, b = [t for t, _ in want], [t for t, _, _ in got]
    spans = [None] * len(words)
    for tag, i1, i2, j1, _ in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag != "equal":
            continue
        for d in range(i2 - i1):
            k, (_, s, e) = want[i1 + d][1], got[j1 + d]
            spans[k] = [min(spans[k][0], s), max(spans[k][1], e)] if spans[k] else [s, e]
    return filled(spans, words, 0.0, length)


def times_from_characters(words, spans, sent, alignment, length):
    """The script's words timed by ElevenLabs' characters: each word from the start of its first character to the end
    of its last, in the text that was sent."""
    chars = "".join(alignment["characters"])
    starts, ends = alignment["character_start_times_seconds"], alignment["character_end_times_seconds"]
    at = list(range(len(sent))) if chars == sent else [None] * len(sent)
    if chars != sent:
        for tag, i1, i2, j1, _ in difflib.SequenceMatcher(None, sent, chars, autojunk=False).get_opcodes():
            if tag == "equal":
                at[i1:i2] = range(j1, j1 + i2 - i1)
    out = []
    for c0, c1 in spans:
        idx = [at[c] for c in range(c0, c1) if at[c] is not None and sent[c].isalnum()]
        out.append([starts[idx[0]], ends[idx[-1]]] if idx else None)
    return filled(out, words, 0.0, length)


# ---------------------------------------------------------------- sound

def decode(path):
    """Any sound file as mono float samples at 48 kHz."""
    import numpy as np

    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", str(SR), "-f", "f32le",
                        "-"], capture_output=True)
    if r.returncode:
        raise VoiceError(f"ffmpeg could not read {Path(path).name}: {r.stderr.decode().strip().splitlines()[-1:]}")
    return np.frombuffer(r.stdout, np.float32).copy()


def write(path, x):
    import soundfile as sf

    sf.write(str(path), x, SR, subtype="PCM_16")


def fit(x, times, row):
    """A line trimmed to its sound, `edge` kept each side, and brought to the row's level while its words play, with
    no sample above the row's peak: (samples, the words' times in it, its numbers). A word's time that runs past the
    sound, as the transcriber gives a draft's last word the end of the file, is held inside the line, so the line keeps
    no more quiet than its edges."""
    import numpy as np

    from cutroom import sound

    hop = SR // 100
    frames = x[: len(x) // hop * hop].reshape(-1, hop) if len(x) >= hop else x.reshape(1, -1)
    db = 20 * np.log10(np.sqrt((frames.astype(np.float64) ** 2).mean(axis=1)) + 1e-9)
    loud = np.flatnonzero(db > db.max() - 40)
    first, last = (loud[0] * hop / SR, (loud[-1] + 1) * hop / SR) if len(loud) else (0.0, len(x) / SR)
    lo = max(first - row["edge"], 0.0)
    hi = min(last + row["edge"], len(x) / SR)
    y = x[int(round(lo * SR)):int(round(hi * SR))].astype(np.float64)
    times = [[min(max(s, lo), hi) - lo, min(max(e, lo), hi) - lo] for s, e in times]
    before = sound.loudness(y, times)
    gain = row["level"] - before
    peak = 20 * np.log10(np.abs(y).max() + 1e-12)
    gain = min(gain, row["peak"] - peak)
    y = (y * 10 ** (gain / 20)).astype(np.float32)
    return y, times, {"lufs": round(before + gain, 2), "gainDb": round(gain, 2), "peak": round(peak + gain, 2),
                      "trim": [round(lo, 3), round(hi, 3)]}


def hear(x, prompt="", language="auto"):
    """The words the Mac hears in a line's samples: Whisper's words with Parakeet's times, as cutroom/transcribe.py
    merges them, each {"w", "s", "e"}. The tests replace this."""
    from cutroom.transcribe import _parakeet, _pk_words, merge, run_whisper

    with tempfile.TemporaryDirectory() as tmp:
        wav, w16 = Path(tmp) / "line.wav", Path(tmp) / "line16.wav"
        write(wav, x)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(wav), "-ac", "1", "-ar", "16000", str(w16)],
                       check=True)
        wh, _ = run_whisper(str(w16), prompt, language)
        pk = _pk_words(_parakeet(vad=False).recognize(str(w16)), 0.0)
    words, _ = merge(wh, pk)
    return [{"w": w["w"], "s": round(float(w["s"]), 3), "e": round(float(w["e"]), 3)} for w in words]


def say(text, voice, out):
    """The Mac's `say` speaking a line into a 48 kHz WAV."""
    with tempfile.NamedTemporaryFile("w", suffix=".txt") as f:
        f.write(text)
        f.flush()
        r = subprocess.run(["say", "-v", voice, "--file-format=WAVE", f"--data-format=LEI16@{SR}", "-o", str(out),
                            "-f", f.name], capture_output=True, text=True)
    if r.returncode or not Path(out).is_file():
        raise VoiceError(f"`say -v {voice}` failed: {(r.stderr.strip().splitlines() or ['no sound'])[-1]}")


# ---------------------------------------------------------------- ElevenLabs

def fetch(url, method="GET", headers=None, data=None, timeout=TIMEOUT):
    """One request: (its lowercased headers, its body). The tests replace this, so the suite never reaches the
    network."""
    req = urllib.request.Request(url, data=data, method=method, headers={"User-Agent": UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return {k.lower(): v for k, v in r.headers.items()}, r.read()


def multipart(fields, files):
    """A multipart/form-data body: (its bytes, its content type). `files` is {name: path}."""
    edge = uuid.uuid4().hex
    out = b""
    for name, v in fields.items():
        out += f'--{edge}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{v}\r\n'.encode()
    for name, path in files.items():
        out += (f'--{edge}\r\nContent-Disposition: form-data; name="{name}"; filename="{Path(path).name}"\r\n'
                f"Content-Type: application/octet-stream\r\n\r\n").encode() + Path(path).read_bytes() + b"\r\n"
    return out + f"--{edge}--\r\n".encode(), f"multipart/form-data; boundary={edge}"


def ask(key, path, method="GET", query=None, body=None, fields=None, files=None):
    """ElevenLabs' answer: (its lowercased headers, its body). A failure says what ElevenLabs answered and never
    the key."""
    url = API + path + ("?" + urllib.parse.urlencode(query, doseq=True) if query else "")
    headers, data = {"xi-api-key": key, "Accept": "*/*"}, None
    if body is not None:
        headers["Content-Type"], data = "application/json", json.dumps(body).encode()
    if files is not None:
        data, headers["Content-Type"] = multipart(fields or {}, files)
    try:
        return fetch(url, method, headers, data)
    except urllib.error.HTTPError as e:
        said = ""
        try:
            detail = json.loads(e.read()).get("detail")
            said = detail.get("message") or detail.get("status") if isinstance(detail, dict) else str(detail or "")
        except (ValueError, AttributeError, OSError):
            pass
        raise VoiceError(f"ElevenLabs answered {e.code} {e.reason}" + (f": {said}" if said else "")) from None
    except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
        raise VoiceError(f"ElevenLabs could not be reached ({getattr(e, 'reason', e)})") from None


def ask_json(key, path, **kw):
    head, body = ask(key, path, **kw)
    try:
        return json.loads(body), head
    except ValueError:
        raise VoiceError(f"ElevenLabs' answer to {path} is not JSON") from None


def model_list(key):
    return ask_json(key, "/v1/models")[0]


def pick(models, wanted, can):
    """The first model of `wanted` that the day's list holds and that can do `can`; None where none does."""
    held = {m["model_id"]: m for m in models}
    return next((w for w in wanted if w in held and held[w].get(can)), None)


def key_or_raise():
    k = keys.value(KEY)
    if not k:
        raise MissingKey(KEY)
    return k


def today():
    return datetime.date.today().isoformat()


# ---------------------------------------------------------------- the project

def read_plan(folder):
    from cutroom.plan import PlanError, load

    if not (folder / "plan.json").is_file():
        raise WrongCall(f"{folder} holds no plan.json")
    try:
        plan = load(folder / "plan.json")
    except PlanError as e:
        raise WrongCall(str(e)) from None
    v = plan.get("voice") or {}
    lines = v.get("script")
    if not lines or not isinstance(lines, list):
        raise WrongCall("the plan has no `voice.script`: a list of lines, each {\"id\", \"text\"}")
    ids = [ln.get("id") for ln in lines]
    if any(not i for i in ids) or len(set(ids)) < len(ids) or any(not (ln.get("text") or "").strip() for ln in lines):
        raise WrongCall("every line of `voice.script` needs its own `id` and a `text`")
    for name, said in (v.get("names") or {}).items():
        if len(name.split()) != 1 or core(name) != name or not str(said).strip():
            raise WrongCall(f"`voice.names` holds one word as the script writes it and how it is said: `{name}`")
    return plan


def row_of(plan):
    """The profile's `voice` row with the plan's own `voice.settings` laid over its settings."""
    profile = profiles.known(plan.get("profile") or "calm", profiles.PROFILES, "profile")
    row = profiles.value(profile, "voice")
    if not row:
        raise WrongCall(f"`{profile}` has no narrator ({profiles.words(profile, 'voice') or 'no voice'}): name a "
                        "profile with one (story, ad or promo) in the plan's `profile`")
    return {**row, "settings": {**row["settings"], **((plan.get("voice") or {}).get("settings") or {})}}


def language_of(folder):
    brief = folder / "brief.json"
    return (json.loads(brief.read_text()).get("language") if brief.is_file() else None) or "auto"


def vocabulary(lines, names):
    """The names the transcriber is told to expect: the script's capitalised words inside a sentence and the names."""
    out = []
    for ln in lines:
        ws = script_words(ln["text"])
        for k, w in enumerate(ws):
            c = core(w)
            if k and c[:1].isupper() and not re.search(r"[.!?]\W*$", ws[k - 1]) and c not in out:
                out.append(c)
    return ", ".join(out + [n for n in names if n not in out])


def digest(**what):
    return hashlib.sha256(json.dumps(what, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


# ---------------------------------------------------------------- making the lines

class Maker:
    """Makes each line or takes it from the cache: (samples at 48 kHz, its words' times, its record)."""

    def __init__(self, folder, plan, row, draft, key):
        self.cache = folder / CACHE
        self.cache.mkdir(exist_ok=True)
        self.v = plan["voice"]
        self.names = self.v.get("names") or {}
        self.row, self.draft, self.key = row, draft, key
        self.prompt = vocabulary(self.v["script"], self.names)
        self.language = language_of(folder)
        self.sent_chars, self.charged, self.made = 0, 0, []
        if draft:
            self.voice, self.model = row["draft"], None
        else:
            narrator = self.v.get("narrator") or {}
            if not narrator.get("id"):
                raise WrongCall("the plan has no `voice.narrator.id`: choose the account's narrator with "
                                "`cutroom voice find \"<how it should sound>\"` and write its id there")
            self.voice = narrator["id"]
            # Every line kept under one of the row's models: that model and no request at all.
            self.model = next((m for m in row["models"] if all(
                (self.cache / f"{self.key_of(sent_text(script_words(ln['text']), self.names)[0], m)}.mp3").is_file()
                for ln in self.v["script"])), None) or pick(model_list(key), row["models"], "can_do_text_to_speech")
            if not self.model:
                raise VoiceError(f"ElevenLabs' model list holds none of {', '.join(row['models'])} for text to speech")
        self.records = {}

    def key_of(self, sent, model=None):
        if self.draft:
            return digest(by="say", text=sent, voice=self.voice)
        return digest(by="elevenlabs", text=sent, voice=self.voice, model=model or self.model,
                      settings=self.row["settings"], format=self.row["format"])

    def line(self, k, line):
        words = script_words(line["text"])
        sent, spans = sent_text(words, self.names)
        h = self.key_of(sent)
        rec_path, sound_path = self.cache / f"{h}.json", self.cache / f"{h}.{'wav' if self.draft else 'mp3'}"
        if rec_path.is_file() and sound_path.is_file():
            rec = json.loads(rec_path.read_text())
            rec["cached"] = True
        else:
            rec = self.make(k, sent, sound_path) if self.draft else self.speak(k, sent, sound_path, words)
            rec.update({"line": line["id"], "text": line["text"], "sent": sent, "key": h})
            rec_path.write_text(json.dumps(rec, indent=1, ensure_ascii=False))
            self.made += [sound_path, rec_path]
            rec["cached"] = False
        self.records[k] = rec
        x = decode(sound_path)
        length = len(x) / SR
        differs, want, got = compare(words, rec["heard"], self.names)
        if rec.get("alignment"):
            times = times_from_characters(words, spans, sent, rec["alignment"], length)
        else:
            times = times_from_heard(words, want, got, length)
        return x, words, times, differs, rec

    def make(self, k, sent, out):
        """The draft: `say` speaks the line and the transcriber hears it once."""
        tmp = out.with_name(out.stem + ".part.wav")
        say(sent, self.voice, tmp)
        heard = hear(decode(tmp), self.prompt, self.language)
        tmp.rename(out)
        return {"by": "say", "voice": self.voice, "day": today(), "heard": heard}

    def previous(self, k):
        """The request ids of the lines before line k, the closest last, where the model allows stitching and each is
        younger than ElevenLabs allows."""
        if self.model in NO_STITCHING:
            return []
        ids = []
        for j in range(k - 1, -1, -1):
            rec = self.records.get(j) or {}
            if rec.get("request") and time.time() - rec.get("made", 0) < STITCH_AGE:
                ids.insert(0, rec["request"])
            if len(ids) == STITCH_MOST or k - j >= STITCH_MOST:
                break
        return ids

    def speak(self, k, sent, out, words):
        """ElevenLabs speaks the line; the transcriber hears each make; a make that differs from the script is made
        again, up to `tries` makes. The make with the fewest differences is kept."""
        tries, best = [], None
        for _ in range(self.row["tries"]):
            before = self.previous(k)
            body = {"text": sent, "model_id": self.model, "voice_settings": self.row["settings"]}
            if before:
                body["previous_request_ids"] = before
            answer, head = ask_json(self.key, f"/v1/text-to-speech/{urllib.parse.quote(self.voice)}/with-timestamps",
                                    method="POST", query={"output_format": self.row["format"]}, body=body)
            audio = base64.b64decode(answer["audio_base64"])
            # what ElevenLabs charged for the request, in characters, as its `character-cost` header says
            charged = head.get("character-cost") or head.get("x-character-count")
            charged = int(charged) if charged else None
            self.sent_chars += len(sent)
            self.charged += charged or 0
            tmp = out.with_name(out.stem + ".part.mp3")
            tmp.write_bytes(audio)
            heard = hear(decode(tmp), self.prompt, self.language)
            differs = compare(words, heard, self.names)[0]
            tries.append({"request": head.get("request-id"), "characters": len(sent), "charged": charged,
                          "previous": before,
                          "heard": " ".join(w["w"] for w in heard), "differs": differs})
            if best is None or len(differs) <= len(best[3]):
                best = (audio, answer, head, differs, heard)
            if not differs:
                break
        tmp.unlink(missing_ok=True)
        audio, answer, head, _, heard = best
        out.write_bytes(audio)
        return {"by": "elevenlabs", "voice": self.voice, "model": self.model, "settings": self.row["settings"],
                "format": self.row["format"], "day": today(), "made": time.time(), "request": head.get("request-id"),
                "characters": sum(t["characters"] for t in tries),
                "charged": sum(t["charged"] or 0 for t in tries) if any(t["charged"] for t in tries) else None,
                "tries": tries,
                "alignment": answer.get("alignment") or answer.get("normalized_alignment"), "heard": heard}


def speak_script(folder, plan, draft, key):
    """Every line made or taken from the cache, fitted and laid end to end with its pause: writes voice.wav,
    voice.words.json and voice.transcript.txt. Returns (files, warnings, what was done)."""
    import numpy as np

    row = row_of(plan)
    maker = Maker(folder, plan, row, draft, key)
    parts, words, lines, warnings, at = [np.zeros(int(round(row["lead"] * SR)), np.float32)], [], [], [], row["lead"]
    for k, line in enumerate(plan["voice"]["script"]):
        x, ws, times, differs, rec = maker.line(k, line)
        y, times, numbers = fit(x, times, row)
        pause = float(line.get("pause", row["pause"]))
        for w, (s, e) in zip(ws, times):
            words.append({"w": w, "s": round(at + s, 3), "e": round(at + e, 3), "line": line["id"]})
        lines.append({"id": line["id"], "from": round(at, 3), "to": round(at + len(y) / SR, 3), "pause": pause,
                      "made": "kept" if rec["cached"] else "made", "tries": len(rec.get("tries", [])) or 1,
                      "characters": rec.get("characters", 0), "charged": rec.get("charged"), "differs": differs,
                      "heard": " ".join(w["w"] for w in rec["heard"]), **numbers})
        if differs:
            makes = len(rec.get("tries", [])) or 1
            warnings.append(f"line {line['id']} differs from the script after {makes} make{'s' * (makes > 1)}: "
                            + "; ".join(differs) + f" (kept as voice/{rec['key']}.*; delete those to make it again)")
        parts += [y, np.zeros(int(round(pause * SR)), np.float32)]
        at += len(y) / SR + pause
    for i, w in enumerate(words):
        w["i"] = i
        if re.search(r"[.!?][\"')\]”’]?$", w["w"]):
            w["eos"] = True
        if i + 1 < len(words) and words[i + 1]["s"] - w["e"] >= PAUSE_MARK:
            w["pause"] = round(words[i + 1]["s"] - w["e"], 2)
    sound_path = folder / SOUND
    write(sound_path, np.concatenate(parts))
    heard_ok = sum(not ln["differs"] for ln in lines)
    by = {"by": "say" if draft else "elevenlabs", "voice": maker.voice, "model": maker.model, "day": today()}
    if not draft:
        by["name"] = (plan["voice"].get("narrator") or {}).get("name")
    (folder / WORDS).write_text(json.dumps({
        "source": str(sound_path.resolve()), "from": 0.0, "duration": round(at, 3),
        "language": None if language_of(folder) == "auto" else language_of(folder),
        "asr": "the script's words; times from ElevenLabs' characters" if not draft
        else "the script's words; times from whisper-large-v3-turbo text + parakeet-tdt-0.6b-v3 timing",
        "agreement": round(heard_ok / len(lines), 3), "context": "", "voice": by, "lines": lines,
        "words": words, "fillers": []}, ensure_ascii=False))
    text = [f"[{fmt_time(ln['from'])} #{next(w['i'] for w in words if w['line'] == ln['id'])}] {ln['id']}: "
            + " ".join(w["w"] for w in words if w["line"] == ln["id"]) for ln in lines]
    (folder / TEXT).write_text("\n".join(text) + "\n")
    marked = mark_synthetic(folder)
    files = [*maker.made, sound_path, folder / WORDS, folder / TEXT, *([folder / "plan.json"] if marked else [])]
    return files, warnings, {"by": by, "lines": lines, "sent": maker.sent_chars, "charged": maker.charged,
                             "characters": sum(ln["characters"] for ln in lines),
                             "chargedKept": sum(ln["charged"] or 0 for ln in lines), "seconds": round(at, 3)}


def fmt_time(t):
    h, r = divmod(t, 3600)
    m, s = divmod(r, 60)
    return f"{int(h)}:{int(m):02d}:{s:04.1f}"


def mark_synthetic(folder):
    """`voice.synthetic` in the plan, which a video's row reads as `"voice": "synthetic"` (DESIGN-2.md 6.3). True
    where the plan was written."""
    path = folder / "plan.json"
    plan = json.loads(path.read_text())
    if plan["voice"].get("synthetic") is True:
        return False
    plan["voice"]["synthetic"] = True
    path.write_text(json.dumps(plan, indent=2, ensure_ascii=False) + "\n")
    return True


# ---------------------------------------------------------------- find, the voice changer, the isolator

def find(key, query, language, n):
    """The shared library's voices for a description, [{...}], and the warnings for them. A voice's `notice_period` is
    the days it stays usable after its owner stops sharing it; a stop date is ElevenLabs' `disable_at_unix`, which it
    documents on a voice's own record (`sharing`) and which an answer may carry for a voice already set to stop."""
    q = {"search": query, "page_size": n}
    if language:
        q["language"] = language
    answer, _ = ask_json(key, "/v1/shared-voices", query=q)
    rows, warnings = [], []
    for v in answer.get("voices", []):
        stop = v.get("disable_at_unix") or (v.get("sharing") or {}).get("disable_at_unix")
        row = {k: v.get(k) for k in ("voice_id", "name", "public_owner_id", "category", "gender", "age", "accent",
                                     "language", "use_case", "descriptive", "description", "preview_url",
                                     "notice_period", "rate", "fiat_rate", "cloned_by_count",
                                     "usage_character_count_1y")}
        row["stops"] = datetime.datetime.fromtimestamp(stop, datetime.timezone.utc).date().isoformat() if stop else None
        row["verified"] = list(dict.fromkeys(m["model_id"] for m in v.get("verified_languages") or []
                                             if not language or m.get("language") == language))
        rows.append(row)
        who = f"{v.get('name')} ({v.get('voice_id')})"
        if stop:
            warnings.append(f"{who}: its owner has set it to stop on {row['stops']}")
        elif not v.get("notice_period"):
            warnings.append(f"{who}: no notice period, so its owner may stop sharing it on any day and it stops "
                            "at once")
        if v.get("rate") and float(v["rate"]) != 1 or v.get("fiat_rate"):
            warnings.append(f"{who}: its owner charges a rate of its own ({v.get('rate')} times the model's price)")
    return rows, warnings


def mp3_to_wav(audio, out, row):
    """A sound ElevenLabs returned, brought to 48 kHz and to the row's level over its whole length."""
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / "answer.bin"
        f.write_bytes(audio)
        x = decode(f)
    y, _, numbers = fit(x, [[0.0, len(x) / SR]], {**row, "edge": float("inf")})   # an edge with no end keeps it all
    write(out, y)
    return numbers


def change(key, read, voice_id, folder, out):
    """A performed read in the narrator's voice through ElevenLabs' voice changer, timing kept, with the model, the
    settings and the level of profiles.NARRATION; kept by its content."""
    row = profiles.NARRATION
    model = pick(model_list(key), row["changer"], "can_do_voice_conversion")
    if not model:
        raise VoiceError(f"ElevenLabs' model list holds none of {', '.join(row['changer'])} for the voice changer")
    h = digest(by="voice-changer", read=hashlib.sha256(read.read_bytes()).hexdigest(), voice=voice_id, model=model,
               settings=row["settings"], format=row["format"])
    cache = folder / CACHE / f"{h}.mp3"
    made = []
    if not cache.is_file():
        cache.parent.mkdir(parents=True, exist_ok=True)
        _, audio = ask(key, f"/v1/voice-changer/{urllib.parse.quote(voice_id)}", method="POST",
                       query={"output_format": row["format"]},
                       fields={"model_id": model, "voice_settings": json.dumps(row["settings"])}, files={"audio": read})
        cache.write_bytes(audio)
        made.append(cache)
    numbers = mp3_to_wav(cache.read_bytes(), out, row)
    return made + [out], {"model": model, "voice": voice_id, "kept": not made, **numbers}


def isolate(key, src, folder, out):
    """The voice of a recording through ElevenLabs' voice isolator, kept by content."""
    h = digest(by="voice-isolator", src=hashlib.sha256(src.read_bytes()).hexdigest())
    cache = folder / CACHE / f"{h}.isolated"
    made = []
    if not cache.is_file():
        cache.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as tmp:
            wav = Path(tmp) / "sound.wav"
            r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-vn", "-ac", "1", "-ar", "44100",
                                str(wav)], capture_output=True, text=True)
            if r.returncode:
                raise VoiceError(f"ffmpeg could not read {src.name}")
            _, audio = ask(key, "/v1/audio-isolation", method="POST", fields={"file_format": "other"},
                           files={"audio": wav})
        cache.write_bytes(audio)
        made.append(cache)
    write(out, decode(cache))
    return made + [out]


def rnn(src, out):
    """The Mac's rougher isolation: the `rnn` cleaning chain of cutroom/audio.py."""
    from cutroom.audio import CHAINS

    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-vn", "-af", CHAINS["rnn"], "-ac", "1",
                        "-ar", str(SR), str(out)], capture_output=True, text=True)
    if r.returncode:
        raise VoiceError(f"ffmpeg's rnn chain failed on {src.name}: {(r.stderr.strip().splitlines() or [''])[-1]}")
    return [out]


# ---------------------------------------------------------------- the verb

def parse(argv):
    if argv[:1] == ["find"]:
        ap = argparse.ArgumentParser(prog="cutroom voice find", description="Search ElevenLabs' shared voice library "
                                     "for the account's narrator; warn where a voice's owner has set a date it stops.")
        ap.add_argument("query", help="how the voice should sound, such as \"warm documentary narrator\"")
        ap.add_argument("--language", default="en", help="the language as an ISO code (default en)")
        ap.add_argument("--n", type=int, default=10, help="voices to show (default 10, at most 100)")
        args = ap.parse_args(argv[1:])
        args.cmd = "find"
    elif argv[:1] == ["isolate"]:
        ap = argparse.ArgumentParser(prog="cutroom voice isolate", description="Keep the voice of a recording with "
                                     "ElevenLabs' voice isolator; without the key, the Mac's rnn chain.")
        ap.add_argument("file", type=Path, help="a recording or a clip")
        ap.add_argument("--dir", type=Path, help="where the answer is kept (default the file's folder)")
        ap.add_argument("--out", type=Path, help="the voice as a 48 kHz WAV (default FILE's name + .voice.wav)")
        args = ap.parse_args(argv[1:])
        args.cmd = "isolate"
    elif "--from" in argv or any(a.startswith("--from=") for a in argv):
        ap = argparse.ArgumentParser(prog="cutroom voice --from", description="Turn a performed read into the "
                                     "narrator's voice with ElevenLabs' voice changer, timing kept.")
        ap.add_argument("--from", dest="read", type=Path, required=True, help="the read, recorded on a phone")
        ap.add_argument("--dir", type=Path, default=Path("."), help="the project; its plan names the narrator")
        ap.add_argument("--voice", help="the voice id, in place of the plan's `voice.narrator.id`")
        ap.add_argument("--out", type=Path, help="the line as a 48 kHz WAV (default DIR/<read>.voice.wav)")
        args = ap.parse_args(argv)
        args.cmd = "from"
    else:
        ap = argparse.ArgumentParser(prog="cutroom voice", description="Speak DIR/plan.json's `voice.script` line by "
                                     "line with the time of every word: ElevenLabs with the key, the Mac's `say` "
                                     "without.")
        ap.add_argument("dir", type=Path, metavar="DIR", help="the project folder that holds plan.json")
        ap.add_argument("--draft", action="store_true", help="speak with the Mac's `say` even where the key exists")
        args = ap.parse_args(argv)
        args.cmd = "speak"
    return args


def run(argv, as_json):
    from cutroom.cli import emit, fail, tail

    args = parse(argv)
    files, warnings, more, code = [], [], {}, 0
    try:
        if args.cmd == "find":
            rows, warnings = find(key_or_raise(), args.query, args.language, min(max(args.n, 1), 100))
            more = {"voices": rows}
        elif args.cmd == "from":
            read = args.read.expanduser()
            if not read.is_file():
                raise WrongCall(f"{read} is not a file")
            folder = args.dir.expanduser()
            plan = json.loads((folder / "plan.json").read_text()) if (folder / "plan.json").is_file() else {}
            voice_id = args.voice or ((plan.get("voice") or {}).get("narrator") or {}).get("id")
            if not voice_id:
                raise WrongCall("no voice: give --voice ID or write `voice.narrator.id` into DIR/plan.json")
            files, more = change(key_or_raise(), read, voice_id, folder,
                                 (args.out or folder / f"{read.stem}.voice.wav").expanduser())
        elif args.cmd == "isolate":
            src = args.file.expanduser()
            if not src.is_file():
                raise WrongCall(f"{src} is not a file")
            out = (args.out or src.with_name(f"{src.stem}.voice.wav")).expanduser()
            key = keys.value(KEY)
            if key:
                files = isolate(key, src, (args.dir or src.parent).expanduser(), out)
                more = {"by": "elevenlabs"}
            else:
                files, code = rnn(src, out), 3
                more = {"by": "rnn", "missing": [{"key": KEY, "ask": keys.ask(KEY, "voice")}]}
        else:
            folder = args.dir.expanduser()
            plan = read_plan(folder)
            key = keys.value(KEY)
            files, warnings, more = speak_script(folder, plan, args.draft or not key, key)
            code = 4 if warnings else 0
            if not key and not args.draft:
                code, more["missing"] = 3, [{"key": KEY, "ask": keys.ask(KEY, "voice")}]
    except MissingKey as e:
        name = str(e)
        if as_json:
            emit("voice", 3, (), [], missing=[{"key": name, "ask": keys.ask(name, "voice")}])
        else:
            print(f"{name} is missing; ask for it in the background, then run this again:\n  {keys.ask(name, 'voice')}")
        return 3
    except VoiceError as e:
        return fail("voice", 2 if isinstance(e, WrongCall) else 1, str(e), as_json)
    except profiles.ProfileError as e:
        return fail("voice", 2, str(e), as_json)
    if as_json:
        emit("voice", code, [Path(f).resolve() for f in files], warnings, **more)
        return code
    report(args.cmd, more)
    tail([str(Path(f).resolve()) for f in files], warnings)
    if more.get("missing"):
        what = "the Mac's draft voice spoke" if args.cmd == "speak" else "the Mac's rnn chain cleaned it"
        print(f"{KEY} is missing, so {what}; run this in the background, then run the verb again:")
        print(f"  {more['missing'][0]['ask']}")
    return code


def report(cmd, more):
    """What a plain run prints before its files and warnings."""
    if cmd == "find":
        for v in more["voices"]:
            notice = f"notice {v['notice_period']} days" if v.get("notice_period") else "no notice period"
            print(f"{v['name']}  {v['voice_id']}  {v.get('gender')}, {v.get('age')}, {v.get('accent')}, "
                  f"{v.get('use_case')}, {v.get('descriptive')}; {notice}"
                  + (f"; stops {v['stops']}" if v.get("stops") else ""))
            if v.get("description"):
                print(f"  {' '.join(v['description'].split())[:160]}")
            if v.get("verified"):
                print(f"  verified with {', '.join(v['verified'])}")
            if v.get("preview_url"):
                print(f"  {v['preview_url']}")
    elif cmd == "speak":
        by = more["by"]
        print(f"{by['by']}: {by['voice']}" + (f", {by['model']}" if by.get("model") else "") + f", {by['day']}")
        for ln in more["lines"]:
            print(f"  {ln['id']:6s} {ln['from']:6.2f}-{ln['to']:6.2f}  {ln['made']}"
                  + (f", {ln['tries']} makes" if ln["tries"] > 1 else "")
                  + f"  {ln['lufs']:.1f} LUFS  " + ("differs" if ln["differs"] else "heard as written"))
        print(f"{more['seconds']:.2f} s; {more['sent']} characters sent this run ({more['charged']} charged), "
              f"{more['characters']} sent for the lines kept ({more['chargedKept']} charged)")
    elif cmd == "from":
        print(f"voice changer: {more['voice']}, {more['model']}" + (" (kept)" if more["kept"] else ""))
