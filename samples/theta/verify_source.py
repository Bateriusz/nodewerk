"""Manual Theta source-clock witness; use the ordinary Nodewerk composer.

This does not qualify a delivery archive, native execution or reference fidelity.
"""

from argparse import ArgumentParser
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import sys


RATE = 48000


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def tick(beat):
    require(type(beat) is int and beat >= 0, "expected a nonnegative integer beat")
    return (beat * 480000 + 22) // 23


def check_source(film, document, ledger, reads):
    """Check authoring intent against the already admitted ordinary composition."""
    require(film.rate == RATE and (film.width, film.height) == (1920, 1080),
            "source clock or authored canvas changed")
    rows = ledger["clips"]
    require(bool(rows) and len(rows) == len(film.clips), "clip inventory differs")
    cursor = 0
    peers = set()
    for row, clip in zip(rows, film.clips, strict=True):
        start, end = row["beat_start"], row["beat_end"]
        require(start == cursor and tick(start) < tick(end), "ledger clip gap or overlap")
        target = row["child"] + ".nwgraph"
        require((clip.node, clip.target, clip.label) == (row.get("node", row["child"]), target, row["label"]),
                f"clip identity or order differs: {row['child']}")
        require((clip.start, clip.end, clip.local_start) == (tick(start), tick(end), row.get("local_start", 0)),
                f"clip clock differs: {row['child']}")
        peers.add(target)
        cursor = end
    require(film.score_end == film.end == ledger["duration_ticks"] == tick(cursor),
            "picture and score endpoint differ")
    require(sha256(film.score).hexdigest() == ledger["score_sha256"],
            "compiled score identity differs")
    score_nodes = [n for n in document.nodes.values() if n.operator_id == "nw.film.score"]
    require(len(score_nodes) == 1 and score_nodes[0].params.get("source") == [ledger["score_source"]],
            "score source role differs")
    peers.add(ledger["score_source"])
    peers.update(ledger.get("score_controls", []))

    require(len(film.titles) == len(ledger["titles"]), "title inventory differs")
    for title, row in zip(film.titles, ledger["titles"], strict=True):
        require((title.node, title.start, title.end, title.fade_in, title.fade_out, title.asset["id"]) ==
                (row["name"], row["start"], row["end"], row["fi"], row["fo"], row["layer"]),
                f"title order, interval or layer differs: {row['name']}")
        require(document.nodes[title.node].params.get("source") == [row["asset"]],
                f"title source role differs: {row['name']}")
        peers.add(row["asset"])
    require({item.name for item in reads} == peers, "ordinary composition peer inventory differs")

    previous = 0
    boundaries = {0}
    for row in ledger["coverage"]:
        start, end = row["start"], row["end"]
        require(start == previous and tick(start) < tick(end), "reference coverage gap or overlap")
        previous = end
        boundaries.add(end)
    require(previous == ledger["reference_end_beat"] and cursor in boundaries,
            "authored prefix is inconsistent with reference coverage")
    return {"authored_end_beat": cursor, "reference_end_beat": previous,
            "duration_ticks": film.end, "clips": len(film.clips), "titles": len(film.titles),
            "peers": sorted(peers), "score_sha256": ledger["score_sha256"]}


def negative_controls(film, document, ledger, reads):
    """Check the witness itself on altered admitted records, not a compiler test."""
    first = film.clips[0]
    bad_clip = replace(film, clips=(replace(first, end=first.end - 1), *film.clips[1:]))
    stale_score = dict(ledger, score_sha256="0" * 64)
    cases = [(bad_clip, ledger, reads, "clip clock differs"),
             (film, stale_score, reads, "compiled score identity differs"),
             (film, ledger, [r for r in reads if r.name != first.target],
              "ordinary composition peer inventory differs")]
    if film.titles:
        first_title = film.titles[0]
        bad_title = replace(film, titles=(replace(first_title, start=first_title.start + 1),
                                          *film.titles[1:]))
        cases.append((bad_title, ledger, reads, "title order, interval or layer differs"))
    if len(film.clips) > 1:
        reversed_clips = replace(film, clips=(film.clips[1], first, *film.clips[2:]))
        cases.append((reversed_clips, ledger, reads, "clip identity or order differs"))
    # The former valid-looking schedule preserved duration and ordering but lost
    # the last six beats of original event 39. Test it separately from a wrong
    # local clock at the correct, visually opaque return.
    opening, wormhole, returned, *later = film.clips
    old_cut = tick(40)
    cases += [
        (replace(film, clips=(opening, replace(wormhole, end=old_cut),
                              replace(returned, start=old_cut, local_start=old_cut), *later)),
         ledger, reads, "clip clock differs"),
        (replace(film, clips=(opening, wormhole, replace(returned, local_start=0), *later)),
         ledger, reads, "clip clock differs"),
    ]
    for candidate, expected, peer_reads, reason in cases:
        try:
            check_source(candidate, document, expected, peer_reads)
        except ValueError as exc:
            require(str(exc).startswith(reason), f"negative control rejected for wrong reason: {exc}")
        else:
            raise ValueError(f"negative control unexpectedly passed: {reason}")
    return len(cases)


def main():
    sample = Path(__file__).resolve().parent
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--nodewerk-root", type=Path, default=sample.parents[1])
    parser.add_argument("--negative-controls", action="store_true")
    args = parser.parse_args()
    tools = args.nodewerk_root.resolve() / "tools"
    require((tools / "nodewerkc.py").is_file(), "Nodewerk checkout with tools is required")
    sys.path.insert(0, str(tools))
    import nw03_compiler
    import nw20_composition

    ledger = json.loads((sample / "timeline.json").read_text(encoding="utf-8"))
    document = nw03_compiler.load_graph(sample / "theta.nwgraph")
    reads = []
    film = nw20_composition.read(document, observe_source=reads.append)
    report = check_source(film, document, ledger, reads)
    if args.negative_controls:
        report["negative_controls"] = negative_controls(film, document, ledger, reads)
    report["scope"] = "source-clock and peer identity only; not native, CI or fidelity qualification"
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
