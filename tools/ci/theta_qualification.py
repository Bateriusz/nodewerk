"""Nonpublishing, single-target Production rehearsal on an authenticated PR merge."""
from pathlib import Path
import os
import sys
import zipfile
import production_distribution as distribution

ROOT = Path("build/theta-offline")
BASELINE = {
    "nodewerk-player.exe": "e7415d6a04031a707d442806dcc3037eb9cef4ac38984e7ee30317c85c5d4460",
    "film.nwp": "45131daede29263dc10f267d1a582a9c1451fda2eae41ec342e09b465317a1ea",
}


def unpack(archive, dest, digest):
    distribution.need(distribution.members.sha(archive) == digest, "changed original archive")
    dest.mkdir(parents=True, exist_ok=False)
    with zipfile.ZipFile(archive) as packet:
        entries = packet.infolist()
        distribution.need(0 < len(entries) <= 256 and sum(x.file_size for x in entries) <= 512 << 20,
                          "oversize candidate")
        seen = set()
        for item in entries:
            name = distribution.members.relative_name(item.filename)
            distribution.need(name.casefold() not in seen and item.orig_filename == name
                              and (item.external_attr >> 16) & 0o170000 in (0, 0o100000),
                              "foreign archive member")
            seen.add(name.casefold())
            distribution.write_new(dest.resolve(), name, packet.read(item))


def main():
    plan = distribution.qualification_plan(distribution.ROOT)
    if os.name == "nt" and len(sys.argv) == 2:
        distribution.build(plan, "sample.theta", ROOT, sys.argv[1], owned=True)
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
            print("receipt=" + distribution.members.sha(ROOT / distribution.RECEIPT), file=out)
        return
    distribution.need(sys.platform == "linux" and len(sys.argv) == 1,
                      "Windows build or independent Linux verification required")
    unpack(Path("theta-original.zip"), ROOT, os.environ["PRODUCTION_INPUT_ARCHIVE_SHA256"])
    distribution.need(distribution.members.sha(ROOT / distribution.RECEIPT) == os.environ["EXPECTED_RECEIPT"],
                      "wrong candidate receipt before replay")
    result = distribution.verify(plan, "sample.theta", ROOT, parallel=True)
    distribution.need(result["receipt_sha256"] == os.environ["EXPECTED_RECEIPT"],
                      "verified inventory differs from Windows receipt")
    actual = {name:distribution.members.sha(ROOT / "FHD" / name) for name in BASELINE}
    evidence = dict(plan=plan, archive=distribution.producer_archive(), result=result,
                    fhd=actual, identical_to_17392885033=(actual == BASELINE))
    Path("theta-verification.json").write_bytes(distribution.encode(evidence))
    print("Verified FHD/QHD/UHD. FHD comparison with artifact 17392885033:", actual, actual == BASELINE)


if __name__ == "__main__":
    main()
