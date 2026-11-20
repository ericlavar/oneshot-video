"""cutroom titles: each of the five checks fails and passes on made-up lines over the fixture's transcripts; the
reader's folder holds only the viewer and the lines, with its key outside; two candidates with the same words are
named in a warning; three are kept; the post copy keeps each placement's size; the cover's line sits inside the grid's
centre. The check of build/plan.md step 11: a title whose `pays` range is outside the edit fails."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from cutroom import profiles as P
from cutroom import titles as T
from tests.fixture import FIXTURES, clip

ROOT = Path(__file__).resolve().parent.parent


def context(name, **plan_fields):
    """A Context over a fixture's plan and transcript, under `talk` unless the fields say otherwise."""
    plan = {**json.loads((FIXTURES / f"{name}.plan.json").read_text()), "profile": "talk", **plan_fields}
    words = json.loads((FIXTURES / f"{name}.words.json").read_text())["words"]
    return T.Context(plan, words, plan.get("placements", ["shorts", "linkedin"]))


def line(text, goes="title", search=None, pays=None, family="claim"):
    return {"id": "x", "family": family, "goes": goes, "text": text, "search": search or [text.split()[0]],
            "pays": pays or [0, 12]}


class Paid(unittest.TestCase):
    """The talk's edit plays words 0 to 31 and 70 to 102; the stream's plays 0 to 33."""

    def test_a_pays_range_inside_the_edit_passes(self):
        self.assertEqual(T.check_paid(line("A dance between youth and wisdom", pays=[0, 12]), context("talk")), [])

    def test_a_pays_range_outside_the_edit_fails(self):
        why = T.check_paid(line("Throw your cap and take a million photos", pays=[42, 56]), context("talk"))
        self.assertIn("its `pays` [42, 56] lies outside the edit: words 42 to 56 do not play", why)

    def test_a_pays_range_that_runs_past_the_edit_fails(self):
        why = T.check_paid(line("Wisdom, then the things I've learned", pays=[17, 41]), context("talk"))
        self.assertEqual(why, ["its `pays` [17, 41] lies outside the edit: words 32 to 41 do not play"])

    def test_a_word_the_plan_cuts_may_sit_inside_the_range(self):
        cx = context("talk", cut=[5])
        self.assertEqual(T.check_paid(line("A dance between youth and wisdom", pays=[0, 12]), cx), [])
        self.assertNotIn(5, cx.plays)

    def test_a_line_that_quotes_words_the_plan_cuts_fails(self):
        cx = context("talk", cut=[8, 9, 10, 11, 12])
        why = T.check_paid(line("A dance between youth and wisdom", pays=[0, 12]), cx)
        self.assertEqual(why, ["it quotes words 8 to 12, which the plan's `cut` takes out"])

    def test_no_pays_range_fails(self):
        self.assertEqual(T.check_paid({**line("Youth and wisdom"), "pays": None}, context("talk")),
                         ["names no `pays` range [first, last] of word indices"])

    def test_a_number_is_said_in_its_range(self):
        cx = context("stream")
        self.assertEqual(T.check_paid(line("One year and 13 days ago", pays=[23, 28]), cx), [])
        self.assertEqual(T.check_paid(line("Thirteen days ago she lost Dave", pays=[23, 33]), cx), [])

    def test_a_number_not_said_fails(self):
        cx = context("stream")
        self.assertEqual(T.check_paid(line("Two years ago she lost Dave", pays=[23, 33]), cx),
                         ["the number 2 is not said in words 23 to 33"])
        self.assertEqual(T.check_paid(line("13 days ago she lost Dave", pays=[29, 33]), cx),
                         ["the number 13 is not said in words 29 to 33"])

    def test_a_name_spelt_as_the_captions_spell_it_passes(self):
        self.assertEqual(T.check_paid(line("Her Berkeley robes and Dave", pays=[0, 33]), context("stream")), [])

    def test_a_name_spelt_otherwise_fails(self):
        cx = context("stream")
        self.assertEqual(T.check_paid(line("Her Berkely robes", pays=[0, 22]), cx), ["`Berkely` is spelt `Berkeley` in the captions"])
        self.assertEqual(T.check_paid(line("Losing dave", pays=[29, 33]), cx), ["`dave` is spelt `Dave` in the captions"])

    def test_the_captions_fixes_are_how_a_name_is_spelt(self):
        cx = context("stream", captions={"fixes": {"33": "Dave Goldberg."}})
        self.assertEqual(T.check_paid(line("Losing Dave Goldberg", pays=[29, 33]), cx), [])
        self.assertEqual(T.check_paid(line("Losing Dave Goldburg", pays=[29, 33]), cx),
                         ["`Goldburg` is spelt `Goldberg` in the captions"])


class FrontLoaded(unittest.TestCase):
    def test_the_search_words_in_the_first_40_characters_pass(self):
        self.assertEqual(T.check_front(line("Commencement speeches: youth and wisdom", search=["commencement"]),
                                       context("talk")), [])

    def test_search_words_past_40_characters_fail(self):
        why = T.check_front(line("Someone comes up to be the voice of wisdom at a commencement",
                                 search=["commencement"]), context("talk"))
        self.assertEqual(why, ["`commencement` ends at character 60, past the first 40"])

    def test_search_words_missing_from_the_line_fail(self):
        self.assertEqual(T.check_front(line("Youth and wisdom", search=["graduation"]), context("talk")),
                         ["`graduation` is not in the line"])
        self.assertEqual(T.check_front({**line("Youth and wisdom"), "search": []}, context("talk")),
                         ["names no words a viewer would type (`search`)"])


class Sized(unittest.TestCase):
    def test_a_title_within_each_placement_passes(self):
        self.assertEqual(T.check_sized(line("A commencement address is a dance between youth and wisdom",
                                            search=["commencement"]), context("talk")), [])

    def test_a_title_past_100_characters_fails_on_shorts(self):
        text = "A commencement address " + "is meant to be a dance between youth and wisdom " * 2
        why = T.check_sized(line(text, search=["commencement"]), context("talk", placements=["shorts"]))
        self.assertEqual(why, [f"shorts: {len(text.strip())} characters, past the title's 100"])

    def test_youtube_wants_what_matters_in_the_first_50(self):
        why = T.check_sized(line("You provide the youth and someone else brings the wisdom", search=["wisdom"]),
                            context("talk", placements=["youtube"]))
        self.assertEqual(why, ["youtube: `wisdom` ends at character 56, past the first 50"])

    def test_metas_primary_text_holds_44_characters(self):
        cx = context("talk", placements=["reels-ad"])
        self.assertEqual(T.check_sized(line("A dance between youth and wisdom"), cx), [])
        text = "A commencement address is a dance between youth and wisdom"
        self.assertEqual(T.check_sized(line(text), cx), [f"reels-ad: {len(text)} characters, past the primary text's 44"])

    def test_linkedin_gives_a_post_150_characters_to_open_with(self):
        text = "Youth and wisdom " * 9 + "at a commencement"
        self.assertEqual(T.check_sized(line(text), context("talk", placements=["linkedin"])),
                         [f"linkedin: {len(text)} characters, past the 150 that open a post"])

    def test_x_carries_one_sentence(self):
        cx = context("talk", placements=["x"])
        self.assertEqual(T.check_sized(line("You provide the youth."), cx), [])
        self.assertEqual(T.check_sized(line("You provide the youth. Someone else brings wisdom."), cx),
                         ["x: 2 sentences, where its post carries 1"])

    def test_a_layer_holds_ten_words_on_two_lines(self):
        cx = context("talk")
        self.assertEqual(T.check_sized(line("Youth meets wisdom at a commencement", goes="layer"), cx), [])
        why = T.check_sized(line("A commencement address is meant to be a dance between youth and wisdom",
                                 goes="layer"), cx)
        self.assertIn("a layer holds 10 words; this holds 13", why)
        self.assertIn("it takes 4 lines of the sticker at 72 px inside the band, where 2 fit", why)

    def test_a_cover_holds_four_words(self):
        cx = context("talk")
        self.assertEqual(T.check_sized(line("Youth meets wisdom", goes="cover"), cx), [])
        self.assertEqual(T.check_sized(line("Where youth meets old wisdom", goes="cover"), cx),
                         ["a cover holds 4 words; this holds 5"])


class Adds(unittest.TestCase):
    """The talk's first 3 s say "A commencement address is meant to be a dance"."""

    def test_a_layer_that_repeats_the_spoken_opening_fails(self):
        why = T.check_adds(line("A commencement address is meant to be a dance", goes="layer"), context("talk"))
        self.assertEqual(len(why), 1)
        self.assertTrue(why[0].startswith("100% of its words are the first 3 s spoken, in order"))

    def test_a_changed_article_does_not_hide_a_repeat(self):
        self.assertTrue(T.check_adds(line("The commencement address is meant to be a dance", goes="layer"), context("talk")))

    def test_a_layer_that_says_what_the_footage_does_not_passes(self):
        self.assertEqual(T.check_adds(line("Sheryl Sandberg at Berkeley, a year after her loss", goes="layer"),
                                      context("talk")), [])

    def test_only_a_layer_is_judged(self):
        self.assertIsNone(T.check_adds(line("A commencement address is meant to be a dance"), context("talk")))


class Plain(unittest.TestCase):
    def test_a_plain_line_passes(self):
        self.assertEqual(T.check_plain(line("I tell you all the things I've learned in life!"), context("talk")), [])

    def test_a_word_in_capitals_fails(self):
        self.assertEqual(T.check_plain(line("The ONE thing I learned in life"), context("talk")),
                         ["`ONE` in capitals, where the recording does not spell it so"])

    def test_an_acronym_the_recording_spells_so_passes(self):
        cx = context("stream", captions={"fixes": {"21": "UC Berkeley"}})
        self.assertEqual(T.check_plain(line("Her UC Berkeley robes"), cx), [])

    def test_two_exclamation_marks_fail(self):
        self.assertEqual(T.check_plain(line("Throw your cap in the air!!"), context("talk")),
                         ["2 exclamation marks, where 1 is the most"])

    def test_a_phrase_meta_names_fails(self):
        self.assertEqual(T.check_plain(line("You won't believe what this commencement speaker said"), context("talk")),
                         ["`you won't believe` is a phrase Meta names as clickbait"])

    def test_a_request_for_a_like_or_a_comment_fails(self):
        self.assertEqual(T.check_plain(line("What did you learn in life? Comment below"), context("talk")),
                         ["asks for a like or a comment (`comment below`)"])


class Command(unittest.TestCase):
    """`cutroom titles` over the fixture's talk: the report, the reader's folder, its key and the three kept."""

    LINES = [
        {"id": "a", "family": "claim", "goes": "title", "text": "A commencement address is a dance between youth and wisdom",
         "search": ["commencement address"], "pays": [0, 12]},
        {"id": "b", "family": "number", "goes": "title", "text": "A million photos and a cap in the air",
         "search": ["photos"], "pays": [42, 56]},
        {"id": "c", "family": "stake", "goes": "layer", "text": "Commencement, not the speech you expect",
         "search": ["commencement"], "pays": [70, 102]},
        {"id": "d", "family": "contrast", "goes": "title", "text": "Today is different: no lessons from life",
         "search": ["Today"], "pays": [70, 102]},
        {"id": "e", "family": "question", "goes": "cover", "text": "What is youth for?",
         "search": ["youth"], "pays": [0, 16]},
    ]

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.plan = clip("talk", self.tmp)
        self.dir = self.plan.parent
        plan = json.loads(self.plan.read_text())
        self.plan.write_text(json.dumps({**plan, "profile": "talk"}, indent=2))
        (self.dir / "titles.json").write_text(json.dumps({"candidates": self.LINES}))
        (self.tmp / "brief.json").write_text(json.dumps({"viewer": "People who follow commencement speeches",
                                                         "placements": ["shorts", "linkedin"]}))
        self.real = self.tmp / "real.tsv"
        self.real.write_text("title\turl\tchannel\n" + "".join(f"Real title {k} #Shorts\thttps://example.org/{k}\t@ch\n"
                                                              for k in range(20)))

    def cutroom(self, *args):
        return subprocess.run([str(ROOT / "cli" / "cutroom"), "titles", *map(str, args)], capture_output=True, text=True,
                              env={**os.environ, "CLAUDE_CONFIG_DIR": str(self.tmp / "claude")}, timeout=120)

    def test_the_check_the_reader_and_the_three_kept(self):
        r = self.cutroom(self.dir, "--real", self.real, "--brief", self.tmp / "brief.json", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual([c["id"] for c in out["candidates"] if c["passes"]], ["a", "c", "d", "e"])
        b = next(c for c in out["candidates"] if c["id"] == "b")
        self.assertIn("its `pays` [42, 56] lies outside the edit: words 42 to 56 do not play", b["checks"]["paid"]["why"])

        folder = self.dir / "titles.read"
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["lines.txt", "viewer.txt"])
        self.assertEqual((folder / "viewer.txt").read_text(), "People who follow commencement speeches\n")
        lines = (folder / "lines.txt").read_text().splitlines()
        self.assertEqual(len(lines), 4 + 2 * 4)
        self.assertFalse(any("#" in x or "pays" in x for x in lines))
        key = json.loads((self.dir / "titles.key.json").read_text())
        picks = {x["candidate"]: x["n"] for x in key["lines"] if "candidate" in x}
        self.assertEqual(sorted(picks), ["a", "c", "d", "e"])
        real = next(x["n"] for x in key["lines"] if "real" in x)

        r = self.cutroom(self.dir, "--keep", f"{picks['c']},{real},{picks['a']},{picks['e']}", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"line {real} is a real title", " ".join(json.loads(r.stdout)["notes"]))
        plan = json.loads(self.plan.read_text())
        self.assertEqual([k["id"] for k in plan["titles"]["kept"]], ["c", "a", "e"])
        self.assertEqual(plan["titles"]["title"], self.LINES[0]["text"])
        self.assertEqual((plan["titles"]["family"], plan["titles"]["cover"]), ("stake", "What is youth for?"))
        self.assertEqual(plan["layer"]["text"], self.LINES[2]["text"])  # the default goes to the layer

    def test_two_candidates_with_the_same_words_are_named(self):
        # c's words as a title and again as a layer broken over two lines: the reader's folder shows all three alike.
        c = self.LINES[2]
        title = {**c, "id": "f", "goes": "title"}
        layer = {**c, "id": "g", "text": c["text"].replace(", ", ",\n")}
        (self.dir / "titles.json").write_text(json.dumps({"candidates": [*self.LINES, title, layer]}))
        r = self.cutroom(self.dir, "--real", self.real, "--brief", self.tmp / "brief.json", "--json")
        self.assertEqual(r.returncode, 4, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(out["exit"], 4)
        said = "carry the same words, so the reader sees one line twice: change one"
        self.assertEqual(out["warnings"], [f"! c and f {said}", f"! c and g {said}"])
        for cand in out["candidates"]:
            self.assertEqual(sorted(cand["checks"]), ["adds", "front", "paid", "plain", "sized"], cand["id"])
        self.assertEqual([cand["id"] for cand in out["candidates"] if cand["passes"]], ["a", "c", "d", "e", "f", "g"])
        lines = (self.dir / "titles.read" / "lines.txt").read_text().splitlines()
        self.assertEqual(sum(line.split(". ", 1)[1] == c["text"] for line in lines), 3)

    def test_a_failing_line_cannot_be_kept(self):
        self.cutroom(self.dir, "--real", self.real)
        r = self.cutroom(self.dir, "--keep", "a,b,c")
        self.assertEqual(r.returncode, 2)
        self.assertIn("`b` fails its checks and cannot be kept", r.stderr)

    def test_calm_checks_no_titles(self):
        plan = json.loads(self.plan.read_text())
        plan.pop("profile")
        self.plan.write_text(json.dumps(plan))
        r = self.cutroom(self.dir)
        self.assertEqual(r.returncode, 2)
        self.assertIn("`calm` checks no titles", r.stderr)

    def test_a_misshapen_candidate_names_the_nearest_field(self):
        (self.dir / "titles.json").write_text(json.dumps({"candidates": [{**self.LINES[0], "pay": [0, 12]}]}))
        r = self.cutroom(self.dir)
        self.assertEqual(r.returncode, 2)
        self.assertIn("`pay` of candidate 1 is not a field of a candidate; did you mean `pays`", r.stderr)


class Profiles(unittest.TestCase):
    def test_every_feed_profile_and_lecture_check_titles_and_calm_none(self):
        self.assertIsNone(P.value("calm", "titles"))
        for p in [*P.FEED, "attention", "lecture"]:
            self.assertEqual(P.value(p, "titles"), P.TITLES, p)

    def test_cutroom_profiles_prints_the_titles_rows(self):
        table = P.tables().splitlines()
        row = next(x.split() for x in table if x.strip().startswith("titles.front "))
        self.assertEqual(row, ["titles.front", "-", *["40"] * (len(P.PROFILES) - 1)])


class PostAndCover(unittest.TestCase):
    TITLES = {"title": "A commencement address is a dance between youth and wisdom", "family": "claim",
              "cover": "What is youth for?",
              "kept": [{"id": "a", "goes": "title", "family": "claim", "text": "A commencement address is a dance between "
                        "youth and wisdom", "cover": "What is youth for?"},
                       {"id": "c", "goes": "layer", "family": "stake", "text": "Not the speech you expect", "cover": None},
                       {"id": "d", "goes": "title", "family": "contrast", "text": "Today is different. No lessons.",
                        "cover": "Youth meets wisdom"}]}

    def test_each_placements_post_within_its_size(self):
        plan = {"profile": "talk", "titles": self.TITLES, "post": {"linkedin": "What a commencement is for, in a minute."}}
        copy = {label: text for label, text, _ in T.post_copy(plan, ["shorts", "linkedin", "reels-ad", "x", "youtube"])}
        title = self.TITLES["title"]
        self.assertEqual(copy["YouTube Shorts title"], title)
        self.assertEqual(copy["LinkedIn"], f"{title}\n\nWhat a commencement is for, in a minute.")
        self.assertEqual(copy["Reels ad primary text"], "Not the speech you expect")
        self.assertEqual(copy["X"], title)
        self.assertEqual(copy["YouTube titles for Test & compare"].splitlines()[2], "3. Today is different. No lessons.")

    def test_a_plan_with_no_titles_posts_as_it_always_has(self):
        self.assertEqual(T.post_copy({"post": {"x": "A line."}}, ["x"]), [])

    def test_the_covers_line_sits_inside_the_grids_centre(self):
        from PIL import Image

        with tempfile.TemporaryDirectory() as tmp:
            frame = Path(tmp) / "cover.9x16.jpg"
            Image.new("RGB", (1080, 1920), (40, 40, 40)).save(frame)
            T.draw_covers(frame, "9x16", {"titles": self.TITLES}, ["shorts"])
            img = Image.open(frame).convert("L")
            rows = [y for y in range(0, 1920, 4) if img.crop((0, y, 1080, y + 1)).getextrema()[1] > 200]
            self.assertTrue(rows)
            self.assertGreaterEqual(min(rows), T.grid("9x16")[1])
            self.assertLessEqual(max(rows), T.grid("9x16")[3])

    def test_the_covers_line_keeps_its_margins_and_clear_of_the_face(self):
        margin = round(P.ZONE["side"] * 1080)
        size, lines, (x0, y0, x1, y1) = T.cover_box("Somebody's receipts?", "9x16", [96, 160])
        self.assertTrue(margin <= x0 and x1 <= 1080 - margin, (size, x0, x1))  # one word fills a line at 160 px
        face = (760, 392, 133, 169)  # a speaker's face on a 16:9 cover frame
        _, _, (_, y0, _, y1) = T.cover_box("Somebody's receipts?", "16x9", [96, 160], face)
        self.assertGreaterEqual(y0, face[1] + face[3])

    def test_youtube_gets_a_cover_for_each_kept_title(self):
        from PIL import Image

        with tempfile.TemporaryDirectory() as tmp:
            frame = Path(tmp) / "cover.16x9.jpg"
            Image.new("RGB", (1920, 1080), (40, 40, 40)).save(frame)
            written = T.draw_covers(frame, "16x9", {"titles": self.TITLES}, ["youtube"])
            self.assertEqual([p.name for p in written], ["cover.16x9.jpg", "cover.16x9.2.jpg", "cover.16x9.3.jpg"])
            brightest = [Image.open(p).convert("L").getextrema()[1] for p in written]
            self.assertLess(brightest[1], 60)  # the second kept line has no cover line: the frame as it was
            self.assertGreater(min(brightest[0], brightest[2]), 200)


if __name__ == "__main__":
    unittest.main()
