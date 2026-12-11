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
