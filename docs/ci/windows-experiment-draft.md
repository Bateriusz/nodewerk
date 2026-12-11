# NW-54 Windows experiment draft protocol

This is development documentation, not adopted CI policy. The current
workflows do not call this module. It refuses to run in GitHub Actions,
does not query GitHub, and cannot emit a qualification receipt. Ordinary
stock integration, Windows serial pytest, shipping and physical gates are
unchanged. See [approved BUILD scope](https://github.com/Bateriusz/nodewerk/issues/216#issuecomment-7635222531).

On a **clean local** synthetic merge with the correct first-parent target
history and with the same planner environment as `tools/ci/product_plan.py`,
set `PLAN` to that planner's exact output, then run:

```sh
python -m tools.ci.windows_experiment describe --variants variants.json
```

A local `variants.json` is a JSON array of closed objects, for example:

```json
[
  {"id":"p2-1x2","kind":"production-target","shards":2,"outer":1,"ninja":2},
  {"id":"p3-2x2","kind":"production-target","shards":3,"outer":2,"ninja":2}
]
```

This describes a stock control and candidate partitions. It is not runner
admission, and equal-sized partitioning is not a runtime forecast. A requested
worker-factor treatment with too few independent units in any shard is
rejected, not silently downsized. The stock job remainder remains indivisible;
release-template and 1440p readback are described, not yet separated.
Bunt, Theta and the joint-material sample keep their original job in this
increment. No repeated work is inserted merely to fill a worker slot.

`verify-fixtures` accepts the same `--variants` plus separate `--attempt`,
`--receipts` and `--observations` JSON fixture files. It reconstructs the
expected checkout, product plan and exact per-variant lane/obligation inventory,
then requires authenticatable scopes, unique job and upload IDs, matching
archive and payload digests and successful outcomes. These are **fixtures**,
not remote observations: there is no API acquisition, download, byte hashing
or eligibility attestation. No fixture result can substitute for any stock
gate, caller verdict, performance result or real GitHub attempt.

Future work: verify the executable stock obligation predicates and exact
producer/consumer transfer, implement actual current-attempt API and byte
verification, and review a closed activation/budget against the rebased
main-targeted PR before any hosted measurement. No profile or topology has
been adopted.

## Local release-template/readback seam

The dormant release-template adapter derives the expected variant/run/attempt
scope, matches the **exact** producer name, successful upload and subsequent
attestation against supplied Actions REST-shaped fixtures, checks immutable
artifact identity and bytes, and opens only the four stock release payload
files plus its strict scope manifest. A separate consumer configures its own
release tree; the existing release helper checks effective configuration and
tool binaries against the staged signature, then imports the player and two
generated headers, never producer-local CMake state. The adapter requires the
consumer's configured DXC binary and prepares the original profiled readback
command with a new scratch root outside the checkout. The checked command
binds the actual clean Git top-level, revision, tree and child scripts as its
working directory. ZIP hashing and extraction use the same bounded private
snapshot and reject input-path replacement before import. The adapter does
not execute the prepared command.

The fixture exercises the real stock release stage/install code, not PE
execution, MSVC/DXC, or a real 1440p WARP witness. The namespaced REST fields are
an input compatibility test, not a trusted API client. Composite residual
stock obligations are not yet proof of per-command coverage and no new
producer/consumer is registered. Native target shipping, the original
readback check, and the full stock verdict have not been moved.

## Pinned production-route review fixture

`windows_production_review.py` is a local **non-authority** checker for the
stock Windows production slice. It compares the actual entire stock workflow
and Windows build action to reviewed independent #214 byte fingerprints
(normalizing CRLF/LF only), then indexes commands and their conditions in that
known YAML shape. It does not guess equivalence across unknown YAML or ignore
new predicates/dependencies. A future guarded workflow insertion fails closed
until reviewed normalization and dependency projection exist.

In an eligible ordinary production/readback plan it records the original setup,
pinned release and DXC path, separate 1440p command and upload, remaining
canonical/Cube/inspection/optional diagnostic work, and independent native
payload verification. The original single native dispatcher is recorded as
replaced, not counted as another execution alongside target units and their
aggregate. Each selected leaf has one fixture owner and exact command/target
hash; a broad succeeded job cannot substitute for a missing selected command.
Historical PR-specific, manual delivery, and NW-23 comparison modes are not
admitted by this checker and their original routes are unchanged.

Local tests feed real planner output and actual pinned workflow bytes into
the checker. The target artifact fixture runs the **stock** index assembler
and aggregate verifier with synthetic player files; only its per-target PE
verification is mocked. No compiler, DXC, hardware readback or hosted job was
run. YAML ordinals identify pinned source steps, not GitHub runtime producer
IDs or immutable uploads. Release-sample scheduling and all workflow triggers
and gates remain untouched.
