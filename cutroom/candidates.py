#!/usr/bin/env python3
"""Gate clip candidates before anyone sees them.

Resolves each candidate's word ranges to cut points (same logic as edl.py, without
the audio refinement, so it is instant), then prints its exact first and last
sentence, its length, and warnings:

  OPENER   first word is a dangling connective (so, and, but, then, because ...)
  DANGLING a pronoun or "this/that" in the first sentence with nothing before it
  TAIL     last word ends on a comma or connective (the thought is not finished)
  DOUBT    words both ASR models disagreed on (check against context)
  LENGTH   over a platform ceiling for the formats it asks for, or outside the
           range the brief names (--min and --max, else brief.json's `length`)
  OVERLAP  shares source material with a stronger candidate

Under a profile (--profile, else the profile of brief.json beside candidates.json;
cutroom/profiles.py) it also gates the opening (DESIGN.md 4.1 items 2 and 3), the
words that play first:

  OPEN-SLOW   the first sentence runs past 4 s or 12 words
  OPEN-FLAT   the first 3 s of words hold no number, name, question, negation or
              superlative: a prompt to look again, since code cannot judge a line
  NO-LAYER    the candidate's `layer` (the line for the first frame) is missing or
              repeats the spoken opening: four in five of its words are the first 3 s
              spoken, in order (the rule of `cutroom titles`, cutroom/titles.py)
  OPENING     the edit does not start on the candidate's `opening`
  FIRST-FRAME the opening's first frame scores under the profile's `opening.firstFrame`
              (cutroom/firstframe.py: the face found, both eyes, turned to the camera,
              its width, its sharpness), so the opening wants a line whose first frame
              holds a face. It reads the recording: --video, else project.json's `primary`

A candidate under a profile carries three more fields: `opening` ({"words": [first, last],
"cold": true where it plays ahead of the passage}), `layer` (the line) and `hookFamily`
(an id of Hydra's catalogue, such as "hook:cold-open"). Under `calm` none of this runs.

  candidates.py DIR/candidates.json [--words DIR/transcript.words.json] [--md DIR/candidates.md]
                [--profile NAME] [--min S] [--max S] [--video FILE]
"""
import argparse, json, re, sys
from pathlib import Path

from cutroom.edl import cut_settings, resolve  # noqa: E402
from cutroom import profiles, titles  # noqa: E402

OPENERS = {"so", "and", "but", "then", "also", "because", "however", "anyway", "therefore", "or", "like", "um", "uh", "yeah", "okay"}
PRONOUNS = {"he", "she", "they", "it", "this", "that", "these", "those", "him", "her", "them", "his", "their"}
CEILING = {"9x16": 180, "1x1": 140, "4x5": 180, "16x9": 600}

# What OPEN-FLAT looks for in the opening's first seconds of words.
NUMBERS = {"zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
           "twenty", "thirty", "forty", "fifty", "hundred", "thousand", "million", "billion", "trillion", "percent",
           "half", "double", "twice", "dozen", "first", "second", "third"}
NEGATIONS = {"not", "no", "never", "nobody", "nothing", "none", "nowhere", "neither", "nor", "cannot", "without"}
SUPERLATIVES = {"most", "least", "best", "worst", "only", "every", "everyone", "everything", "always", "ever"}
NOT_SUPERLATIVE = {"interest", "honest", "suggest", "request", "forest", "modest", "protest", "harvest", "contest",
                   "invest", "digest", "arrest", "manifest", "earnest", "guest", "rest", "test", "west", "nest", "chest",
                   "lest", "pest", "vest", "quest", "latest"}
I_FORMS = {"i", "i'm", "i've", "i'll", "i'd"}


def clean(w):
    return re.sub(r"[^\w']", "", w).lower()


def proper_names(W):
    """Words the transcript capitalises inside a sentence and never writes in lower case: names, wherever they stand."""
    upper, lower = set(), set()
    for k, w in enumerate(W):
        c = clean(w["w"])
        if c and not w["w"][:1].isupper():
            lower.add(c)
        elif c and k and not W[k - 1].get("eos"):
            upper.add(c)
    return upper - lower - I_FORMS


def flat_reason(words, names=frozenset()):
    """What in `words` ([(text, starts a sentence)]) keeps an opening from being flat, or None. `names` are the
    transcript's proper_names()."""
    for text, starts in words:
        c = clean(text)
        if re.search(r"\d", text) or c in NUMBERS:
            return f"a number ('{text}')"
        if text.rstrip("\"')”’").endswith("?"):
            return f"a question ('{text}')"
        if c in NEGATIONS or c.endswith("n't"):
            return f"a negation ('{text}')"
        if c in SUPERLATIVES or (len(c) > 5 and c.endswith("est") and c not in NOT_SUPERLATIVE):
            return f"a superlative ('{text}')"
        if text[:1].isupper() and c not in I_FORMS and (not starts or c in names):
            return f"a name ('{text}')"
    return None


def layer_text(c):
    layer = c.get("layer")
    return (layer.get("text") if isinstance(layer, dict) else layer) or ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("candidates")
    ap.add_argument("--words")
    ap.add_argument("--md")
    ap.add_argument("--profile", help="gate the openings under this profile; default: brief.json's, else calm")
    ap.add_argument("--min", type=float, help="seconds: LENGTH warns under this (default: brief.json's length)")
    ap.add_argument("--max", type=float, help="seconds: LENGTH warns over this (default: brief.json's length)")
    ap.add_argument("--video", help="the recording whose first frames are scored (default: project.json's primary)")
    args = ap.parse_args()

    cpath = Path(args.candidates)
    cands = json.loads(cpath.read_text())
    wpath = Path(args.words) if args.words else cpath.parent / "transcript.words.json"
    W = json.loads(wpath.read_text())["words"]
    brief = cpath.parent / "brief.json"
    brief = json.loads(brief.read_text()) if brief.is_file() else {}
    try:
        profile = profiles.known(args.profile or brief.get("profile") or "calm", profiles.PROFILES, "profile")
    except profiles.ProfileError as e:
        print(e, file=sys.stderr)
        raise SystemExit(2) from None
    span = list(brief.get("length") or [None, None])
    span = [args.min if args.min is not None else span[0], args.max if args.max is not None else span[1]]
    op = profiles.value(profile, "opening") or {}
    gate = "slow" in op
    video = args.video
    if gate and not video and (cpath.parent / "project.json").is_file():
        video = json.loads((cpath.parent / "project.json").read_text()).get("primary")
    settings = {k: v for k, v in cut_settings({"profile": profile}).items() if k != "min_run"}
    names = proper_names(W) if gate else set()
    if gate:
        print(f"openings gated under `{profile}`" + (f"; first frames read from {video}" if video else
                                                     "; no recording, so no first frames (--video)"))

    lines_md = ["# Candidates\n"]
    used = {}
    for c in cands:
        segs = resolve(c["edit"], W, None, c.get("cut", []), check_audio=False, **settings)
        dur = sum(s["b"] - s["a"] for s in segs)
        idx = [k for s in segs for k in range(s["w"][0], s["w"][1] + 1)]
        text = [W[k]["w"] for k in idx]
        first_end = next((n for n, k in enumerate(idx) if W[k].get("eos")), len(idx) - 1)
        first = " ".join(text[:first_end + 1])
        last_start = max((n + 1 for n, k in enumerate(idx[:-1]) if W[k].get("eos")), default=0)
        last = " ".join(text[last_start:])
        warn = []
        if clean(text[0]) in OPENERS:
            warn.append(f"OPENER '{text[0]}'")
        early = [clean(t) for t in text[:6]]
        if any(p in PRONOUNS for p in early) and not re.search(r"[A-Z][a-z]+ [A-Z][a-z]+", first):
            warn.append("DANGLING? check who/what the first sentence refers to")
        if re.search(r"[,;:]$", text[-1]) or clean(text[-1]) in OPENERS:
            warn.append(f"TAIL ends on '{text[-1]}'")
        doubt = [W[k]["w"] for k in idx if W[k].get("?")]
        if doubt:
            warn.append(f"DOUBT {len(doubt)}: {' '.join(doubt[:8])}")
        for f in c.get("format", ["9x16"]):
            if dur > CEILING.get(f, 600):
                warn.append(f"LENGTH {dur:.0f}s > {CEILING[f]}s for {f}")
        lo, hi = span
        if (lo is not None and dur < lo) or (hi is not None and dur > hi):
            rng = f"{lo:g} to {hi:g} s" if None not in span else f"{lo:g} s or more" if lo is not None else f"{hi:g} s or less"
            warn.append(f"LENGTH {dur:.0f}s outside the {rng} the brief names")
        ov = [o for o, ks in used.items() if len(set(ks) & set(idx)) > 0.3 * len(idx)]
        if ov:
            warn.append(f"OVERLAP with {', '.join(ov)}")
        used[c["id"]] = idx
        opening = gate_opening(c, segs, W, op, video, profile, warn, names) if gate else None
        c["_resolved"] = {"duration": round(dur, 1), "segments": len(segs), "first": first, "last": last, "warnings": warn}
        if opening:
            c["_resolved"]["opening"] = opening

        m, s = divmod(int(round(dur)), 60)
        print(f"\n{c['id']}  {c.get('title', '')}  ({m}:{s:02d}, {len(segs)} segments)")
        print(f"  first: {first}")
        print(f"  last:  {last}")
        if opening:
            print(f"  opening: {opening['sentence']} ({opening['seconds']:.1f} s, {opening['words']} words"
                  + (f"; first frame {opening['firstFrame']:.2f}" if opening.get("firstFrame") is not None else "") + ")")
            print(f"  layer: {layer_text(c).replace(chr(10), ' / ') or '-'}  ({c.get('hookFamily') or 'no hookFamily'})")
        for w in warn:
            print(f"  ! {w}")
        lines_md.append(f"## {c['id']}: {c.get('title', '')} ({m}:{s:02d})\n")
        lines_md.append(f"- hook: \"{c.get('hook', first)}\"\n- first: {first}\n- last: {last}\n"
                        + (f"- opening: {opening['sentence']}\n- layer: {layer_text(c).replace(chr(10), ' / ')}\n"
                           f"- hookFamily: {c.get('hookFamily', '')}\n"
                           if opening else "")
                        + "".join(f"- **{w}**\n" for w in warn) + (f"- why: {c['why']}\n" if c.get("why") else "") + "\n")
    cpath.write_text(json.dumps(cands, indent=2, ensure_ascii=False))
    md = Path(args.md) if args.md else cpath.with_suffix(".md")
    md.write_text("".join(lines_md))
    print(f"\n{len(cands)} candidates -> {md}")


def gate_opening(c, segs, W, op, video, profile, warn, names):
    """The opening's gates (DESIGN.md 4.1 item 3, 4.3 item 1) on the words that play first; appends to `warn` and
    returns what was measured."""
    off, played = 0.0, []
    for s in segs:
        for k in range(s["w"][0], s["w"][1] + 1):
            played.append((k, off + max(W[k]["s"] - s["a"], 0.0), off + max(W[k]["e"] - s["a"], 0.0)))
        off += s["b"] - s["a"]
    end = next((n for n, (k, _, _) in enumerate(played) if W[k].get("eos")), len(played) - 1)
    sentence = played[:end + 1]
    seconds = sentence[-1][2] - sentence[0][1]
    most_s, most_w = op["slow"]
    if seconds > most_s or len(sentence) > most_w:
        warn.append(f"OPEN-SLOW the first sentence runs {seconds:.1f} s and {len(sentence)} words (past {most_s:g} s or "
                    f"{most_w} words)")
    window = [(n, k) for n, (k, t, _) in enumerate(played) if t < op["flatWindow"]]
    heard = [(W[k]["w"], n == 0 or bool(W[played[n - 1][0]].get("eos"))) for n, k in window]
    reason = flat_reason(heard, names)
    if reason is None:
        warn.append(f"OPEN-FLAT the first {op['flatWindow']:g} s (\"{' '.join(w for w, _ in heard)}\") hold no number, "
                    f"name, question, negation or superlative: look again")
    layer = layer_text(c)
    row = profiles.value(profile, "titles") or profiles.TITLES
    share = titles.repeat_share(layer, [W[k]["w"] for k, t, _ in played if t < row["opening"]])
    if not titles.tokens(layer):
        warn.append("NO-LAYER no line for the first frame (`layer`)")
    elif share >= row["repeat"]:
        warn.append(f"NO-LAYER {share:.0%} of the line's words are the first {row['opening']:g} s spoken, in order, "
                    "so it adds nothing the footage lacks")
    opening = c.get("opening") or {}
    if opening.get("words") and played[0][0] != opening["words"][0]:
        warn.append(f"OPENING the edit starts on #{played[0][0]}, not on the opening's #{opening['words'][0]}")
    out = {"sentence": " ".join(W[k]["w"] for k, _, _ in sentence), "seconds": round(seconds, 2), "words": len(sentence),
           "flat": reason is None, "lift": reason}
    if video and op.get("firstFrame") is not None:
        from cutroom import firstframe

        frames = firstframe.opening(video, segs[0]["a"], profile)
        if frames:
            out["firstFrame"] = frames[0]["score"]
            out["firstSecond"] = [f["score"] for f in frames]
            if frames[0]["score"] < op["firstFrame"]:
                warn.append(f"FIRST-FRAME {frames[0]['score']:.2f}, under {op['firstFrame']:g}: "
                            f"{firstframe.why(frames[0])}; open on a line whose first frame holds a face")
    return out


if __name__ == "__main__":
    main()
