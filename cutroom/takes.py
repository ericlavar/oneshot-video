"""Several recordings in one project: takes laid end to end on the project's clock (DESIGN-2.md 3.4 item 2).

Files of one event (a second camera, a separate recorder) share a clock, which `cutroom ingest` finds by
cross-correlating their sound. Takes share no event, so `cutroom ingest --takes` lays them end to end in the order given:
each holds the stretch of the project's clock from its `at` for its `duration`, which project.json lists under
`takes`. `cutroom words` on the project transcribes each take once and writes one transcript whose words run end to
end on that clock, each naming its `file`. A plan cut from takes copies the list into `source.takes` and writes its
edit as word ranges, as a plan cut from one recording does. A part of the edit stays inside one take.

`cutroom plan` then writes on each piece (`segments`) the file it comes from and the second of that file where it
starts (`file` and `in`); the piece runs from there for its length, `b` less `a`. Every step that reads a piece's
picture or sound reads it from that file: the face track, the plate, the voice and its cleaning, the punch-in's
moves and the reports.
"""
from pathlib import Path


class TakeError(Exception):
    """A plan or a transcript that does not fit its takes: a part across two takes, a word of no take."""


def of(plan):
    """The plan's takes, [{"path", "at", "duration"}] in their order on the clock; empty for one recording."""
    return list(((plan or {}).get("source") or {}).get("takes") or [])


def picture(plan):
    """The recording whose size and rate stand for the plan's picture: its `source.video`, else its first take."""
    source = plan.get("source") or {}
    if source.get("video") or not source.get("takes"):
        from cutroom.camera import source_file

        return source_file(source.get("video", ""))
    return Path(source["takes"][0]["path"]).expanduser()


def named(takes, file):
    """The take of `file`, a path as the transcript's words name it; None where no take is that file."""
    return next((take for take in takes if take["path"] == file), None)


def piece(plan, s):
    """(the file, the second of it where the piece starts) for one resolved piece of the plan."""
    if s.get("file"):
        return Path(s["file"]).expanduser(), float(s["in"])
    return picture(plan), float(s["a"])


def sound(take):
    """The take's sound read on the project's clock (cutroom/audiosrc.py): its time is the clock's less its `at`."""
    from cutroom.audio import AudioSrc

    return AudioSrc({"video": take["path"], "audio": {"path": take["path"], "offset": -float(take["at"])}})


def sound_of(plan, s):
    """The sound of one resolved piece on the project's clock: its take's where it names a file, else the plan's
    source."""
    from cutroom.audio import AudioSrc

    take = named(of(plan), s["file"]) if s.get("file") else None
    return sound(take) if take else AudioSrc(plan["source"])


def parts(edit, W, takes):
    """Each part's take, in the edit's order. A part whose words run across the end of one take into the next stops the
    plan with the two takes and the words at the seam; a word of no take stops it too."""
    out = []
    for n, part in enumerate(edit):
        i, j = part["words"]
        files = [W[k].get("file") for k in range(i, j + 1)]
        for k, f in zip(range(i, j + 1), files):
            if named(takes, f) is None:
                raise TakeError(f"word #{k} '{W[k]['w']}' names {f}, which is none of the plan's `source.takes`: "
                                "transcribe the takes the plan names with `cutroom words` on their project")
        for k in range(i, j):
            if files[k - i] != files[k + 1 - i]:
                a, b = named(takes, files[k - i]), named(takes, files[k + 1 - i])
                before = " ".join(W[m]["w"] for m in range(max(i, k - 3), k + 1))
                after = " ".join(W[m]["w"] for m in range(k + 1, min(j, k + 4) + 1))
                raise TakeError(f"edit[{n}] (#{i} to #{j}) runs across the end of take {takes.index(a) + 1} "
                                f"({Path(a['path']).name}) into take {takes.index(b) + 1} ({Path(b['path']).name}): "
                                f"\"... {before}\" | \"{after} ...\" (#{k} | #{k + 1}). A part stays inside one take: "
                                f"end it at #{k} and start the next part at #{k + 1}")
        out.append(named(takes, files[0]))
    return out


def resolved(segs, W, takes):
    """The pieces with the file each comes from and the second of it where it starts (`file`, `in`)."""
    for s in segs:
        take = named(takes, W[s["w"][0]]["file"])
        s["file"] = take["path"]
        s["in"] = round(s["a"] - take["at"], 3)
    return segs
