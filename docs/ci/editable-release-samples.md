# Editable film ZIP delivery

This is a product lane, not the generic CLI qualification, historical native
production pipeline, audio auditions, hardware benchmark or a release tag. The
ordinary change planner, product matrix and CI verdict remain authoritative.

| Phase | Responsible process | Failure means |
|---|---|---|
| Route | Product planner at the tested commit checks each registered path, role and blob in its Git tree. | Unknown/partial sample, missing role or untrusted source: no sample archive. |
| Preflight | Windows independently validates event/base, merge parents, PR head, score/hash/frame endpoint and the parent’s declared typed peer roles before toolchain acquisition, without a native compiler. After setup the full composer checks the exact peers it actually read before exporting. | No builds or uploads from an ambiguous tree. |
| Build | One pinned Windows toolchain setup. One ordinary CLI FHD EXE export per *selected film*, never a separate executable per cue or role. Its returned NWP must match the unique PE resource. | A failed selected build, asset/transport check or package cannot produce a qualified set. |
| Delivery | The Windows producer makes a named `<sample>-fhd.zip` per selected sample, then binds the set to the plan, run and attempt. One Actions artifact (separate named ZIPs inside) and its immutable ID serve the selection, not unrelated samples. | Missing ID/digest, skipped/cancelled producer or wrong inventory fails verdict. |
| Verify | The required existing Linux verdict first checks actual job conclusions, downloads by **artifact ID**, checks the run/attempt manifest and independently reopens every ZIP, verifies each declared source blob, decodes every EXE and recalculates its expected score, drawing dimensions, title atlas and cue order. | Invalid archive, source, uploaded marker, report or substituted executable fails. No untrusted EXE is executed on the consumer. |

## Opt in with an actual editable project

Three existing v1 sample identities may enroll: `samples/galloping-horse/`,
`samples/black-hole-gargantua/`, `samples/in-walks-barbarella/`. An absent
directory is not enrolled and never creates a selected role. A partial,
unknown, unregistered or wholly removed runnable fails closed. Removing a previously declared local peer is allowed only if its authenticated base Git tree proves the same still-enrolled owner; the changed sample must still build. Commit the actual files
and `delivery.json` in the same sample PR. Example:

```json
{"version":1,"children":["visual.nwgraph"],"titles":[],"docs":["README.md","PROMPT.md"],
 "tools":["build.ps1","project.py"],"evidence":["evidence/motion.gif","evidence/capture.json"]}
```

Four additional explicitly authorized roots may opt into version 2:
`samples/theta/`, `samples/nw45-stairwell/`,
`samples/debris-village-study/`, and `samples/candytron/`.
Use the same role fields but set `"version":2` and add
`"score":{"source":"local.song.json","sha256":"<lowercase NWAS SHA-256>"}`.
The score is an ordinary editable `nw13.instrument-sequence` version 2
with explicit integer 48000 Hz clock and duration; no external control
peers or legacy trajectory format on this route. Compile its exact source
with the ordinary compiler, put the actual compiled NWAS digest in both
the parent score node and enrollment, and keep score and connected visual
end identical (no silent coda). The digest may change with authored content;
this qualifies technical identity, not final music, release or art approval.
V1 and v2 authority are disjoint, and the original three approved score
identities and all fixtures retain their v1 contracts. Unknown/partial roots
still fail closed. For ordinary PRs the authenticated actual base catalog
must retain every previously enrolled v2 root in the tested merge, even if
the changed-path diff is unavailable. An ancestry or base-catalog failure
fails planning, not comprehensive fallback. A main snapshot is not proof
of historic continuity; retirement is a separate authorized operation.
The existing NWP audio section limit is checked before materializing
unrepresentable repeated notes and before encoding, in preflight, ordinary
export and independent readback. The counted repeat plan and normalized
instrument, bus and automation metadata select the same exact header, row
and curve sizes as the encoder; the encoder still independently checks
the normalized sequence and resulting byte length. This is a package wire
bound, not an artistic duration/event cap; standalone audio defaults remain
unchanged.

The parent is always `<slug>.nwgraph`. List every other sample-owned file in
its appropriate role. Only the two exact repository metadata files
`.gitattributes` and `.gitignore` have implicit metadata roles. Use simple
portable names, no traversal, case collisions, wildcards, links or
executables. A role is not a license to include recordings or external art:
evidence may contain only original, authorized project captures/receipts.
Do not place audio source media in the project or evidence. For v1 production samples the score is
compiled strictly from its existing NW-24, NW-25 or NW-26 approved authoring
manifest and exact numbered control peers. For v2 it is compiled from the
declared local score sibling; never add a duplicate recording or committed
build product. Contributors align the manifest with the edited
graph. An unused/fabricated dependency as well as a missing peer fails the
standard composer read-set comparison. The shipping job **never calls sample
Python/PowerShell helpers**; they are editable documentation/source only.

### Sample-owned portable tests

Keep the sample's actual portable source tests beside its graph and list the
test module in `delivery.json` under `tools`. Register the **exact** module
path in the `release-samples` family of `ci/test-ownership.v1.json`. The current
modules are Galloping Horse's `proofs_test.py`,
Gargantua's `test_gargantua_project.py`, and Barbarella's
`test_barbarella_project.py`. Give each suite a distinct module basename
even when the directories differ: under ordinary pytest collection,
two unrelated `test_project.py` files can conflict before any test runs.
When testing a generic sibling such as `project.py`, load that exact file
with an explicit sample-specific module name (for example via
`importlib.util.spec_from_file_location`); do not rely on an unrelated
suite's cached import.

Run `python tools/ci/portable_tests.py` from the repository root with the
portable job's native prerequisites. This collects and runs the tests with
the rest of the portable suite and audits every node's unique owner and
execution, not just selected test files. The permanent ownership regression
still runs on main with no enrolled film samples. An unknown suite is an
error, not a reason to ignore its directory. The Windows builder/verifier
does not run sample test or helper sources, and its artifact gates are
unchanged.

Isolated sample or approved score edits select the corresponding enrolled
film. Mixed changes take the union with independent ordinary products and
audio auditions. Shared engine/toolchain/build changes, an unknown diff or
a full ordinary regression conservatively select the enrolled films and the
small original `chromatic-transit` fixture under `fixtures/release-samples/`.
Its two isolated zero-roll ellipsoids exercise the portable cached TRS
transforms. Its animated sphere, motion anchor and attached bead exercise
the retained historical animated path through both Windows build and
independent Linux scene re-lowering. The shared regression also selects the
original `solid-surface` fixture (two surface consumers, with same-scene
shader counterparts in one EXE). No scene byte has a tolerance.
Explicit historical delivery profiles do not start film delivery; their
original required gates remain intact. No sample causes CPU frame-generation
or physical GPU probes to run by default.

## What is qualified

A PR plan qualifies the synthetic merge SHA/tree. The film is **compiled from
the independently authenticated second parent** (the exact PR head/tree) in
a separate clean checkout. The actual first parent supplies the diff and
source-ownership baseline. An older event base is accepted only for a
same-repository PR and only when both bases occur in forward order on
`origin/main`'s first-parent history. The exact ordered second parent still
has to be the event head. Both bases and head/merge identities are recorded
alongside the plan, run and attempt. The sample input blobs and complete
default pinned Windows setup inputs must match between the tested merge and
the shipping checkout. A disagreement requires updating the branch, not
labelling a merge-ref build as a PR-head build. For non-PR ordinary events
the record names the tested source itself.

Extract the Actions artifact and the sample's named ZIP. The top-level EXE is
the standalone Windows player. `editable/` contains the exact parent, linked
scene, score, controls and documented evidence, already arranged so that the
parent can be opened **offline** in a compatible Nodewerk Studio. `OPEN.md`
shows the ordinary SDK editing/build command. Raw source recordings,
toolchains, caches and temporary exports are not shipped. The immutable
`receipt.json` and compiler `composition.json` bind the actual PE package,
render raster, score, timeline, inbox DLL imports and toolchain. The verifier regenerates the visual scene buffers from the actual editable
child graphs as ordinary typed data. For an ordinary unpatterned or
historical delivery it neither recompiles DXIL nor links another EXE.

**Patterned Common exception.** When the authenticated editable child uses
a live `solid_surface` field, the existing independent Linux verifier
checks the actual scheduled primary in the sealed PE. It regenerates the
program from a separate checkout of the exact **shipping** source and the
verified Git peer blobs, checks the complete scene/dispatch/root/resource
contract, and recompiles only the distinct requested primary inputs using
the official digest-pinned Linux DXC archive. No second EXE, Windows
producer, job dependency or Linux DXC work for unpatterned samples.
Windows/Linux share compiler commit `416fab6b5` but do not produce
identical signed bytes. Both original containers must validate without a
change, match the exact expected structural envelope, and agree on every
program semantic and binding. Only the recomputed HASH display and the
isolated allowlisted compiler identity leaf may be normalized. Unexpected
differences fail; producer-reported source/shader hashes cannot qualify an
embedded program. The fixture checks actual Windows color, bump, stale
and wrong-entry shader alternatives at unchanged scene and dispatch.
The receipt records exact original shader digests and replay work;
shader verification does not observe GPU rendering. A GitHub artifact ID is assigned
*after* upload and therefore belongs to the CI producer output/download
receipt, not inside the already sealed ZIP.

Native positive asset and transport checks on hosted Windows PowerShell 5.1
use the offline score cursor and native asset decoder. They do **not** prove
physical display presentation, complete live playback, listening quality,
WASAPI stability, visual fidelity or FPS on any RTX card. Those belong to
separate labelled evidence. Sizes are informational; there is no aesthetic
or byte-size threshold. The job timeout is a CI liveness bound, not a target
for any film's complexity.
