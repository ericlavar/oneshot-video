# Credits for the test fixture

Both recordings here are cut from works under the Creative Commons Attribution 3.0 licence and are shared under the same licence, with the attribution below.

## talk.mp4

- **What:** 40 seconds of a commencement speech, from 3:27.4 to 4:07.4, scaled to 1280x720 and encoded again. One person speaks at a lectern; a second face sits silent at the right edge.
- **Source:** "Sheryl Sandberg Gives UC Berkeley Commencement Keynote Speech"
- **Page:** https://commons.wikimedia.org/wiki/File:Sheryl_Sandberg_Gives_UC_Berkeley_Commencement_Keynote_Speech.webm (first published at https://www.youtube.com/watch?v=iqm-XEqpayc)
- **Maker:** UC Berkeley
- **Licence:** CC BY 3.0, https://creativecommons.org/licenses/by/3.0/

## stream.mp4

- **What:** 20 seconds built to the shape of a stream, 1280x720 at 60 frames a second. The game fills the frame; a box of 384x216 in its lower left corner shows the speaker of the talk above from 4:12.2 to 4:32.2 of the same speech. The sound is that span's sound.
- **Game footage:** "SuperTuxKart 2.x GP with 24% handicap and road tracks (open source Mario Kart-like Linux game)", from 1:14.5 to 1:34.5, scaled from 1920x1080 at its own 60 frames a second
- **Page:** https://commons.wikimedia.org/wiki/File:SuperTuxKart_2.x_GP_with_24%25_handicap_and_road_tracks_(open_source_Mario_Kart-like_Linux_game).webm (first published at https://www.youtube.com/watch?v=D1infmwrJhc)
- **Maker:** kimden STK. SuperTuxKart is free and open-source software by the SuperTuxKart team.
- **Licence:** CC BY 3.0, https://creativecommons.org/licenses/by/3.0/
- **Speaker and sound:** UC Berkeley, as for talk.mp4, CC BY 3.0

## The transcripts and plans

- `talk.words.json`, `talk.transcript.txt`, `stream.words.json` and `stream.transcript.txt` were made once from the two recordings with `cutroom/transcribe.py` (Whisper large-v3-turbo for the words, Parakeet TDT 0.6B v3 for their times), so the tests need no speech model. Each names its recording by its path in this repository. They carry the licence and the attribution of the recording they transcribe.
- `talk.plan.json` and `stream.plan.json` were written for the tests.
