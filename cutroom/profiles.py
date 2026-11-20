"""The one table of numbers (DESIGN-2.md 3.8 rule 1): the profiles and the placements.

A profile is who watches (DESIGN-2.md 4.2). A placement is where the video goes (4.3). A plan names
one profile and one or more placements; a plan that names no profile is read under `calm`.

PROFILES holds eight tables. `calm` holds the values today's code uses, so a plan that names no
profile renders as it always did. `attention` holds DESIGN.md's values and starts from `calm`. The
five feed profiles (`stream`, `talk`, `ad`, `story`, `promo`) start from `attention`, so its rules
for the opening, the layer and the caption band hold in all of them. `lecture` starts from `calm`.

A profile is a dict of rows. `base` names the profile it starts from and `from` says where its
values come from, as the design names them. Every other key is a row: a pair of the row's words (as
DESIGN-2.md 4.2 prints them, or as they describe today's code) and its value, which is what the code
reads (None where the row is craft for a person to read). A profile that sets a row sets all of it;
a row it does not set is its base's.

The rows named in PLAN_ROWS fill fields of a plan. resolve() lays them under the plan's own values,
so a value written in a plan wins.

To add a row: give `calm` today's value first, so a plan that names no profile does not change,
then give each profile that differs its own; add it to PLAN_ROWS when it fills a field of a plan
(and to the plan's schema in cutroom/plan.py). Code reads a row with value(profile, row), or a
plan's field from resolve(plan).
"""
import difflib

# The zone a feed's own buttons and text cover on an upright 9:16 frame, kept clear by the layer
# and the captions under every profile but `calm`: the top 14 percent, the bottom 35 percent and
# 6 percent at each side. From Meta's Ads Guide for Reels, the only zone a platform prints, which
# DESIGN.md 4.3 and DESIGN-2.md 4.3 use for every upright placement. renderer/src/theme.ts holds the
# same numbers as BAND; tests/test_profiles.py fails when the two differ.
ZONE = {"top": 0.14, "bottom": 0.35, "side": 0.06}

# ---------------------------------------------------------------- shared values

# s: the start of an edit where the `first8` values of the `pauses` and `pace` rows hold in place of `after`
# (DESIGN.md 4.2 item 2 and 4.3 item 6; cutroom/edl.py and cutroom/pace.py).
FIRST = 8.0

# DESIGN.md's rules for the opening, in every feed profile.
OPENING = {
    "firstWord": 0.4,         # s: the first word has started (DESIGN.md 4.2 item 1, Hydra's hook rule 2)
    "headSearch": 0.25,       # s before the first word, the furthest the head of the first part is searched (4.2 item 1)
    "coldOpenAfter": 1 / 3,   # a cold open where the strongest second sits after this share of the passage (4.1 item 2)
    "slow": [4, 12],          # OPEN-SLOW: the first sentence runs past 4 s or 12 words (4.1 item 3)
    "flatWindow": 3,          # s of words OPEN-FLAT reads for a number, name, question, negation or superlative (4.1 item 3)
    "face": 0.26,             # the face's width over the first shot's, at most (4.3 item 2)
    "enlargeMax": 2.0,        # the first shot is never enlarged more than this (4.3 item 2)
    "faceAfter": 0.17,        # the face's width from the first cut on (4.3 item 2)
    "seconds": 3,             # s: the opening, the first three seconds of the edit (DESIGN.md's words)
    "captions": "verdict",    # the preset of the caption pages whose first word starts inside it (4.3 item 5); the
                              # `captions` row of every profile built on `attention` names it as its `opening`
    "firstFrame": 0.75,       # an opening whose first frame scores under this is flagged (4.3 item 1; cutroom/firstframe.py)
    "cover": [0, 3],          # s: the cover is the best-scored frame of this span (4.3 item 1)
}

# The sticker: centred under the top 14 percent, in the upper third, two lines at most, 72 to 88 px
# on a 1,080-wide frame, drawn in full on frame 0 (DESIGN.md 4.3 item 3; DESIGN-2.md 5.2 item 4).
STICKER = {"style": "sticker", "size": [72, 88]}

# The ending (DESIGN.md 4.2 item 3): 0.8 s at most after the last word unless a part has a `tail`; no end card.
ENDING = {"afterWord": 0.8, "endCard": False}


def loud(lufs):
    """Loudness (DESIGN-2.md 5.2 item 3): the target, the true peak the limiter holds and how far the
    loudest three seconds may sit above the target."""
    return {"lufs": lufs, "truePeak": -2, "loudest3s": 5}


# The joins of the voice under every profile but `calm` (DESIGN-2.md 5.3; cutroom/sound.py): a crossfade of 12 ms
# centred on the quiet point, the incoming piece moved up to 5 ms to meet a steady sound in phase, the voice within
# 3 dB each side over 400 ms and the room's tone under the join.
JOINS = {"crossfade": 0.012, "align": 0.005, "roomTone": True, "voiceKeep": 3, "voiceSpan": 0.4}

# The bed under the voice under every profile but `calm` (DESIGN-2.md 5.2 item 3 and 5.3; cutroom/sound.py): a duck
# keyed by the voice's words that gives way with a time constant of 15 ms and comes back with one of 400 ms, 12 LU
# under the voice while words play and `duckDb` higher in a gap of more than a second. With a 15 ms attack a duck of
# 5 dB moves at most 4.8 dB in 50 ms, a decibel under the 6 dB the cut report allows.
# It ends on the last beat of a bar at the final frame (DESIGN-2.md 6.4; cutroom/music.py) and falls `lastBeatDb` over
# that beat, which at 200 beats a minute is 4 dB in 50 ms.
DUCK = {"underVoice": 12, "duckDb": 5, "attack": 0.015, "release": 0.4, "gap": 1.0, "bar": 4, "lastBeatDb": 24}

# Music (DESIGN-2.md 6.4; cutroom/beats.py and cutroom/music.py): `cutroom music` finds the first beat of each bar of
# `bar` beats; a seam of `cutroom music cut` passes where the beat across it is within `seamMs` of the cut's median.
MUSIC = {"bar": 4, "seamMs": 5}


# The opening report's numbers (DESIGN.md 4.4). None means the line is measured but not judged.
OPENING_REPORT = {
    "firstWord": 0.4,      # s: the first word has started by then
    "wordsBy3s": 6,        # words spoken in the first three seconds, at least
    "layerMinPx": 64,      # type size of the line on frame 0, on a 1,080-wide frame
    "layerMaxWords": 10,
    "faceMinFrac": 0.18,   # face width over frame width on frame 0
    "faceTurnMax": 0.35,   # the nose's distance from the eyes' midpoint, in eye distances
    "firstChange": 3.0,    # s: the picture has changed by then
    "stillFirst8": 3.0,    # s: the longest still stretch that starts in the first 8 s
    "stillAfter": 6.5,     # s: the longest still stretch that starts later
    "silenceDb": -45,      # a silence is sound under this level...
    "silenceMin": 0.4,     # ...for this long (s)
    "captionCover": 0.95,  # share of speech with a caption on screen
    "captionMinPx": 64,
    "enlargeMax": 2.0,     # the camera's largest enlargement of the source
    "endAfterWord": 0.8,   # s from the last word to the end
}
# The five feed profiles judge the layer at 72 px, the sticker's smallest (DESIGN-2.md 5.2 item 4).
FEED_OPENING_REPORT = {**OPENING_REPORT, "layerMinPx": 72}

# The cut report's numbers (DESIGN-2.md 5.3 and 5.4). A clean edit is the same for every audience;
# only the loudness target moves.
CUT_REPORT = {
    "joinStepDb": 6,          # dB a join's level may change within 12 ms beyond the most the sound around it does
    "joinClickDb": 6,         # dB a join's largest change from one sample to the next may pass the largest around it
    "joinFloorDb": 3,         # dB the sound at a join may fall under the floor each side of it
    "joinHeard": 0.8,         # share of the planned words Whisper hears around a join
    "joinReach": 2.0,         # s: a word this close to a join is one the join can damage
    "bedBelow": (10, 16),     # LU the bed sits under the voice while words play
    "bedChangeDb": 6,         # no change of the bed's gain larger than this...
    "bedChangeS": 0.05,       # ...within this many seconds
    "lufs": -14,              # integrated loudness of the file...
    "lufsTol": 1,             # ...within this
    "truePeak": -1.0,         # dBTP at most, in the file as encoded
    "loudest3s": 5,           # LU the loudest three seconds may sit above the target
    "syncFrames": 1,          # sound against picture
    "framing": 0.15,          # a cut inside one camera changes the size by this or more...
    "eyesLevel": 0.03,        # ...with the eyes within this share of the height
    "shortest": 1.2,          # s, the shortest piece
    "brollMotion": 1.0,       # mean change of a pixel (of 255) between each of an insert's first five frames
    "repeats": 0,             # repeated frames inside an insert
    "moveMax": 1 / 7,         # frame widths a second, the fastest move
    "captionEarly": 0.1,      # s a page may arrive before its first word...
    "captionLateFrames": 1,   # ...or after it, in frames
    "captionWord": 0.3,       # s, the shortest time for a lone word
    "captionPage": 5 / 6,     # s, the shortest time for a page of words
    "captionMax": 7.0,        # s, the longest
    "captionCps": {"en": 20, "default": 17},  # characters a second, by language
    "contrast": 4.5,          # caption text against the picture under it, unless a scrim
    "brollWord": 1.0,         # s between a cutaway's start and the word it shows
}

# The camera and the cut under every profile but `calm` (DESIGN-2.md 5.3, the picture table; cutroom/reframe.py with
# cutroom/camera.py and cutroom/pace.py), on the cut report's own numbers.
PICTURE = {
    "cutZoom": None,                         # no fixed alternation: each cut takes the size that changes the framing
    "cutChange": CUT_REPORT["framing"],      # a cut inside one camera changes the crop's size by this or more, among
                                             # sizes this far apart (the punch-in of DESIGN-2.md section 10 item 3)...
    "eyesLevel": CUT_REPORT["eyesLevel"],    # ...with the eyes within this share of the height before and after
    "moveMax": CUT_REPORT["moveMax"],        # a follow, a push or a pan crosses at most this share of the frame's
                                             # width a second (RED); anything faster is a cut
    "zone": [0.12, 0.30],                    # the follow leaves the face's centre alone within the first share of the
                                             # crop's width from its middle and never lets it pass the second
    "eyeZone": [0.02, 0.08],                 # the same for the eyes' height, in shares of the crop's height
    "cutAfter": 4.0,                         # s: the follow cuts where it would otherwise hold the face at the edge of
                                             # its zone for longer than this
    "pieceStart": "edit",                    # each piece of picture starts on round(edit start x fps)
    "punchOn": "move",                       # a punch-in lands on a move of the head or hands, else the stressed word
}

# Cutaways under every profile but `calm` (DESIGN-2.md 6.1, "How a cutaway is chosen and placed", items 1, 6 and 7, and
# 5.3; cutroom/broll.py). Each profile's `broll` row lays its own `share` and `each` over these; `cutroom plan` checks
# every entry against them and render.py draws them.
BROLL = {
    "word": CUT_REPORT["brollWord"],        # s: a cutaway starts within this of the word it shows
    "each": None,                           # [shortest, longest] s a cutaway runs, where the profile names a band
    "shortest": CUT_REPORT["shortest"],     # s: never shorter than the shortest piece
    "endsOnWord": True,                     # it ends where no word is being said
    "clear": True,                          # never over the opening line, the last line or the payoff (a cold open's
                                            # pulled line, both times it plays)
    "share": None,                          # about this share of the runtime is covered
    "wall": False,                          # wall to wall: the cutaways cover the whole video, the picture is never
                                            # empty and a cutaway with no `for` runs to the next one's start
    "over": 1.5,                            # `cutroom plan` warns where the cutaways cover more than this times the share
    "moveMax": CUT_REPORT["moveMax"],       # frame widths a second a still's move crosses, at most
    "still": 0.12,                          # widths a second a still's own move crosses where the plan writes none
    "enlargeMax": OPENING["enlargeMax"],    # a file is never enlarged more than this to fill its box
    "motion": CUT_REPORT["brollMotion"],    # a video's first five frames from `in` change by this, so it starts moving
}

# Caption timing, reading speed and contrast under every profile but `calm` (DESIGN-2.md 5.3, the captions table;
# renderer/src/captions/layout.ts and Captions.tsx, mirrored in cutroom/captions.py), on the cut report's numbers.
CAPTION_TIMING = {
    "lead": CUT_REPORT["captionEarly"],      # s a page arrives before its first word, at most (the preset's own lead
                                             # where it is shorter); it may arrive up to `lateFrames` after the word
    "lateFrames": CUT_REPORT["captionLateFrames"],
    "hold": 0.5,                             # s a page stays past its last word when nothing follows
    "word": CUT_REPORT["captionWord"],       # s a page of one word stays at least...
    "page": CUT_REPORT["captionPage"],       # ...and a page of words
    "max": CUT_REPORT["captionMax"],         # s a page stays at most
    "cps": CUT_REPORT["captionCps"],         # characters a second, by language
    "speech": False,                         # a page whose words are said faster than `cps` is read in time when it
                                             # shows for as long as they take to say (word pages, below)
    "cut": 0.5,                              # s: a page that would end this close to a cut ends on it
    "contrast": CUT_REPORT["contrast"],      # a page whose words would fall under this against the picture gets a scrim
                                             # dark enough to reach it
}

# Under a profile whose captions are one to three words a page (`stream`, `ad` and `story`) every page is a word page,
# never a sentence page (DESIGN-2.md 5.3): it stays at least a lone word's time. The BBC found that "the best speed for
# subtitles is the speed of the speech" (DESIGN-2.md 5.1), so a word page whose words are said faster than `cps` is
# read in time when it shows from its arrival for as long as they take to say, from its first word's start to its last
# word's end. A sentence page (`talk`, `lecture`) keeps five sixths of a second and `cps`.
WORD_PAGES = {**CAPTION_TIMING, "page": CUT_REPORT["captionWord"], "speech": True}
# A word page holds one to three words (the captions row of `stream`, `ad` and `story`, DESIGN-2.md 4.2), which
# `cutroom plan` checks on a plan with no camera (cutroom/make.py).
PAGE_WORDS = (1, 3)

# The checks of `cutroom titles` and the line on the cover (DESIGN-2.md 6.2; cutroom/titles.py). The size a title may
# take in each placement is that placement's `post` row below. A profile with no `titles` row (calm) checks no titles.
TITLES = {
    "front": 40,              # the words a viewer would type end within this many characters (Front-loaded)
    "layerWords": 10,         # a layer holds ten words...
    "layerLines": 2,          # ...on two lines of the sticker at its smallest size, inside the band (Sized)
    "coverWords": 4,          # a cover holds four words (Sized; one vendor's count of 11,223 thumbnails, median four)
    "opening": 3,             # s: the spoken opening, which a layer must not merely repeat (Adds)
    "repeat": 0.8,            # a layer repeats the opening when this share of its words are the opening's, in order,
                              # so a changed article ("the" for "their") does not hide a repeat (DESIGN.md 4.1 item 3)
    "exclamations": 1,        # exclamation marks a line may hold (Plain)
    "keep": 3,                # lines kept after the viewer's read; the first is the default (6.2 step 4)
    "among": 2,               # real titles in the reader's folder for each candidate (6.2 step 3)
    "coverPx": [96, 160],     # the cover's line, set large: its type size on a 1,080-wide frame, the largest that fits
                              # two lines; a starting value, since nothing measured says how large
}

# The narration cutroom speaks (DESIGN-2.md 6.3; cutroom/voice.py), in the profiles that have a narrator. The narrator
# is one voice for each account, kept in the project's plan as `voice.narrator` with the day it was chosen, since
# cutroom holds no voice id of its own. `settings` are ElevenLabs' own defaults for a voice, sent with every line so a
# kept line's hash names the sound it holds; a plan's `voice.settings` wins.
NARRATION = {
    "level": -20,             # LUFS of each line while its words play...
    "peak": -1,               # ...with no sample lifted above this (dBFS)
    "lead": 0.3,              # s of silence before the first line, where an edit's head finds its quiet point as it
                              # does before a recording's first word
    "pause": 0.3,             # s of silence after a line whose script names none: with both edges 0.36 s, under the
                              # 0.4 s of silence the feed profiles' opening report calls dead (`silenceMin`), since a
                              # narration is the spine and its gaps are the video's silences (DESIGN-2.md 5.2 item 2)
    "edge": 0.03,             # s kept before a line's first sound and after its last
    "tries": 3,               # makes of a line, at most, until its transcript equals the script
    "models": ["eleven_v4", "eleven_multilingual_v2"],  # the first ElevenLabs' model list holds on the day; both
                                                        # are the ones its documentation names for narrating video
    "changer": ["eleven_multilingual_sts_v2"],          # the voice changer's model, for a performed line
    "format": "mp3_44100_192",  # MP3 at 192 kbps, which ElevenLabs gives from its Creator plan up
    "settings": {"stability": 0.5, "similarity_boost": 0.75, "style": 0.0, "use_speaker_boost": True, "speed": 1.0},
    "draft": "Samantha",      # the Mac's own voice for the draft, which every Mac has
}

# ---------------------------------------------------------------- the profiles

PROFILES = {
    "calm": {
        "base": None,
        "from": "today's code: cutroom/edl.py, cutroom/render.py and its mix, cutroom/reframe.py, the HookBar card in "
                "renderer/src/overlays/Cards.tsx and the caption presets in renderer/src/captions/presets.ts",
        # edl.py's cut points: --max-pause, --lead, --tail and resolve()'s min_run.
        "cutPoints": ("a pause over 0.7 s is cut; a part starts about 0.10 s before its first word and ends about 0.22 s "
                      "after its last; no shortest run", {"maxPause": 0.7, "lead": 0.10, "tail": 0.22, "minRun": 0.0}),
        # render.py's defaults for the look.
        "look": ("the `paper` palette, film grain at 0.06, no progress bar",
                 {"palette": "paper", "grain": 0.06, "progress": False}),
        # edl.py: the head is searched up to 0.45 s before the first word; reframe.py frames the face at 17 percent;
        # package.py takes the cover at 1 s.
        "opening": ("the head lands 0.02 to 0.45 s before the first word; the camera frames the face at 17 percent "
                    "of the width from the first frame; the cover is the frame at 1 s",
                    {"headSearch": 0.45, "face": 0.17, "cover": 1.0}),
        # edl.py's --max-pause, for the whole clip.
        "pauses": ("0.7 s throughout", {"first8": 0.7, "after": 0.7}),
        # reframe.py's cutZoom: a cut inside one shot alternates the camera's zoom.
        "pace": ("no rule in code; a cut inside one shot alternates the zoom between 1.0 and 1.12",
                 {"first8": None, "after": None, "cutZoom": [1.0, 1.12]}),
        # Clip.tsx: the plate fills the frame; the plan's spans lay a stage panel or a visual over it.
        "layout": ("`speaker`, with `stage` or `visual` where the plan's spans put them", {"layout": "speaker"}),
        # render.py's preset; each preset's own size and baseline (presets.ts).
        "captions": ("the preset's own size and baseline: 54 to 92 px, the baseline at 1,340 to 1,440 of 1,920 and "
                     "1,500 under a stage panel", {"preset": "lecture", "band": False, "minPx": None}),
        # Cards.tsx HookBar: a paper card at x 72, y 170 in 60 px type (52 on a wide frame), held to the plan's `to`.
        "layer": ("a paper card in the top left in 60 px type, held to the plan's `to`", {"style": "card"}),
        # edl.py: the tail is searched up to 0.6 s after the last word, near 0.22 s.
        "ending": ("the tail lands within 0.6 s of the last word; an end card where the plan has one",
                   {"afterWord": 0.6, "endCard": True}),
        # render.py's mix: limiter at 0.89, two-pass loudnorm to -14 LUFS, true peak -1 dBTP.
        "loudness": ("-14 LUFS, true peak -1 dBTP", {"lufs": -14, "truePeak": -1, "loudest3s": None}),
        # render.py's mix: a bed where the plan has one, at -22 dB, ducked 8 dB in one frame from 0.15 s before
        # words to 0.4 s after them, across gaps under 0.6 s, laid from its start and faded over the last 2 s.
        "bed": ("a bed only where the plan names one: -22 dB, ducked 8 dB while words play; it fades over the last 2 s",
                {"music": None, "gainDb": -22, "duckDb": 8, "underVoice": None, "attack": 0, "release": 0,
                 "gap": 0.6, "before": 0.15, "after": 0.4, "bar": None, "lastBeatDb": None}),
        # render.py's mix: the plan's effects, as many as it writes.
        "effects": ("as many as the plan writes", None),
        # audio.py: each piece of the voice fades to silence over 12 ms and in again, end to end.
        "joins": ("each piece fades out and in over 12 ms, end to end, with nothing under the join",
                  {"crossfade": None, "fade": 0.012, "align": None, "roomTone": False, "voiceKeep": None,
                   "voiceSpan": None}),
        "fps": ("30", 30),  # render.py's FPS
        # render.py draws a picture over the voice only where the plan's layout lays a `visual` span.
        "broll": ("only where the plan's layout lays a `visual` span; the plan's `broll` list is not drawn", None),
        "voice": ("the recording's own; cutroom speaks no narration", None),
        # reframe.py: cutZoom alternates the zoom at each cut; the follow eases between holds over 0.5 to 1.2 s; each
        # piece's frames are rounded on its own. pace.py: a punch-in lands on a sentence start or an emphasised word.
        "picture": ("a cut alternates the zoom between 1.0 and 1.12; the follow eases between holds with no limit on "
                    "its speed; each piece's frames are rounded on their own",
                    {"cutZoom": [1.0, 1.12], "cutChange": None, "eyesLevel": None, "moveMax": None, "zone": None,
                     "eyeZone": None, "cutAfter": None, "pieceStart": "piece", "punchOn": "word"}),
        # layout.ts: the preset's lead and hold (0.6 s for lecture), a page at least 0.5 s, a scrim only in the presets
        # that draw one.
        "captionTiming": ("the preset's own lead and hold; a page at least 0.5 s; a scrim where the preset has one",
                          None),
        # longrender.py: a full edit's subtitles, burned in sentence by sentence, a page of 84 characters at most broken
        # into two lines of 44. Under `calm` longrender.py times the pages itself; under a profile with a
        # `captionTiming` row that row times them.
        "subtitles": ("sentence subtitles of 84 characters at most, on two lines of 44", {"chars": 84, "lineChars": 44}),
    },

    "attention": {
        "base": "calm",
        "from": "DESIGN.md 4.1 to 4.4: Hydra's five hook rules, Meta's zone for Reels, Hydra's caption ids and "
                "`caption:native-sticker`, the platforms' own pages on the first seconds",
        "opening": ("the first word by 0.4 s; a cold open where the strongest second sits after the first third; "
                    "the first shot frames the face at up to 26 percent; the cover is the best-scored frame of the "
                    "first 3 s", OPENING),
        "pauses": ("0.45 s in the first 8 s, then 0.7 s", {"first8": 0.45, "after": 0.7}),  # DESIGN.md 4.2 item 2
        # DESIGN-2.md 5.3: no piece is too short to read. A run of words shorter than the cut report's shortest piece
        # that a pause split off rejoins its neighbour with the pause (edl.py merge_short).
        "cutPoints": ("as `calm`, with no piece under 1.2 s",
                      {"maxPause": 0.7, "lead": 0.10, "tail": 0.22, "minRun": CUT_REPORT["shortest"]}),
        # DESIGN.md 4.3 item 6, with the punch-in of DESIGN-2.md section 10 item 3.
        "pace": ("3 s in the first 8, then 6 s; a punch-in of 1.15 fills a longer gap",
                 {"first8": 3, "after": 6, "punchIn": 1.15}),
        # DESIGN.md 4.3 item 5: the band, the size and verdict for the opening's words.
        "captions": ("verdict for the opening's words, then the preset the content calls for; inside the band, "
                     "baselines at 1,248 of 1,920 or above; 64 px or more",
                     {"preset": "lecture", "band": True, "minPx": 64, "opening": OPENING["captions"]}),
        # DESIGN.md 4.3 item 3; `hold` 3 is its example.
        "layer": ("the sticker: who this is, what is at stake, the number; held 3 s", {**STICKER, "hold": 3}),
        "ending": ("0.8 s or less after the last word unless a part has a `tail`; no end card", ENDING),
        "bed": ("a bed only where the plan names one, 12 LU under the voice; it ends on the last beat of a bar at the "
                "final frame", {"music": None, **DUCK}),
        "joins": ("crossfaded over the room's tone; the voice within 3 dB across a join", JOINS),
        "picture": ("every cut changes the size by 15 percent with the eyes level; moves cross a seventh of the width a "
                    "second at most; each piece starts on its edit time; a punch-in lands on a move", PICTURE),
        "captionTiming": ("a page arrives 0.1 s before its word, stays 0.3 s for a word and 5/6 to 7 s for a page, half "
                          "a second past its last word; 20 characters a second in English; it ends on a cut near its "
                          "end; a scrim where the picture is bright", CAPTION_TIMING),
        "loudness": ("-14 LUFS", loud(-14)),  # DESIGN.md 4.4 item 3 with DESIGN-2.md 5.2 item 3
        "openingReport": ("DESIGN.md 4.4", OPENING_REPORT),
        "cutReport": ("DESIGN-2.md 5.3 and 5.4", CUT_REPORT),
        "titles": ("DESIGN-2.md 6.2: paid, front-loaded, sized, adds, plain; three kept", TITLES),
    },

    "stream": {
        "base": "attention",
        "from": "Clipping campaigns' briefs ask for 9:16, 15 to 60 seconds, captions burned in and \"the streamer's face "
                "above the gameplay\". Twitch's own clips run 5 to 60 seconds. "
                "Reactions drew more than explanations in the one comparison that exists (three streamers' reactions at "
                "9.8 million views against 4.3 million for the largest breakdown). Nothing else is measured about gaming "
                "clips: no platform publishes how length, a face box or a reaction cut moves their views, so the length "
                "band and the two effects are starting values that the rows' results move. A stream recorded at 60 frames "
                "a second stays at 60, since YouTube asks for the rate a video was recorded at and a game's motion is its "
                "picture.",
        "who": ("A fan of the game or the streamer, scrolling", None),
        "job": ("cut", ["cut"]),
        "placements": ("`shorts`, `tiktok`, `reels`", ["shorts", "tiktok", "reels"]),
        "length": ("15 to 40 s, or the brief's", [15, 40]),
        "spine": ("the streamer's speech, with the loud seconds as marks", "source"),
        # A cold open wherever the strongest second sits after the start: always.
        "opening": ("the reaction first, always a cold open", {**OPENING, "coldOpenAfter": 0}),
        "layout": ("`split`, the face above the game", {"layout": "split", "faceOn": "top"}),
        "pace": ("the game moves by itself; one punch-in on the face at the reaction",
                 {"first8": None, "after": None, "punchIn": 1.15, "punchIns": 1}),
        "pauses": ("0.35 s in the first 8 s, then 0.5 s", {"first8": 0.35, "after": 0.5}),
        "captions": ("one to three words, the key word coloured, on the seam, 72 px or more",
                     {"preset": "verdict", "band": True, "minPx": 72, "opening": OPENING["captions"]}),
        "captionTiming": ("every page a word page: it arrives 0.1 s before its word and stays 0.3 to 7 s, half a second "
                          "past its last word; 20 characters a second in English, or as long as its words take to say "
                          "where they are said faster; it ends on a cut near its end; a scrim where the picture is "
                          "bright", WORD_PAGES),
        "layer": ("who this is and what is at stake, held for the whole clip", {**STICKER, "hold": "all"}),
        "broll": ("none; a second picture only as a comparison", {**BROLL, "share": 0}),
        "voice": ("the streamer's", None),
        "bed": ("the stream's own sound", {"music": False, **DUCK}),
        "effects": ("two at most, on the reaction", {"most": 2}),
        "loudness": ("-14 LUFS", loud(-14)),
        "ending": ("the beat after the reaction; a loop is a slot", ENDING),
        "fps": ("the stream's, up to 60", {"fromSource": True, "max": 60}),
        "openingReport": ("DESIGN.md 4.4: the game moves by itself, so no line on changes of picture; captions 72 px",
                          {**FEED_OPENING_REPORT, "firstChange": None, "stillFirst8": None, "stillAfter": None,
                           "captionMinPx": 72}),
    },

    "talk": {
        "base": "attention",
        "from": "LinkedIn's own marketing blog says 92 percent of mobile viewers watch with the sound off, asks for under "
                "two minutes and says to \"make the first six seconds count\" (through Social Media Today, 5 June 2025; "
                "LinkedIn sells ads). Its ads page asks for \"the most impactful content in the first 10 seconds\". "
                "Word-by-word captions cost a little understanding: in the one study, words shown one at a time gave "
                "comprehension \"similar, but slightly inferior\" with a higher load on the viewer (Nishi and others, 2024, "
                "12 and 18 participants), so a talk, where a missed word loses the argument, keeps sentence captions. "
                "Experts who added B-roll to talking videos covered 13.2 percent of the runtime (Huber and others, CHI "
                "2019), which is the eighth in the table.",
        "who": ("People who follow ideas, many with the sound off", None),
        "job": ("cut", ["cut"]),
        "placements": ("`linkedin`, `x`, `shorts`, `reels`", ["linkedin", "x", "shorts", "reels"]),
        "length": ("30 to 75 s", [30, 75]),
        "spine": ("the speaker's words", "source"),
        "opening": ("the strongest line first", OPENING),
        # DESIGN.md 4.3 item 4: `strip` where the speaker crop would be enlarged more than twice (cutroom/layouts.py).
        "layout": ("`speaker`, `stage` or `strip`", {"layout": ["speaker", "stage", "strip"], "stripOver": 2.0}),
        "pace": ("3 s in the first 8, then 6 s", {"first8": 3, "after": 6, "punchIn": 1.15}),
        "pauses": ("0.45 s, then 0.7 s", {"first8": 0.45, "after": 0.7}),
        "captions": ("a sentence at a time with one key word; the opening's words large",
                     {"preset": "lecture", "band": True, "minPx": 64, "opening": OPENING["captions"]}),
        "layer": ("the claim, the number or the stake, held 3 s", {**STICKER, "hold": 3}),
        # DESIGN-2.md 6.1 item 7: 2 to 4 s each; Huber and others' 13.2 percent of the runtime (above).
        "broll": ("the speaker's own slides first, stock where the words are literal, about an eighth of the runtime",
                  {**BROLL, "share": 0.125, "each": [2, 4]}),
        "voice": ("the speaker's", None),
        "bed": ("the room's own tone", {"music": False, **DUCK}),
        "effects": ("two a minute at most, on graphics", {"perMinute": 2}),
        "loudness": ("-14 LUFS", loud(-14)),
        "ending": ("the finished sentence and its beat", ENDING),
        "fps": ("30", 30),
        "openingReport": ("DESIGN.md 4.4, with the layer at 72 px", FEED_OPENING_REPORT),
    },

    "ad": {
        "base": "attention",
        "from": "TikTok recommends 21 to 34 seconds for most ads and LinkedIn 15 to 30. Hydra measured a set of saved "
                "ads at a cut every 1.3 to 3 seconds and at -17 to -19 LUFS. What an ad says and when it names its "
                "product is Hydra's form card. The profile holds the mechanics under it.",
        "who": ("A stranger who did not ask to see it", None),
        "job": ("cut or make", ["cut", "make"]),
        "placements": ("`reels-ad`, `tiktok-ad`", ["reels-ad", "tiktok-ad"]),
        "length": ("15 to 34 s", [15, 34]),
        "spine": ("a take's words or a narration", ["source", "voice"]),
        "opening": ("Hydra's five hook rules; the form says when the product is named", OPENING),
        "layout": ("the form's", None),
        "pace": ("1.3 to 3 s", {"first8": 3, "after": 3, "fastest": 1.3, "punchIn": 1.15}),
        "pauses": ("0.35 s", {"first8": 0.35, "after": 0.35}),
        "captions": ("one to three words",
                     {"preset": "verdict", "band": True, "minPx": 64, "opening": OPENING["captions"]}),
        "captionTiming": ("every page a word page: it arrives 0.1 s before its word and stays 0.3 to 7 s, half a second "
                          "past its last word; 20 characters a second in English, or as long as its words take to say "
                          "where they are said faster; it ends on a cut near its end; a scrim where the picture is "
                          "bright", WORD_PAGES),
        "layer": ("the form's sticker", {**STICKER, "hold": 3}),
        "broll": ("the product's own screens first, then stock, densely", BROLL),
        "voice": ("the host's take or a narrator", NARRATION),
        "bed": ("music, 12 LU under the voice", {"music": True, **DUCK}),
        "effects": ("a few a minute, on events", {"perMinute": 3}),  # a few: three, a starting value the rows move
        "loudness": ("-17 LUFS", loud(-17)),
        "ending": ("the form's ending", ENDING),
        "fps": ("30", 30),
        "openingReport": ("DESIGN.md 4.4, with the picture changing every 3 s throughout",
                          {**FEED_OPENING_REPORT, "stillAfter": 3.0}),
        "cutReport": ("DESIGN-2.md 5.3 and 5.4, at -17 LUFS", {**CUT_REPORT, "lufs": -17}),
    },

    "story": {
        "base": "attention",
        "from": "In the same CHI study the mean inserted clip ran 3.7 seconds. Videos whose B-roll followed the words "
                "were rated higher by 580 raters (2.9 against 2.6). The band of 2 to 4 seconds comes from there and from "
                "Hydra's measurement of generated stories.",
        "who": ("A curious scroller, with no face on screen", None),
        "job": ("make", ["make"]),
        "placements": ("`shorts`, `reels`, `tiktok`", ["shorts", "reels", "tiktok"]),
        "length": ("25 to 50 s", [25, 50]),
        "spine": ("a narration", "voice"),
        "opening": ("the claim or the number in the first sentence, over a picture already moving", OPENING),
        "layout": ("B-roll throughout", {"layout": "broll"}),
        "pace": ("2 to 4 s", {"first8": 4, "after": 4, "fastest": 2, "punchIn": 1.15}),
        "pauses": ("the narration sets them", None),
        "captions": ("one to three words",
                     {"preset": "verdict", "band": True, "minPx": 64, "opening": OPENING["captions"]}),
        "captionTiming": ("every page a word page: it arrives 0.1 s before its word and stays 0.3 to 7 s, half a second "
                          "past its last word; 20 characters a second in English, or as long as its words take to say "
                          "where they are said faster; it ends on a cut near its end; a scrim where the picture is "
                          "bright", WORD_PAGES),
        "layer": ("the title line, on frame 0", {**STICKER, "hold": 3}),
        # The opening is the claim over a picture already moving, so a cutaway may cover it; 2 to 4 s as the pace row.
        "broll": ("wall to wall", {**BROLL, "share": 1.0, "each": [2, 4], "clear": False, "wall": True}),
        "voice": ("a narrator, one per account", NARRATION),
        "bed": ("music, 12 LU under the voice", {"music": True, **DUCK}),
        "effects": ("on the picture changes that matter", None),
        "loudness": ("-14 LUFS", loud(-14)),
        "ending": ("the last line, on a bar of the bed", {**ENDING, "onBar": True}),
        "fps": ("30", 30),
        "openingReport": ("DESIGN.md 4.4, with no face and the picture changing every 4 s",
                          {**FEED_OPENING_REPORT, "faceMinFrac": None, "firstChange": 4.0, "stillFirst8": 4.0,
                           "stillAfter": 4.0, "endAfterWord": None}),
    },

    "promo": {
        "base": "attention",
        "from": "Craft rules for a film led by music: a build to one peak, cuts on whole bars, an ending on the peak. "
                "They are craft, not a measurement.",
        "who": ("A room or a feed, led by music", None),
        "job": ("make", ["make"]),
        "placements": ("`screen`, `youtube`, the feeds", ["screen", "youtube", "shorts", "tiktok", "reels"]),
        "length": ("15 to 90 s", [15, 90]),
        "spine": ("a music track", "music"),
        "opening": ("a mystery or a promise on the first beat", OPENING),
        "layout": ("B-roll and graphics throughout", {"layout": "broll"}),
        "pace": ("the beat", {"first8": None, "after": None, "onBeat": True}),
        "pauses": ("none", None),
        "captions": ("none, or the lyric",
                     {"preset": "verdict", "band": True, "minPx": 64, "opening": OPENING["captions"], "off": True}),
        "layer": ("the brand, at the start and the end", {**STICKER, "hold": 3}),
        "broll": ("wall to wall", {**BROLL, "share": 1.0, "clear": False, "wall": True}),
        "voice": ("none, or one line", NARRATION),
        "bed": ("the track itself", {"music": True, **DUCK}),
        "effects": ("on the hits", None),
        "loudness": ("-14 LUFS", loud(-14)),
        "ending": ("its peak", {"onPeak": True, "endCard": False}),
        "fps": ("30", 30),
        "openingReport": ("DESIGN.md 4.4 for the layer, the silence and the enlargement; a film led by music has no "
                          "first word or captions to judge",
                          {**FEED_OPENING_REPORT, "firstWord": None, "wordsBy3s": None, "faceMinFrac": None,
                           "firstChange": None, "stillFirst8": None, "stillAfter": None, "captionCover": None,
                           "captionMinPx": None, "endAfterWord": None}),
    },

    "lecture": {
        "base": "calm",
        "from": "YouTube measures a video's intro as the share still watching after 30 seconds and says of a dip: "
                "\"consider introducing the compelling content earlier\". In 6.9 million viewing sessions on edX, median "
                "watching stopped by six minutes whatever the length, videos that alternated the speaker with slides held "
                "better than slides alone and editors' removal of fillers and pauses is the paper's own advice (Guo, Kim "
                "and Rubin, 2014; a later Stanford study found the six-minute rule too simple for courses taken for "
                "credit). So the teaser and the first claim sit inside 30 seconds and a chapter starts every three to "
                "eight minutes.",
        "who": ("Someone who chose the whole talk", None),
        "job": ("edit", ["edit"]),
        "placements": ("`youtube`", ["youtube"]),
        "length": ("the talk, cut tight", None),
        "spine": ("the speaker's words", "source"),
        "opening": ("a teaser of three or four lines, the title, then the first claim before 30 s",
                    {"teaserLines": [3, 4], "firstClaimBy": 30, "chapterEvery": [180, 480]}),
        "layout": ("the multicam director's", {"layout": "multicam"}),
        "pace": ("6 to 14 s, on sentence ends", {"first8": 14, "after": 14, "fastest": 6, "onSentenceEnd": True}),
        "pauses": ("0.7 s", {"first8": 0.7, "after": 0.7}),
        # DESIGN-2.md 5.3: no piece is too short to read; a full edit has always cut at 1.2 s (longplan.py).
        "cutPoints": ("as `calm`, with no piece under 1.2 s",
                      {"maxPause": 0.7, "lead": 0.10, "tail": 0.22, "minRun": CUT_REPORT["shortest"]}),
        "captions": ("sentence subtitles, two lines", {"preset": "lecture", "band": False, "minPx": None}),
        "layer": ("the title card", {"style": "card"}),
        "broll": ("graphics on what is said, 6 to 20 s each", {**BROLL, "each": [6, 20]}),
        "voice": ("the speaker's", None),
        "bed": ("none; music under the teaser and the title", {"music": False, "underTeaser": True, **DUCK}),
        "joins": ("crossfaded over the room's tone; the voice within 3 dB across a join", JOINS),
        "picture": ("every cut changes the size by 15 percent with the eyes level; moves cross a seventh of the width a "
                    "second at most; each piece starts on its edit time", PICTURE),
        "captionTiming": ("subtitles: arriving 0.1 s before their words, 5/6 to 7 s a page, 20 characters a second in "
                          "English; a scrim where the picture is bright", CAPTION_TIMING),
        # DESIGN-2.md 5.1: Netflix's two lines of 42 characters; the subtitles are timed by the row above.
        "subtitles": ("two lines of 42 characters at most", {"chars": 84, "lineChars": 42}),
        "effects": ("one a chapter at most", {"perChapter": 1}),
        "loudness": ("-14 LUFS", loud(-14)),
        "ending": ("the last 20 s kept clear for YouTube's end screen", {"clearEnd": 20}),
        "fps": ("the camera's", {"fromSource": True}),
        "openingReport": ("DESIGN.md 4.4 for a long edit: the picture changes within 14 s and pauses run to 0.7 s",
                          {**OPENING_REPORT, "firstWord": None, "wordsBy3s": None, "layerMinPx": None,
                           "faceMinFrac": None, "firstChange": 14.0, "stillFirst8": 14.0, "stillAfter": 14.0,
                           "silenceMin": 0.7, "captionMinPx": None, "endAfterWord": None}),
        "cutReport": ("DESIGN-2.md 5.3 and 5.4", CUT_REPORT),
        "titles": ("DESIGN-2.md 6.2: paid, front-loaded, sized, adds, plain; three kept", TITLES),
    },
}

# The audience profiles of DESIGN-2.md 4.2 in its order; FEED holds the five that go to a feed.
AUDIENCES = ["stream", "talk", "ad", "story", "promo", "lecture"]
FEED = ["stream", "talk", "ad", "story", "promo"]

# The rows of DESIGN-2.md 4.2's table, in its order, with the words it heads them with.
TABLE_ROWS = [
    ("who", "Who watches"), ("job", "Job"), ("placements", "Usual placements"), ("length", "Length"),
    ("spine", "Spine"), ("opening", "Opening"), ("layout", "Layout"),
    ("pace", "The picture changes at least every"), ("pauses", "Pauses cut when longer than"),
    ("captions", "Captions"), ("layer", "Layer"), ("broll", "B-roll"), ("voice", "Voice"), ("bed", "Bed"),
    ("effects", "Effects"), ("loudness", "Loudness"), ("ending", "Ending"), ("fps", "Frame rate"),
]

# Rows that fill fields of a plan: the row's name and the field it fills ("" for fields at the plan's top level).
PLAN_ROWS = {"cutPoints": "", "look": "", "captions": "captions", "layer": "layer"}

# Hydra's caption ids, as DESIGN.md 4.3 item 5 maps them onto the presets. A plan's `captions.preset`
# may name a preset or one of these ids. `caption:native-sticker` is the layer's sticker, not a caption.
CAPTION_IDS = {
    "caption:word-key": {"preset": "verdict"},
    "caption:plain": {"preset": "lecture", "unspokenOpacity": 1},  # lecture with the unspoken words at full strength
}

# ---------------------------------------------------------------- the placements

# DESIGN-2.md 4.3. Each row is the table's words and its value, as for the profiles. `frame` names the
# renderer's formats; `length` is seconds; `clear` is the zone kept clear; `post` is what the post carries; `sounds`
# is whether its app adds a sound at posting, where `package` notes that a trending one is chosen for a video whose
# profile burns in no bed (DESIGN-2.md 6.4 item 3).
PLACEMENTS = {
    "shorts": {
        "from": "YouTube's blog of 3 October 2024 and Hydra's `packaging.md`; YouTube publishes no zone",
        "frame": ("1080 by 1920", ["9x16"]),
        "length": ("up to 3 min", {"max": 180}),
        "clear": ("as `reels`", ZONE),
        # `front`: what matters sits in the first 50 characters, since "viewers may only see part of your title".
        "post": ("a title of up to 100 characters", {"title": 100, "front": 50}),
        "sounds": ("a sound from the app's own library, added at posting", True),
    },
    "tiktok": {
        "from": "TikTok's posting guide; it publishes overlay files and no numbers",
        "frame": ("1080 by 1920", ["9x16"]),
        "length": ("up to 10 min through its API", {"max": 600}),
        "clear": ("as `reels`", ZONE),
        "post": ("a caption whose first line is the title", {"titleLine": 1}),
        "sounds": ("a sound from the app's own library, added at posting", True),
    },
    "reels": {
        "from": "Meta's Ads Guide for Reels, Instagram's API reference, cutroom's "
                "`docs/research/01-commercial-apps-and-editing-craft.md` and Hydra's `packaging.md`",
        "frame": ("1080 by 1920; the cover's centre 3:4 shows on the grid", ["9x16"]),
        "length": ("3 s to 15 min; shown to strangers up to 3 min", {"min": 3, "max": 900, "strangers": 180}),
        "clear": ("the top 14 percent, the bottom 35 percent, 6 percent at each side", ZONE),
        "post": ("a caption, five hashtags at most", {"hashtags": 5}),
        "sounds": ("a sound from the app's own library, added at posting", True),
    },
    "reels-ad": {
        "from": "Meta's Ads Guide; TikTok's advertising guide",
        "frame": ("1080 by 1920", ["9x16"]),
        "length": ("TikTok: 21 to 34 s recommended", {"advised": [21, 34]}),
        "clear": ("the same zone", ZONE),
        "post": ("primary text of 44 characters", {"primaryText": 44}),
        "sounds": ("none added at posting: an ad carries its own bed", False),
    },
    "tiktok-ad": {
        "from": "Meta's Ads Guide; TikTok's advertising guide",
        "frame": ("1080 by 1920", ["9x16"]),
        "length": ("TikTok: 21 to 34 s recommended", {"advised": [21, 34]}),
        "clear": ("the same zone", ZONE),
        "post": ("primary text of 44 characters", {"primaryText": 44}),
        "sounds": ("none added at posting: an ad carries its own bed", False),
    },
    "linkedin": {
        "from": "LinkedIn Help, answers a548372, 85306, a6290168 and a424737",
        "frame": ("1080 by 1350; 1080 by 1920 where the clip is also made for the feeds", ["4x5", "9x16"]),
        "length": ("3 s to 15 min; under 2 min advised", {"min": 3, "max": 900, "advised": 120}),
        "clear": ("in the tall file, everything that matters inside the centre 4:5, since its vertical feed may crop "
                  "a tall video at every side", {"centre": "4x5"}),
        "post": ("a post whose first 150 characters do the work, which is the length LinkedIn gives for an ad's text",
                 {"first": 150}),
        "sounds": ("none added at posting", False),
    },
    "x": {
        "from": "cutroom's `docs/research/01-commercial-apps-and-editing-craft.md` and Hydra's `packaging.md`",
        "frame": ("1920 by 1080 or 1080 by 1080", ["16x9", "1x1"]),
        "length": ("140 s on a free account", {"max": 140}),
        "clear": ("the frame's edge", None),
        "post": ("one sentence that stands alone", {"sentences": 1}),
        "sounds": ("none added at posting", False),
    },
    "youtube": {
        "from": "YouTube Help, answers 9884579, 6388789 and 13861714",
        "frame": ("1920 by 1080, or the camera's own size up to 2160", ["16x9"]),
        "length": ("any; at least three chapters of 10 s or more, the first at 0:00", {"chapters": 3, "chapterMin": 10}),
        "clear": ("the last 20 s, for the end screen", {"end": 20}),
        "post": ("up to three titles and thumbnails for YouTube's own test", {"titles": 3, "title": 100, "front": 50}),
        "sounds": ("none added at posting", False),
    },
    "screen": {
        "from": "Craft for a screen in a room, where the bottom of the frame is lost behind heads",
        "frame": ("1920 by 1080", ["16x9"]),
        "length": ("the brief's", None),
        "clear": ("the bottom fifth, lost behind heads", {"bottom": 0.2}),
        "post": ("nothing", None),
        "sounds": ("none added at posting", False),
    },
}

PLACEMENT_ROWS = [("frame", "Frame"), ("length", "Length"), ("clear", "Kept clear"), ("post", "What its post carries"),
                  ("sounds", "Sound at posting"), ("from", "From")]


# ---------------------------------------------------------------- reading the table

class ProfileError(ValueError):
    """A name that is not a profile or not a placement."""


def known(name, table, what):
    """`name` when the table has it; else a ProfileError that names the nearest."""
    if name in table:
        return name
    near = difflib.get_close_matches(str(name), list(table), n=1)
    raise ProfileError(f"`{name}` is not a {what}" + (f"; did you mean `{near[0]}`" if near else "")
                       + f" (the {what}s: {', '.join(table)})")


def row(profile, name):
    """(words, value) of a row, from the profile or the profile it starts from; None where neither sets it."""
    p = PROFILES[known(profile, PROFILES, "profile")]
    while p is not None:
        if name in p:
            return p[name]
        p = PROFILES[p["base"]] if p["base"] else None
    return None


def value(profile, name):
    """The value of a row: what the code reads."""
    r = row(profile, name)
    return r[1] if r else None


def words(profile, name):
    """The words of a row: what DESIGN-2.md 4.2 prints, or what today's code does."""
    r = row(profile, name)
    return r[0] if r else None


def rows(profile):
    """Every row a profile has, its own and its bases', in the order they are first set."""
    chain, p = [], PROFILES[known(profile, PROFILES, "profile")]
    while p is not None:
        chain.append(p)
        p = PROFILES[p["base"]] if p["base"] else None
    names = []
    for p in reversed(chain):
        names += [k for k in p if k not in ("base", "from") and k not in names]
    return names


def merge(under, over):
    """`over` laid on `under`: objects merge key by key, any other value in `over` wins."""
    if not isinstance(under, dict) or not isinstance(over, dict):
        return over
    out = dict(under)
    for k, v in over.items():
        out[k] = merge(under[k], v) if k in under else v
    return out


def defaults(profile):
    """The fields a profile fills in a plan, as a plan holds them."""
    out = {}
    for name, field in PLAN_ROWS.items():
        v = value(profile, name)
        if v is None:
            continue
        out = merge(out, {field: v} if field else v)
    return out


def resolve(plan):
    """The plan with its profile's defaults under its own values, so a value written in the plan wins.

    The layer is read from `layer`, or from `hook`, its old name; the result names it `layer` only and
    holds one only where the plan writes one. Raises ProfileError for a profile that does not exist."""
    profile = plan.get("profile") or "calm"
    out = merge(defaults(profile), {k: v for k, v in plan.items() if k not in ("layer", "hook")})
    written = plan.get("layer", plan.get("hook"))
    if written:
        out["layer"] = merge(value(profile, "layer") or {}, written)
    else:
        out.pop("layer", None)
    out["profile"] = profile
    return out


def caption_style(name):
    """A plan's `captions.preset` as the renderer reads it: {"preset": name} or a Hydra caption id's mapping."""
    return dict(CAPTION_IDS.get(name, {"preset": name}))


def thresholds(report):
    """A report's numbers for every profile that judges it: {"opening" | "cut": {profile: numbers}}."""
    key = {"opening": "openingReport", "cut": "cutReport"}[report]
    return {name: value(name, key) for name in PROFILES if value(name, key) is not None}


def as_data():
    """Every profile and placement, each row as its words and its value, for `cutroom profiles --json`."""
    def table(entry, names):
        return {n: ({"words": entry[n][0], "value": entry[n][1]} if isinstance(entry[n], tuple) else entry[n])
                for n in names}
    return {
        "zone": ZONE,
        "profiles": {name: {"base": p["base"], "from": p["from"],
                            "rows": {n: {"words": words(name, n), "value": value(name, n)} for n in rows(name)}}
                     for name, p in PROFILES.items()},
        "placements": {name: table(p, [k for k, _ in PLACEMENT_ROWS]) for name, p in PLACEMENTS.items()},
        "captionIds": CAPTION_IDS,
    }


# ---------------------------------------------------------------- printing

# The rows of the numbers table that `cutroom profiles` prints, a row's keys each on a line of their own.
NUMBER_ROWS = ["length", "opening", "layout", "pace", "pauses", "captions", "layer", "broll", "voice", "bed",
               "joins", "effects", "loudness", "ending", "fps", "cutPoints", "look", "openingReport", "cutReport",
               "titles", "picture", "captionTiming", "subtitles"]


def shown(v):
    """A value as the numbers table prints it."""
    if v is None:
        return "-"
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, float):
        return f"{round(v, 3):g}"
    if isinstance(v, (list, tuple)):
        return " to ".join(map(shown, v)) if len(v) == 2 and all(isinstance(x, (int, float)) for x in v) \
            else ", ".join(map(shown, v))
    if isinstance(v, dict):
        return ", ".join(f"{k} {shown(x)}" for k, x in v.items())
    return str(v)


def tables():
    """The tables of DESIGN-2.md section 4 and every number a profile sets, as text."""
    out = ["Profiles: who watches (DESIGN-2.md 4.2)", ""]
    for name, heading in TABLE_ROWS:
        out.append(heading)
        out += [f"  {p:<8} {words(p, name)}" for p in AUDIENCES]
        out.append("")
    out += ["Where each profile's values come from", ""]
    out += [f"  {p:<9} {PROFILES[p]['from']}" for p in PROFILES]
    names = list(PROFILES)
    lines = []
    for r in NUMBER_ROWS:
        vals = [value(p, r) for p in names]
        keys = list(dict.fromkeys(k for v in vals if isinstance(v, dict) for k in v))
        if keys:
            lines += [[f"{r}.{k}", *(shown(v.get(k)) if isinstance(v, dict) else "-" for v in vals)] for k in keys]
        else:
            lines.append([r, *map(shown, vals)])
    widths = [max(len(x[i]) for x in [["", *names], *lines]) for i in range(len(names) + 1)]
    out += ["", "The numbers each profile sets; calm is a plan that names no profile", ""]
    for x in [["", *names], *lines]:
        out.append("  " + "  ".join(c.ljust(w) for c, w in zip(x, widths)).rstrip())
    out += ["", "Placements: where it goes (DESIGN-2.md 4.3)", ""]
    for name, p in PLACEMENTS.items():
        out.append(name)
        out += [f"  {heading:<22} {p[r][0] if isinstance(p[r], tuple) else p[r]}" for r, heading in PLACEMENT_ROWS]
        out.append("")
    out.append(f"The zone kept clear on an upright frame: the top {ZONE['top']:.0%}, the bottom {ZONE['bottom']:.0%} and "
               f"{ZONE['side']:.0%} at each side".replace("%", " percent"))
    return "\n".join(out)
