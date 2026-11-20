"""cutroom voice (cutroom/voice.py): the script's words with the times of the sound, the draft from the Mac's `say`, the
real voice from ElevenLabs with its request stitching, the check by ear, the cache by content, `find`, the voice
changer, the isolator, exit code 3 without the key and the spine `cutroom plan` reads.

No test reaches the network: `voice.fetch` is replaced by the answers in tests/fixtures/voice/, written in the shape
ElevenLabs' API reference gives (text to speech with timestamps, the model list, the shared voice library) with the
field names its live library search returned on 19 November 2026. Their sound is the Mac's `say` encoded as MP3,
with each character timed by the transcriber (work/step13-voice/fixtures.py). Most tests replace the transcriber with
`Ear`, which hears what it is told; one test runs the real one on the draft.
"""
import contextlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

import soundfile as sf

from cutroom import plan as plan_schema
from cutroom import profiles, voice
from tests.fixture import FIXTURES

ROOT = Path(__file__).resolve().parent.parent
ANSWERS = FIXTURES / "voice"
LINE_A = "In eighteen fifty-nine, a wooden box did it in seconds."
LINE_B = "Monet painted light on water."
NAMES = {"Monet": "Mo-nay"}
NARRATOR = "VoiceAda0000000000001"
ASK = 'hydra key elevenlabs --for "to speak this video\'s narration"'


class Network:
    """voice.fetch's stand-in: the recorded answer for each request, every request kept as (method, url, headers,
    body). Text to speech answers line A's recording for a text that starts with "In", else line B's."""

    def __init__(self, answers=None):
        self.asked, self.answers, self.n = [], answers or {}, 0

    def __call__(self, url, method="GET", headers=None, data=None, timeout=None):
        self.asked.append((method, url, headers or {}, data))
        path = urllib.parse.urlparse(url).path
        if path in self.answers:
            return {}, self.answers[path]
        if path == "/v1/models":
            return {}, (ANSWERS / "models.json").read_bytes()
        if path == "/v1/shared-voices":
            return {}, (ANSWERS / "shared-voices.json").read_bytes()
        if path.endswith("/with-timestamps"):
            self.n += 1
            text = json.loads(data)["text"]
            name = "a" if text.startswith("In") else "b"
            return {"request-id": f"req-{self.n}", "character-cost": str(len(text))}, \
                (ANSWERS / f"with-timestamps-{name}.json").read_bytes()
        if path.startswith("/v1/voice-changer/"):
            return {"request-id": "req-changer"}, (ANSWERS / "voice-changer.mp3").read_bytes()
        if path == "/v1/audio-isolation":
            return {"request-id": "req-isolator"}, (ANSWERS / "audio-isolation.mp3").read_bytes()
        raise AssertionError(f"no recorded answer for {method} {path}")

    def posts(self):
        return [(url, json.loads(data) if data and data[:1] == b"{" else data) for m, url, _, data in self.asked
                if m == "POST"]


class Ear:
    """voice.hear's stand-in: hears the next text it is given (the last one again when they run out), its words spread
    evenly over the sound."""

    def __init__(self, *texts):
        self.texts, self.heard = list(texts), []

    def __call__(self, x, prompt="", language="auto"):
        text = self.texts.pop(0) if len(self.texts) > 1 else self.texts[0]
        self.heard.append(text)
        words, end = text.split(), len(x) / voice.SR
        step = (end - 0.2) / len(words)
        return [{"w": w, "s": 0.1 + k * step, "e": 0.1 + (k + 1) * step} for k, w in enumerate(words)]


def project(folder, lines=((LINE_A, None), (LINE_B, 0.5)), names=NAMES, narrator=NARRATOR, profile="story"):
    """A project folder with a brief and a plan whose spine is the voice; returns the folder."""
    folder.mkdir(parents=True, exist_ok=True)
    script = [{"id": f"l{k + 1}", "text": t, **({"pause": p} if p is not None else {})} for k, (t, p) in enumerate(lines)]
    v = {"script": script, "names": names}
    if narrator:
        v["narrator"] = {"id": narrator, "name": "Ada - Warm Documentary Narrator", "chosen": "2026-11-19"}
    words = sum(len(voice.script_words(t)) for t, _ in lines)
    (folder / "plan.json").write_text(json.dumps({"id": "story", "job": "make", "profile": profile, "spine": "voice",
                                                  "voice": v, "edit": [{"words": [0, words - 1], "keepPauses": True}]}))
    (folder / "brief.json").write_text(json.dumps({"job": "make", "profile": profile, "language": "en"}))
    return folder


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.env = {"HOME": str(self.tmp / "home"), voice.KEY: "a-test-key"}

    def run_voice(self, *args, network=None, ear=None, env=None, as_json=False):
        """voice.run in this process: (exit code, what it printed, the network)."""
        network = network or Network()
        out = io.StringIO()
        with mock.patch.dict(os.environ, {**self.env, **(env or {})}), mock.patch.object(voice, "fetch", network), \
                mock.patch.object(voice, "hear", ear or Ear(LINE_A, LINE_B)), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(out):
            code = voice.run([str(a) for a in args], as_json)
        return code, out.getvalue(), network


# ---------------------------------------------------------------- words as they are said

class Words(unittest.TestCase):
    def test_numbers_are_read_as_they_are_said(self):
        self.assertEqual(voice.readings("90%"), [["ninety", "percent"]])
        self.assertIn(["eighteen", "fifty", "nine"], voice.readings("1859,"))
        self.assertIn(["one", "thousand", "eight", "hundred", "fifty", "nine"], voice.readings("1859,"))
        self.assertEqual(voice.readings("21st"), [["twenty", "first"]])
        self.assertEqual(voice.readings("3.5"), [["three", "point", "five"]])
        self.assertIn(["nineteen", "nineties"], voice.readings("1990s"))
        self.assertEqual(voice.readings("didn’t"), [["didn't"]])
        self.assertEqual(voice.readings("—"), [[]])

    def test_a_transcript_written_in_digits_equals_the_script_written_as_said(self):
        words = voice.script_words("In eighteen fifty-nine, ninety percent of painters — he said — failed.")
        heard = [{"w": w, "s": k, "e": k + 1} for k, w in enumerate("In 1859, 90% of painters, he said, failed.".split())]
        self.assertEqual(voice.compare(words, heard, {})[0], [])

    def test_a_misheard_word_is_named(self):
        words = voice.script_words("The poet called it a refuge.")
        heard = [{"w": w, "s": k, "e": k + 1} for k, w in enumerate("The post called it refuge.".split())]
        self.assertEqual(voice.compare(words, heard, {})[0], ["heard 'post' for 'poet'", "did not hear 'a'"])

    def test_a_name_is_sent_as_it_is_said_and_heard_either_way(self):
        words = voice.script_words(LINE_B)
        self.assertEqual(voice.sent_text(words, NAMES), ("Mo-nay painted light on water.",
                                                          [(0, 6), (7, 14), (15, 20), (21, 23), (24, 30)]))
        for heard in ("Monet painted light on water.", "Mo nay painted light on water."):
            with self.subTest(heard=heard):
                ws = [{"w": w, "s": k, "e": k + 1} for k, w in enumerate(heard.split())]
                self.assertEqual(voice.compare(words, ws, NAMES)[0], [])

    def test_the_characters_fold_into_the_scripts_words(self):
        answer = json.loads((ANSWERS / "with-timestamps-b.json").read_text())
        words = voice.script_words(LINE_B)
        sent, spans = voice.sent_text(words, NAMES)
        times = voice.times_from_characters(words, spans, sent, answer["alignment"], 3.0)
        a = answer["alignment"]
        self.assertEqual(times[0], [a["character_start_times_seconds"][0], a["character_end_times_seconds"][5]])
        self.assertEqual(times[-1][1], a["character_end_times_seconds"][-2])  # the "r" of "water", not the full stop
        self.assertTrue(all(s < e <= nxt for (s, e), (nxt, _) in zip(times, times[1:])))


class Spine(unittest.TestCase):
    def test_the_spine_chooses_the_words_and_the_sound(self):
        source = {"video": "talk.mp4", "words": "work/talk/transcript.words.json"}
        self.assertEqual(voice.spine_words({"spine": "voice", "source": source}), "voice.words.json")
        self.assertEqual(voice.spine_words({"source": source}), source["words"])
        self.assertEqual(voice.spine_words({"spine": "source", "source": source}), source["words"])
        self.assertEqual(voice.spine_sound({"spine": "voice"}, Path("/p/voice.words.json")), {"audio": "/p/voice.wav"})
        self.assertEqual(voice.spine_sound({"source": source}, Path("/p/x.json")), source)

    def test_the_plans_voice_fields(self):
        p = json.loads(json.dumps({"spine": "voice", "voice": {"script": [{"id": "l1", "text": "x", "pause": 0.3}],
                                   "names": {}, "narrator": {"id": "v", "name": "n", "chosen": "2026-11-19"},
                                   "settings": {"speed": 1.0}, "synthetic": True}}))
        self.assertEqual(plan_schema.check(p), [])
        p["voice"]["script"][0]["pase"] = 0.3
        self.assertEqual(plan_schema.check(p), ["`voice.script[0].pase` is not a field of a plan; did you mean "
                                                "`voice.script[0].pause`"])

    def test_calm_has_no_narrator_and_story_has_the_rows(self):
        self.assertIsNone(profiles.value("calm", "voice"))
        self.assertIsNone(profiles.value("talk", "voice"))
        for p in ("story", "ad", "promo"):
            row = profiles.value(p, "voice")
            self.assertEqual((row["level"], row["tries"], row["format"]), (-20, 3, "mp3_44100_192"), p)


# ---------------------------------------------------------------- the real voice, through recorded answers

class RealVoice(Base):
    def test_each_line_is_spoken_with_its_word_times_and_stitched_to_the_line_before(self):
        d = project(self.tmp / "story")
        code, out, net = self.run_voice(d)
        self.assertEqual(code, 0, out)
        x, sr = sf.read(d / "voice.wav")
        self.assertEqual((sr, x.ndim), (48000, 1))
        made = json.loads((d / "voice.words.json").read_text())
        script = [*voice.script_words(LINE_A), *voice.script_words(LINE_B)]
        self.assertEqual([w["w"] for w in made["words"]], script)
        self.assertEqual([w["i"] for w in made["words"]], list(range(len(script))))
        starts = [w["s"] for w in made["words"]]
        self.assertEqual(starts, sorted(starts))
        self.assertGreaterEqual(starts[0], profiles.NARRATION["lead"])
        self.assertLessEqual(made["words"][-1]["e"], len(x) / sr)
        self.assertEqual(made["voice"], {"by": "elevenlabs", "voice": NARRATOR, "model": "eleven_v4",
                                         "day": made["voice"]["day"], "name": "Ada - Warm Documentary Narrator"})
        self.assertTrue(json.loads((d / "plan.json").read_text())["voice"]["synthetic"])
        # the requests: the model list, then each line with the format, the settings and the line before it
        self.assertEqual([m for m, *_ in net.asked], ["GET", "POST", "POST"])
        self.assertTrue(all(h.get("xi-api-key") == "a-test-key" for _, _, h, _ in net.asked))
        (url_a, a), (url_b, b) = net.posts()
        self.assertIn(f"/v1/text-to-speech/{NARRATOR}/with-timestamps?output_format=mp3_44100_192", url_a)
        self.assertEqual((a["text"], a["model_id"], a["voice_settings"]), (LINE_A, "eleven_v4",
                                                                           profiles.NARRATION["settings"]))
        self.assertNotIn("previous_request_ids", a)
        self.assertEqual((b["text"], b["previous_request_ids"]), ("Mo-nay painted light on water.", ["req-1"]))
        # a word's time is its first character's in the sound, moved by the lead and the line's trim
        line = made["lines"][0]
        answer = json.loads((ANSWERS / "with-timestamps-a.json").read_text())["alignment"]
        wooden = next(w for w in made["words"] if w["w"] == "wooden")
        at = "".join(answer["characters"]).index("wooden")
        self.assertAlmostEqual(wooden["s"], line["from"] + answer["character_start_times_seconds"][at] - line["trim"][0],
                               places=2)
        self.assertAlmostEqual(made["lines"][1]["from"] - made["lines"][0]["to"], profiles.NARRATION["pause"], places=2)
        self.assertIn("eleven_v4", out)

    def test_a_second_run_costs_nothing_and_a_changed_line_costs_that_line_alone(self):
        d = project(self.tmp / "story")
        self.run_voice(d)
        first = (d / "voice.wav").read_bytes()
        code, out, net = self.run_voice(d)
        self.assertEqual((code, net.posts()), (0, []), out)
        self.assertEqual((d / "voice.wav").read_bytes(), first)
        self.assertIn("0 characters sent this run", out)
        plan = json.loads((d / "plan.json").read_text())
        plan["voice"]["script"][1]["text"] = "Monet painted light on the water."
        (d / "plan.json").write_text(json.dumps(plan))
        code, out, net = self.run_voice(d, ear=Ear("Monet painted light on the water."))
        self.assertEqual(code, 0, out)
        self.assertEqual([b["text"] for _, b in net.posts()], ["Mo-nay painted light on the water."])
        self.assertEqual(len(list((d / "voice").glob("*.mp3"))), 3)

    def test_a_line_that_differs_is_made_again(self):
        d = project(self.tmp / "story")
        ear = Ear("In 1859, a wooden fox did it in seconds.", LINE_A, LINE_B)
        code, out, net = self.run_voice(d, ear=ear)
        self.assertEqual(code, 0, out)
        self.assertEqual([b["text"] for _, b in net.posts()], [LINE_A, LINE_A, "Mo-nay painted light on water."])
        kept = next(r for r in map(lambda f: json.loads(f.read_text()), (d / "voice").glob("*.json")) if r["line"] == "l1")
        self.assertEqual([t["differs"] for t in kept["tries"]], [["heard 'fox' for 'box'"], []])
        self.assertEqual((kept["characters"], kept["charged"]), (2 * len(LINE_A), 2 * len(LINE_A)))

    def test_a_line_that_differs_three_times_is_a_warning_with_exit_code_4(self):
        d = project(self.tmp / "story")
        ear = Ear(*["In 1859, a wooden fox did it in seconds."] * 3, LINE_B)
        code, out, net = self.run_voice(d, ear=ear)
        self.assertEqual(code, 4, out)
        self.assertEqual(len(net.posts()), profiles.NARRATION["tries"] + 1)
        self.assertRegex(out, r"line l1 differs from the script after 3 makes: heard 'fox' for 'box'")
        code, out, net = self.run_voice(d, ear=Ear(LINE_B))
        self.assertEqual((code, net.posts()), (4, []), out)
        self.assertIn("line l1 differs from the script", out)

    def test_request_stitching_carries_three_young_ids_where_the_model_allows_it(self):
        m = voice.Maker.__new__(voice.Maker)
        now = time.time()
        m.model, m.records = "eleven_v4", {k: {"request": f"r{k}", "made": now} for k in range(5)}
        self.assertEqual(m.previous(5), ["r2", "r3", "r4"])
        self.assertEqual(m.previous(0), [])
        m.records[3]["made"] = now - voice.STITCH_AGE - 1
        self.assertEqual(m.previous(5), ["r2", "r4"])
        m.model = "eleven_v3"
        self.assertEqual(m.previous(5), [])

    def test_wrong_calls(self):
        code, out, _ = self.run_voice(project(self.tmp / "a", narrator=None))
        self.assertEqual(code, 2)
        self.assertIn("voice.narrator.id", out)
        code, out, _ = self.run_voice(project(self.tmp / "b", profile="talk"))
        self.assertEqual(code, 2)
        self.assertIn("`talk` has no narrator", out)
        code, out, _ = self.run_voice(self.tmp / "nothing")
        self.assertEqual(code, 2)
        bad = project(self.tmp / "c")
        plan = json.loads((bad / "plan.json").read_text())
        plan["voice"]["script"][1]["id"] = "l1"
        (bad / "plan.json").write_text(json.dumps(plan))
        self.assertEqual(self.run_voice(bad)[0], 2)

    def test_the_json_report(self):
        d = project(self.tmp / "story")
        code, out, _ = self.run_voice(d, as_json=True)
        r = json.loads(out)
        self.assertEqual((r["verb"], r["exit"], r["by"]["by"], len(r["lines"])), ("voice", 0, "elevenlabs", 2))
        self.assertIn(str((d / "voice.wav").resolve()), r["files"])


class MissingKey(Base):
    def test_without_the_key_the_draft_speaks_and_the_verb_ends_with_code_3(self):
        d = project(self.tmp / "story")
        code, out, net = self.run_voice(d, env={voice.KEY: ""})
        self.assertEqual(code, 3, out)
        self.assertEqual(net.asked, [])
        self.assertIn(ASK, out)
        made = json.loads((d / "voice.words.json").read_text())
        self.assertEqual(made["voice"]["by"], "say")
        self.assertEqual([w["w"] for w in made["words"]], [*voice.script_words(LINE_A), *voice.script_words(LINE_B)])
        self.assertTrue((d / "voice.wav").is_file())
        r = json.loads(self.run_voice(d, env={voice.KEY: ""}, as_json=True)[1])
        self.assertEqual((r["exit"], r["missing"]), (3, [{"key": voice.KEY, "ask": ASK}]))

    def test_draft_asks_for_no_key(self):
        code, out, net = self.run_voice(project(self.tmp / "story"), "--draft")
        self.assertEqual((code, net.asked), (0, []), out)
        self.assertNotIn("hydra key", out)


@unittest.skipUnless(shutil.which("whisper-cli") and shutil.which("say") and
                     (ROOT / "models" / "ggml-large-v3-turbo-q8_0.bin").exists(), "needs whisper-cli, say and the model")
class DraftHeard(unittest.TestCase):
    def test_the_draft_is_timed_by_the_transcriber_and_heard_as_written(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = project(Path(tmp) / "story", lines=(("Then a wooden box did it in seconds.", None),
                                                    ("Painting didn't die.", None)), names={})
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = voice.run([str(d), "--draft"], False)
            self.assertEqual(code, 0, out.getvalue())
            made = json.loads((d / "voice.words.json").read_text())
            self.assertEqual(made["agreement"], 1.0)
            self.assertEqual([w["w"] for w in made["words"]],
                             "Then a wooden box did it in seconds. Painting didn't die.".split())
            dur = sf.info(str(d / "voice.wav")).duration
            for w, nxt in zip(made["words"], made["words"][1:] + [{"s": dur}]):
                self.assertTrue(0 < w["s"] < w["e"] <= nxt["s"] + 1e-3, w)
            self.assertTrue(made["words"][3].get("eos") is None and made["words"][7]["eos"])


# ---------------------------------------------------------------- find, the voice changer, the isolator

class Find(Base):
    def test_find_lists_the_voices_and_warns(self):
        code, out, net = self.run_voice("find", "warm documentary narrator", as_json=True)
        r = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual([v["voice_id"] for v in r["voices"]], [NARRATOR, "VoiceBram000000000002", "VoiceCleo000000000003"])
        self.assertEqual(r["voices"][0]["verified"], ["eleven_multilingual_v2", "eleven_v4"])
        q = urllib.parse.parse_qs(urllib.parse.urlparse(net.asked[0][1]).query)
        self.assertEqual((q["search"], q["language"], q["page_size"]), (["warm documentary narrator"], ["en"], ["10"]))
        self.assertEqual(len(r["warnings"]), 2)
        self.assertRegex(r["warnings"][0], r"^Bram .*charges a rate of its own \(2\.0 times")
        self.assertRegex(r["warnings"][1], r"^Cleo .*no notice period")

    def test_find_warns_where_a_voice_is_set_to_stop(self):
        answer = json.loads((ANSWERS / "shared-voices.json").read_text())
        answer["voices"][0]["sharing"] = {"disable_at_unix": 1798675200}
        net = Network({"/v1/shared-voices": json.dumps(answer).encode()})
        code, out, _ = self.run_voice("find", "warm", network=net)
        self.assertIn("Ada - Warm Documentary Narrator (VoiceAda0000000000001): its owner has set it to stop on "
                      "2026-12-31", out)
        self.assertIn("stops 2026-12-31", out)

    def test_find_without_the_key(self):
        code, out, net = self.run_voice("find", "warm", env={voice.KEY: ""})
        self.assertEqual((code, net.asked), (3, []))
        self.assertIn(ASK, out)


class Changer(Base):
    def test_a_performed_read_becomes_the_narrators_voice_and_is_kept(self):
        d = project(self.tmp / "story")
        read = ANSWERS / "audio-isolation.mp3"
        code, out, net = self.run_voice("--from", read, "--dir", d)
        self.assertEqual(code, 0, out)
        out_wav = d / "audio-isolation.voice.wav"
        self.assertEqual(sf.info(str(out_wav)).samplerate, 48000)
        (url, body), = net.posts()
        self.assertIn(f"/v1/voice-changer/{NARRATOR}?output_format=mp3_44100_192", url)
        self.assertIn(b'name="model_id"\r\n\r\neleven_multilingual_sts_v2', body)
        self.assertIn(b'name="audio"; filename="audio-isolation.mp3"', body)
        code, out, net = self.run_voice("--from", read, "--dir", d)
        self.assertEqual((code, net.posts()), (0, []))
        self.assertIn("(kept)", out)

    def test_the_voice_changer_needs_the_key(self):
        code, out, net = self.run_voice("--from", ANSWERS / "audio-isolation.mp3", "--dir", project(self.tmp / "s"),
                                        env={voice.KEY: ""})
        self.assertEqual((code, net.asked), (3, []))


class Isolator(Base):
    def test_isolate_with_the_key(self):
        src = self.tmp / "clip.mp3"
        shutil.copy(ANSWERS / "voice-changer.mp3", src)
        code, out, net = self.run_voice("isolate", src)
        self.assertEqual(code, 0, out)
        (url, body), = net.posts()
        self.assertTrue(url.endswith("/v1/audio-isolation"))
        self.assertIn(b'name="audio"; filename="sound.wav"', body)
        self.assertEqual(sf.info(str(self.tmp / "clip.voice.wav")).samplerate, 48000)

    def test_without_the_key_the_rnn_chain_cleans_it_and_the_verb_ends_with_code_3(self):
        src = self.tmp / "clip.mp3"
        shutil.copy(ANSWERS / "voice-changer.mp3", src)
        code, out, net = self.run_voice("isolate", src, env={voice.KEY: ""})
        self.assertEqual((code, net.asked), (3, []), out)
        self.assertEqual(sf.info(str(self.tmp / "clip.voice.wav")).samplerate, 48000)
        self.assertIn("rnn chain", out)
        self.assertIn('hydra key elevenlabs --for "to speak this video\'s narration"', out)


# ---------------------------------------------------------------- the spine, through the command

class Command(Base):
    def test_cutroom_plan_reads_the_narrations_words(self):
        d = project(self.tmp / "story")
        self.assertEqual(self.run_voice(d)[0], 0)
        env = {**os.environ, "CLAUDE_CONFIG_DIR": str(self.tmp / "claude")}
        r = subprocess.run([str(ROOT / "cli" / "cutroom"), "plan", str(d / "plan.json")], capture_output=True, text=True,
                           env=env, timeout=300)
        # Two lines run far under a story's 25 to 50 s, which `cutroom plan` says of a make plan (cutroom/make.py).
        self.assertEqual(r.returncode, 4, r.stderr)
        self.assertIn("under `story` it runs 25 to 50 s", r.stdout)
        plan = json.loads((d / "plan.json").read_text())
        made = json.loads((d / "voice.words.json").read_text())["words"]
        (seg,) = plan["segments"]
        self.assertEqual(seg["w"], [0, len(made) - 1])
        self.assertTrue(seg["a"] < made[0]["s"] and seg["b"] > made[-1]["e"])
        self.assertIn("In eighteen fifty-nine, a wooden box did it in seconds. Monet painted light on water.", r.stdout)

    def test_the_verb_is_in_the_command(self):
        env = {**os.environ, "CLAUDE_CONFIG_DIR": str(self.tmp / "claude")}
        r = subprocess.run([str(ROOT / "cli" / "cutroom"), "voice", str(self.tmp)], capture_output=True, text=True,
                           env=env, timeout=120)
        self.assertEqual(r.returncode, 2)
        self.assertIn("holds no plan.json", r.stderr)


if __name__ == "__main__":
    unittest.main()
