"""cutroom stock (cutroom/stock.py): seven sources behind one shape, exit code 3 with the `hydra key` lines, the
licences a Commons file is refused for, the sheet, the frames, `get` and the credits `package` writes.

No test reaches the network: `stock.fetch` is replaced by the answers in tests/fixtures/stock/. Those of Wikimedia
Commons, NASA, the Internet Archive and Openverse are their live answers to the requests stock.py makes, recorded on
18 November 2026 and trimmed (work/step09-stock/record.py). Those of Pexels, Pixabay and Coverr are written in the
shape each one's API documentation gives (Pexels' "Search for Videos", Pixabay's "Search Videos", Coverr's
/docs/videos/, the first Coverr hit being its documentation's own example), since this Mac holds no key for them.
"""
import contextlib
import dataclasses
import io
import json
import os
import re
import subprocess
import tempfile
import time
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from cutroom import keys, stock
from tests.fixture import FIXTURES

ROOT = Path(__file__).resolve().parent.parent
ANSWERS = FIXTURES / "stock"
KEYED = ("PEXELS_API_KEY", "PIXABAY_API_KEY", "COVERR_API_KEY")
SHAPE = {"id", "source", "kind", "title", "page", "maker", "licence", "licenceUrl", "credit", "creditRequired", "width",
         "height", "seconds", "fps", "picture", "files", "notes"}
ROUTES = [
    (r"api\.pexels\.com/v1/videos/search", "pexels-search"),
    (r"pixabay\.com/api/videos/", "pixabay-search"),
    (r"api\.coverr\.co/videos\?", "coverr-search"),
    (r"api\.coverr\.co/videos/S1YbPl1NfI$", "coverr-video"),
    (r"commons\.wikimedia\.org/w/api\.php", "commons-search"),
    (r"images-api\.nasa\.gov/search", "nasa-search"),
    (r"Mary%20W\.%20Jackson/metadata\.json$", "nasa-metadata"),
    (r"Mary%20W\.%20Jackson/collection\.json$", "nasa-manifest"),
    (r"archive\.org/advancedsearch\.php", "archive-search"),
    (r"archive\.org/metadata/optimizinghybrid/files$", "archive-files"),
    (r"api\.openverse\.org/v1/images/", "openverse-search"),
]


class Network:
    """stock.fetch's stand-in: the recorded answer for each address, 404 for any other, every request kept."""

    def __init__(self, headers=None):
        self.asked, self.headers = [], headers or {}

    def __call__(self, url, headers=None, timeout=None):
        url = stock.address(url)
        self.asked.append((url, headers or {}))
        if url.startswith("file://"):
            return {}, Path(url.removeprefix("file://")).read_bytes()
        for pattern, name in ROUTES:
            if re.search(pattern, url):
                head = self.headers.get(name.split("-")[0], {})
                return head, (ANSWERS / f"{name}.json").read_bytes()
        raise urllib.error.HTTPError(url, 404, "Not Found", None, None)

    def hosts(self):
        return {re.sub(r"^https?://([^/]+)/.*", r"\1", u) for u, _ in self.asked}


class Stock(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.dir = self.tmp / "project"
        self.dir.mkdir()
        self.env = {"HOME": str(self.tmp / "home"), **{k: "" for k in (*KEYED, "ELEVENLABS_API_KEY")}}

    def run_stock(self, *args, env=None, network=None, as_json=False):
        """stock.run in this process with the recorded answers: (exit code, what it printed)."""
        network = network or Network()
        out = io.StringIO()
        with mock.patch.dict(os.environ, {**self.env, **(env or {})}), mock.patch.object(stock, "fetch", network), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = stock.run([str(a) for a in args], as_json)
        return code, out.getvalue(), network

    def search(self, *more, **kw):
        code, said, network = self.run_stock("search", "people working at computers", "--dir", self.dir, *more, **kw)
        written = sorted((self.dir / "stock").glob("*.json"))
        return code, said, network, json.loads(written[-1].read_text()) if written else None

    # ---- the check: candidates from every source with a key; without one, the keyless ones and exit code 3

    def test_without_keys_the_keyless_sources_answer_and_the_search_ends_with_3(self):
        code, said, network, record = self.search()
        self.assertEqual(code, 3)
        found = {c["source"] for c in record["candidates"]}
        self.assertEqual(found, {"commons", "nasa", "archive", "openverse"})
        self.assertTrue(all(set(c) >= SHAPE for c in record["candidates"]))
        self.assertTrue(all(c["kind"] == "still" for c in record["candidates"] if c["source"] == "openverse"))
        self.assertFalse({"api.pexels.com", "pixabay.com", "api.coverr.co"} & network.hosts())
        lines = [line.strip() for line in said.splitlines() if line.strip().startswith("hydra key ")]
        self.assertEqual(lines, [keys.ask(k, "stock") for k in KEYED])
        self.assertIn('hydra key pexels --for "to find B-roll for this video" --page https://www.pexels.com/api/ '
                      '--kind "an API key, which is free"', lines)
        self.assertEqual([m["key"] for m in record["missing"]], list(KEYED))
        self.assertFalse((self.tmp / "home" / ".config" / "cutroom").exists(), "keys.env is never written")

    def test_a_search_of_keyless_sources_alone_ends_with_0(self):
        code, said, _, record = self.search("--sources", "commons,nasa,archive,openverse")
        self.assertEqual((code, record["missing"]), (0, []))
        self.assertNotIn("hydra key", said)

    def test_with_every_key_each_of_the_seven_sources_answers(self):
        env = {k: f"test-{k.lower()}-value" for k in KEYED}
        code, said, network, record = self.search(env=env)
        self.assertEqual(code, 0)
        self.assertEqual({c["source"] for c in record["candidates"]}, set(stock.SOURCES))
        text = (self.dir / "stock" / "people-working-at-computers.json").read_text() + said
        for value in env.values():
            self.assertNotIn(value, text)
        sent = {u.split("/")[2]: h for u, h in network.asked}
        self.assertEqual(sent["api.pexels.com"], {"Authorization": env["PEXELS_API_KEY"]})
        self.assertEqual(sent["api.coverr.co"], {"x-api-key": env["COVERR_API_KEY"]})
        self.assertTrue(all("User-Agent" not in h for h in sent.values()), "fetch adds the one user agent itself")

    def test_the_user_agent_names_the_tool_its_repository_and_nothing_personal(self):
        self.assertEqual(stock.UA, "cutroom/2 (https://github.com/kvrancic/cutroom)")
        self.assertNotIn("@", stock.UA)

    # ---- each source's rules

    def test_commons_refuses_every_licence_but_public_domain_cc0_and_cc_by_with_its_reason(self):
        _, said, _, record = self.search("--sources", "commons", "--n", "10")
        refused = {r["id"]: r for r in record["refused"]}
        self.assertEqual(refused["commons-60322027"]["reason"], "CC BY-SA 3.0 asks that the whole video carry the same licence")
        self.assertEqual(refused["commons-181876156"]["licence"], "CC BY-SA 4.0")
        self.assertIn("refused commons-60322027: CC BY-SA 3.0 asks that the whole video carry the same licence", said)
        kept = {c["id"]: c for c in record["candidates"]}
        self.assertEqual(set(kept), {"commons-56841238", "commons-135575328", "commons-181440807", "commons-195751800"})
        by = kept["commons-56841238"]
        self.assertEqual((by["licence"], by["creditRequired"], by["maker"]), ("CC BY 3.0", True, "wikimediaDE"))
        self.assertEqual(by["credit"], '"How do people work on Wikipedia.webm" by wikimediaDE, CC BY 3.0, via Wikimedia Commons')
        self.assertFalse(kept["commons-135575328"]["creditRequired"])
        self.assertTrue(any(f["url"].endswith(".webm") for f in by["files"]), "the WebM original is among its files")

    def test_licences_are_read_from_names_and_addresses(self):
        cases = {
            "CC BY 3.0": ("by", None), "CC BY-SA 4.0": ("by-sa", "asks that the whole video carry the same licence"),
            "https://creativecommons.org/licenses/by-nc-nd/4.0/": ("by-nc-nd", "does not allow commercial use"),
            "http://creativecommons.org/licenses/by-nd/3.0/": ("by-nd", "allows no changes"),
            "https://creativecommons.org/publicdomain/mark/1.0/": ("pd", None),
            "http://creativecommons.org/publicdomain/zero/1.0/": ("cc0", None),
            "http://creativecommons.org/licenses/publicdomain/": ("pd", None), "Public domain": ("pd", None),
            "CC0": ("cc0", None), "": ("", "it states no licence"), "GFDL": ("gfdl", "is not public domain, CC0 or CC BY"),
        }
        for text, (code, why) in cases.items():
            with self.subTest(licence=text):
                got, _ = stock.licence(text)
                self.assertEqual(got, code)
                reason = stock.refusal(got, text or "its licence")
                self.assertTrue(reason is None if why is None else why in reason, reason)

    def test_pexels_reads_its_remaining_requests_and_says_when_a_job_would_pass_them(self):
        net = Network({"pexels": {"x-ratelimit-remaining": "42", "x-ratelimit-reset": "1795000000"}})
        code, said, _, record = self.search("--sources", "pexels", env={"PEXELS_API_KEY": "test-key"}, network=net)
        self.assertEqual(code, 0)
        self.assertEqual(record["sources"]["pexels"]["remaining"], 42)
        self.assertIn(f"Pexels has 42 requests left this month, fewer than the {stock.JOB_SEARCHES}", said)
        forest = next(c for c in record["candidates"] if c["id"] == "pexels-1448735")
        self.assertEqual((forest["width"], forest["height"], forest["seconds"], forest["fps"]), (4096, 2160, 32, 25))
        self.assertEqual(forest["maker"], "Ruvim Miksanskiy")
        self.assertEqual(len(forest["files"]), 4, "the HLS entry with no size is not a file")
        net = Network({"pexels": {"x-ratelimit-remaining": "19684"}})
        _, said, _, _ = self.search("--sources", "pexels", env={"PEXELS_API_KEY": "test-key"}, network=net)
        self.assertNotIn("fewer than the", said)

    def test_a_shape_asks_pexels_for_it_and_keeps_only_that_shape_from_the_others(self):
        env = {"PEXELS_API_KEY": "k", "COVERR_API_KEY": "k"}
        _, _, net, record = self.search("--upright", "--sources", "pexels,coverr,openverse", env=env)
        asked = " ".join(u for u, _ in net.asked)
        self.assertIn("orientation=portrait", asked)
        self.assertIn("aspect_ratio=tall", asked)
        self.assertEqual([c["id"] for c in record["candidates"] if c["source"] != "openverse"],
                         ["pexels-3191572", "coverr-Xr2kV9bQpe"])

    def test_pixabay_keeps_its_answer_24_hours_in_the_project_and_never_the_key(self):
        env = {"PIXABAY_API_KEY": "pixabay-test-key"}
        _, _, first, record = self.search("--sources", "pixabay", env=env)
        self.assertEqual(sum("pixabay.com" in u for u, _ in first.asked), 1)
        self.assertFalse(record["sources"]["pixabay"]["cached"])
        cache = next((self.dir / "stock" / "cache").glob("pixabay-*.json"))
        self.assertNotIn("pixabay-test-key", cache.name + cache.read_text())
        _, said, again, record = self.search("--sources", "pixabay", env=env)
        self.assertEqual(again.asked, [])
        self.assertTrue(record["sources"]["pixabay"]["cached"])
        self.assertIn("from the answer kept today", said)
        old = time.time() - 25 * 3600
        os.utime(cache, (old, old))
        _, _, later, _ = self.search("--sources", "pixabay", env=env)
        self.assertEqual(len(later.asked), 1)
        flowers = next(c for c in record["candidates"] if c["id"] == "pixabay-125")
        self.assertEqual((flowers["width"], flowers["height"], flowers["fps"], flowers["creditRequired"]), (1920, 1080, None, False))
        office = next(c for c in record["candidates"] if c["id"] == "pixabay-31377")
        self.assertEqual(len(office["files"]), 3, "a size Pixabay leaves empty is not a file")

    def test_coverr_asks_for_its_credit_and_never_writes_its_signed_addresses(self):
        _, _, _, record = self.search("--sources", "coverr", env={"COVERR_API_KEY": "k"})
        saw = next(c for c in record["candidates"] if c["id"] == "coverr-S1YbPl1NfI")
        self.assertEqual((saw["creditRequired"], saw["credit"]), (True, "Video from Coverr (coverr.co)"))
        self.assertEqual((saw["page"], saw["files"]), ("https://coverr.co/videos/S1YbPl1NfI", []))
        self.assertNotIn("token=", json.dumps(record))
        with mock.patch.dict(os.environ, {"COVERR_API_KEY": "coverr-test-key"}), mock.patch.object(stock, "fetch", Network()):
            files = stock.coverr_files(saw)
        self.assertEqual(files[0]["url"].split("?")[0],
                         "https://storage.coverr.co/videos/QatsCWWAorI71sZ33DkHZREGWruZCHsg/download")
        code, said, _ = self.run_stock("frames", "coverr-S1YbPl1NfI", "--dir", self.dir)
        self.assertEqual(code, 3)
        self.assertIn(keys.ask("COVERR_API_KEY", "stock"), said)

    def test_a_coverr_file_that_cannot_be_read_never_prints_its_signed_address(self):
        # A closed port on this Mac stands in for Coverr's file server, so ffmpeg fails without leaving the Mac.
        signed = "http://127.0.0.1:9/videos/QatsCWWAorI71sZ33DkHZREGWruZCHsg/download?token=signed-for-the-key&filename=Saw"
        coverr = dataclasses.replace(stock.SOURCES["coverr"], files=lambda c: [
            {"url": signed, "width": 1920, "height": 1080, "fps": 30}])
        self.write_search([self.candidate("coverr-S1YbPl1NfI", "coverr", "unused", files=[])])
        said = {}
        with mock.patch.dict(stock.SOURCES, {"coverr": coverr}):
            for verb in ("frames", "get"):
                code, said[verb], _ = self.run_stock(verb, "coverr-S1YbPl1NfI", "--dir", self.dir, "--seconds", "1")
                self.assertEqual(code, 1, said[verb])
                self.assertNotIn("token", said[verb])
        self.assertIn("no frame could be read from http://127.0.0.1:9/videos/QatsCWWAorI71sZ33DkHZREGWruZCHsg/download:",
                      said["frames"])
        # ffmpeg's line where it names the address it could not open, as some of its versions end with.
        self.assertEqual(stock.unsigned(f"{signed}: Server returned 403 Forbidden"),
                         "http://127.0.0.1:9/videos/QatsCWWAorI71sZ33DkHZREGWruZCHsg/download: Server returned 403 Forbidden")
        self.assertEqual(stock.unsigned(f"Error opening input file {signed}."),
                         "Error opening input file http://127.0.0.1:9/videos/QatsCWWAorI71sZ33DkHZREGWruZCHsg/download.")

    def test_nasa_is_left_out_under_the_ad_profile(self):
        (self.dir / "brief.json").write_text(json.dumps({"job": "cut", "profile": "ad"}))
        code, said, net, record = self.search("--sources", "nasa,openverse")
        self.assertEqual(code, 0)
        self.assertNotIn("images-api.nasa.gov", net.hosts())
        self.assertNotIn("nasa", record["sources"])
        self.assertIn("NASA is left out under the ad profile", said)

    def test_nasa_gives_size_length_and_rate_from_its_metadata(self):
        _, _, _, record = self.search("--sources", "nasa")
        jackson = record["candidates"][0]
        self.assertEqual(jackson["id"], "nasa-NASA_names_headquarters_after_Engineer_Mary_W._Jackson")
        self.assertEqual((jackson["width"], jackson["height"], jackson["seconds"], jackson["fps"]), (1920, 1080, 90.0, 29.97))
        self.assertNotIn(" ", jackson["page"])
        with mock.patch.object(stock, "fetch", Network()):
            files = stock.nasa_files(jackson)
        self.assertEqual([f["url"].rsplit("~", 1)[1] for f in files],
                         ["mobile.mp4", "preview.mp4", "small.mp4", "medium.mp4", "large.mp4", "orig.mp4"])
        self.assertEqual((files[-1]["width"], files[-1]["fps"]), (1920, 29.97))

    def test_the_internet_archive_takes_only_a_stated_licence_it_can_use(self):
        _, _, _, record = self.search("--sources", "archive")
        self.assertEqual([c["id"] for c in record["candidates"]], ["archive-optimizinghybrid"])
        car = record["candidates"][0]
        self.assertEqual((car["licence"], car["width"], car["height"], car["seconds"]), ("Public domain", 1280, 720, 109.23))
        reasons = {r["id"]: r["reason"] for r in record["refused"]}
        self.assertEqual(len(reasons), 4)
        self.assertIn("does not allow commercial use", reasons["archive-Tech_News_Today_160"])

    def test_openverse_asks_for_the_licences_that_allow_commercial_use_and_changes(self):
        _, _, net, record = self.search("--sources", "openverse")
        self.assertIn("license=by%2Ccc0%2Cpdm", net.asked[0][0])
        late = next(c for c in record["candidates"] if c["title"] == "Working late")
        self.assertEqual((late["kind"], late["licence"], late["creditRequired"]), ("still", "CC BY 2.0", True))
        self.assertTrue(late["credit"].startswith('"Working late" by Alan Cleaver is licensed under CC BY 2.0'))

    def test_a_source_that_fails_is_a_warning_and_the_others_still_answer(self):
        def broken(url, headers=None, timeout=None):
            if "openverse" in url:
                raise urllib.error.URLError("no route")
            return Network()(url, headers, timeout)
        code, said, _, record = self.search("--sources", "commons,openverse", network=broken)
        self.assertEqual(code, 0)
        self.assertIn("! Openverse failed: it could not be reached (no route)", said)
        self.assertTrue(record["candidates"])

    def test_a_wrong_source_is_a_wrong_call(self):
        code, said, _ = self.run_stock("search", "x", "--sources", "unsplash", "--dir", self.dir)
        self.assertEqual(code, 2)
        self.assertIn("unsplash: not a source", said)

    # ---- choosing the file

    def test_get_takes_the_smallest_file_that_covers_the_frame_at_the_rate_or_twice_it(self):
        files = [{"url": "a", "width": 1920, "height": 1080, "fps": 30}, {"url": "b", "width": 3840, "height": 2160, "fps": 30},
                 {"url": "c", "width": 2160, "height": 3840, "fps": 59.94}, {"url": "d", "width": 1080, "height": 1920, "fps": 25}]
        self.assertEqual(stock.choose(files, 1920, 1080, 30), (files[0], []))
        self.assertEqual(stock.choose(files, 1080, 1920, 30)[0]["url"], "b")
        pick, said = stock.choose(files[3:], 1080, 1920, 30)
        self.assertEqual(pick["url"], "d")
        self.assertIn("no file runs at 30 or 60 frames a second", said[0])
        pick, said = stock.choose(files[:1], 1080, 1920, 30)
        self.assertIn("no file covers 1080x1920: the 1920x1080 file is enlarged 1.78 times", said[0])

    # ---- sheet, frames, get and the credits

    def candidate(self, cid, source, video, **more):
        return {"id": cid, "source": source, "kind": "video", "title": "a talk", "page": "https://example.org/talk",
                "maker": "UC Berkeley", "licence": "CC BY 3.0", "licenceUrl": "https://creativecommons.org/licenses/by/3.0/",
                "credit": '"a talk" by UC Berkeley, CC BY 3.0, via Wikimedia Commons', "creditRequired": True,
                "width": 1280, "height": 720, "seconds": 40.0, "fps": None, "picture": None,
                "files": [{"url": f"file://{video}", "width": 1280, "height": 720, "fps": None}], "notes": "", **more}

    def write_search(self, cands, shape=None):
        (self.dir / "stock").mkdir(exist_ok=True)
        path = self.dir / "stock" / "local.json"
        path.write_text(json.dumps({"query": "local", "shape": shape, "candidates": cands}))
        return path

    def test_get_trims_crops_silences_matches_and_writes_its_credit(self):
        talk = FIXTURES / "talk.mp4"
        self.write_search([self.candidate("commons-1", "commons", talk)])
        code, said, _ = self.run_stock("get", "commons-1", "--dir", self.dir, "--size", "360x640", "--fps", "30",
                                       "--from", "2", "--seconds", "1.5", "--like", FIXTURES / "stream.mp4")
        self.assertEqual(code, 0, said)
        out = self.dir / "stock" / "commons-1.mp4"
        probe = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height,"
                                           "r_frame_rate:format=duration", "-of", "json", str(out)],
                                          capture_output=True, text=True).stdout)
        self.assertEqual([(s["codec_type"], s["width"], s["height"], s["r_frame_rate"]) for s in probe["streams"]],
                         [("video", 360, 640, "30/1")])
        self.assertAlmostEqual(float(probe["format"]["duration"]), 1.5, delta=0.1)
        self.assertIn("colour gains", said)
        self.assertIn("1280x720 at 29.97 fps -> 360x640 at 30 fps", said)
        self.assertNotIn("frames a second", said, "29.97 plays as 30")
        credits = json.loads((self.dir / "credits.json").read_text())
        self.assertEqual(len(credits), 1)
        self.assertEqual({k: credits[0][k] for k in ("file", "source", "licence", "creditRequired")},
                         {"file": "stock/commons-1.mp4", "source": "Wikimedia Commons", "licence": "CC BY 3.0",
                          "creditRequired": True})
        self.assertRegex(credits[0]["day"], r"^\d{4}-\d\d-\d\d$")
        self.run_stock("get", "commons-1", "--dir", self.dir, "--size", "360x640", "--fps", "30", "--seconds", "1")
        self.assertEqual(len(json.loads((self.dir / "credits.json").read_text())), 1, "a file has one line")

    def test_get_converts_a_webm_file_as_commons_gives_it(self):
        webm = self.tmp / "talk.webm"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(FIXTURES / "talk.mp4"), "-t", "2", "-vf", "scale=320:-2",
                        "-c:v", "libvpx-vp9", "-deadline", "realtime", "-cpu-used", "8", "-c:a", "libopus", str(webm)],
                       check=True)
        self.write_search([self.candidate("commons-2", "commons", webm,
                                          files=[{"url": f"file://{webm}", "width": 320, "height": 180, "fps": None}])])
        code, said, _ = self.run_stock("get", "commons-2", "--dir", self.dir, "--size", "180x320", "--fps", "30",
                                       "--seconds", "1")
        self.assertEqual(code, 0, said)
        probe = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name",
                                           "-of", "json", str(self.dir / "stock" / "commons-2.mp4")],
                                          capture_output=True, text=True).stdout)
        self.assertEqual([(s["codec_type"], s["codec_name"]) for s in probe["streams"]], [("video", "h264")])

    def test_get_fetches_a_still_whole(self):
        still = self.tmp / "still.jpg"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", "5", "-i", str(FIXTURES / "talk.mp4"), "-frames:v", "1",
                        str(still)], check=True)
        self.write_search([self.candidate("openverse-1", "openverse", still, kind="still",
                                          files=[{"url": f"file://{still}", "width": 1280, "height": 720, "fps": None}])])
        code, said, _ = self.run_stock("get", "openverse-1", "--dir", self.dir, "--like", FIXTURES / "stream.mp4")
        self.assertEqual(code, 0, said)
        self.assertTrue((self.dir / "stock" / "openverse-1.jpg").is_file())
        self.assertIn("smaller than the 1080x1920 frame", said)

    def test_the_sheet_lays_each_source_in_turn_and_frames_show_a_clip_every_few_seconds(self):
        import cv2

        pictures = []
        for k in range(3):
            p = self.tmp / f"p{k}.jpg"
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(5 + k), "-i", str(FIXTURES / "talk.mp4"),
                            "-frames:v", "1", "-vf", "scale=320:-2", str(p)], check=True)
            pictures.append(p)
        cands = [self.candidate(f"{s}-{k}", s, FIXTURES / "talk.mp4", picture=f"file://{pictures[k]}")
                 for s in ("commons", "archive") for k in range(3)]
        search = self.write_search(cands)
        code, said, _ = self.run_stock("sheet", search)
        self.assertEqual(code, 0, said)
        self.assertEqual(re.findall(r"^\s*\d+ (\S+)", said, re.M),
                         ["commons-0", "archive-0", "commons-1", "archive-1", "commons-2", "archive-2"])
        self.assertIn("6 candidates, fewer than 10", said)
        sheet = cv2.imread(str(search.with_suffix(".sheet.jpg")))
        self.assertEqual(sheet.shape[:2], (180, 6 * 320))
        code, said, _ = self.run_stock("frames", "archive-1", "--dir", self.dir, "--every", "5", "--seconds", "20")
        self.assertEqual(code, 0, said)
        frames = cv2.imread(str(self.dir / "stock" / "archive-1.frames.jpg"))
        self.assertEqual(frames.shape[1], 4 * (320 + 4), "four frames, one every five seconds of twenty")

    def package(self, credit):
        """package.py on a clip whose plan names a fetched file: (exit code, its output, the clip's export folder)."""
        clip = self.dir / "clips" / "01-test"
        (clip / "renders").mkdir(parents=True)
        (clip / "plan.json").write_text(json.dumps({"id": "test", "formats": ["9x16"],
                                                    "broll": [{"src": "stock/commons-1.mp4", "shows": "a talk"}]}))
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=216x384:rate=30:duration=2",
                        "-pix_fmt", "yuv420p", str(clip / "renders" / "test-9x16.mp4")], check=True)
        line = {"file": "stock/commons-1.mp4", "id": "commons-1", "source": "Wikimedia Commons",
                "page": "https://commons.wikimedia.org/wiki/File:Talk.webm", "maker": "UC Berkeley", "licence": "CC BY 3.0",
                "licenceUrl": "https://creativecommons.org/licenses/by/3.0/", "credit": credit, "creditRequired": True,
                "day": "2026-11-18", "notes": ""}
        (self.dir / "credits.json").write_text(json.dumps([line]))
        r = subprocess.run([str(ROOT / ".venv" / "bin" / "python"), "-m", "cutroom.package", str(self.dir),
                            "--date", "2026-11-18"], capture_output=True, text=True, timeout=300)
        return r.returncode, r.stdout + r.stderr, self.dir / "exports" / "2026-11-18" / "01-test"

    def test_package_writes_credits_txt_from_credits_json_and_the_required_credit_into_the_post(self):
        credit = '"Talk" by UC Berkeley, CC BY 3.0, via Wikimedia Commons'
        code, said, out = self.package(credit)
        self.assertEqual(code, 0, said)
        self.assertIn(f"commons-1.mp4: {credit} (CC BY 3.0) https://commons.wikimedia.org/wiki/File:Talk.webm, "
                      "from Wikimedia Commons on 2026-11-18", (out / "credits.txt").read_text())
        self.assertIn(f"## Credits\n\n- {credit}\n", (out / "post.md").read_text())

    def test_package_stops_where_a_licence_requires_a_credit_that_is_missing(self):
        code, said, out = self.package(None)
        self.assertEqual(code, 1)
        self.assertIn("stock/commons-1.mp4 is under CC BY 3.0, which requires a credit", said)
        self.assertFalse((out / "credits.txt").exists())

    # ---- the verb and assets.py

    def test_the_command_ends_with_3_and_the_line_without_reaching_the_network(self):
        env = {**os.environ, **self.env, "CLAUDE_CONFIG_DIR": str(self.tmp / "claude")}
        r = subprocess.run([str(ROOT / "cli" / "cutroom"), "stock", "search", "office", "--sources", "pexels", "--dir",
                            str(self.dir)], capture_output=True, text=True, env=env, timeout=120)
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertIn(keys.ask("PEXELS_API_KEY", "stock"), r.stdout)

    def test_assets_pexels_points_to_cutroom_stock(self):
        r = subprocess.run([str(ROOT / ".venv" / "bin" / "python"), "-m", "cutroom.assets", "pexels", "city",
                            "--out", str(self.tmp)], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 1)
        self.assertIn('`cutroom stock search "<what the picture shows>"', r.stderr)
