# Candytron start004 projection — nonrelease source fixture

This editable fixture exercises the optional v2 X translation track on the
second raster pass only. It reuses the attributed Bunt procedural room mesh
and two texture recipes, source-selected start004 room transforms, and the
unchanged start004 Spline 11 layer. The camera and point-only lighting are a
room witness, not restoration of the actor, original lighting, font, effects,
soundtrack or shot. The reference is Farbrausch fr_public commit
8c8f82c2ae01133370e649bbc05916e7aceecadd, `genthree/data/candytron_final_064.csl`;
see `samples/candytron/SOURCE-MAP.md` for attribution and source boundaries.

The track now authors its reduced rational source clock, signed Q16 start
and end values, and half-open source/local windows. These values belong to
the graph rather than the compiler. Outside the windows, the ordinary
`uv_translation.x` applies; it may differ from the track's first value.
Interpolation rounds the complete signed affine value to nearest-even Q16.
Version 1 was an unshipped source fixture and is no longer admitted. The
player clock, package ABI, other material channels and original late RGB
layer are unchanged. Reusable arithmetic controls are in
`tests/test_nw06_projection_track.py`. Native results retain their exact
recorded source and claim scope.

The test stages a disposable same-directory companion film from the exact
authority manifest and replaces only clip_02, clip_08 and clip_11 production
references. It never modifies or enrolls a production sample. The separate
[issue #184 promotion](https://github.com/Bateriusz/nodewerk/issues/184) originally
placed these exact actual-color bytes at `samples/candytron/start004.nwgraph`.
The later [issue #194 lighting promotion](https://github.com/Bateriusz/nodewerk/issues/194)
uses a separate admitted mixed-light reference at
`fixtures/nw06/raster-lighting/source-room-linked.nwgraph`. This old point-only
fixture remains byte-identical and supplies historical projection and legacy
shader/digest controls. The original manifest and SDF Spline 11 oracle also
remain unchanged. Historical and mixed-light companions each compare with
their matching real-name source; the current live source has its own literal
pin and reference equality. A separate neutral gap control leaves the middle
track window unassigned.

Run `python -m pytest -q tests/test_nw06_start004_projection.py`. The checks
cover editable admission and round-trip, generated shader roles and clock
wiring, arithmetic and independent reference controls. They do not produce
DXIL or observe rendered, pre-wrap UV, Windows, GPU, or physical results.

For the actual-color raster output, the authored 4,073-key step track is
lowered to bounded indexed tick and packed RGB constant tables. This is a
raster-only code-generation choice for 2,049–4,096 step keys; it preserves
the exact lookup, output binding, graph bytes and short/other renderer paths.
The existing Windows owner checks the real direct and linked output role
bytes against fresh pinned source replay and records their compact and legacy
tree DXIL shapes. The 23-frame sequence, including both late actual-color
frames, its work deadline, and the stock frame fence are unchanged. Static
DXIL shape or local compilation is not evidence that the earlier Windows
fence timeout is resolved.

For the pinned-package regression comparison, use the retained pre-change
[qualification attempt 48704070999/1](https://github.com/Bateriusz/nodewerk/actions/runs/48704070999)
and the equivalent artifact classes from the next qualified revision. Check
the attempt, revision, tree, toolchain and hashes before comparing contents:

- In the start004 native archive (before: artifact 16483711878), decode
  `actual-color.nwp` and `actual-color-linked.nwp`. Compare shader records
  and DXIL bytes by bound shader ID for each package, excluding only the
  designated output role (28 direct, 56 linked). The direct package has
  27 other roles. Compare roots, resources, initialization and frame
  instructions independently; a whole-file hash alone cannot localize the
  deliberate output change.
- In the editable-release-sample archive (before: artifact 16483443812),
  use the existing Bunt mixed witness's two direct embedded packages
  (`direct/a.exe` and `direct/b.exe`) for the same-named fixture children.
  Use the Candytron Opening and full Candytron editable artifacts for
  their respective linked Bunt occurrences. Follow each exact cue-to-role
  binding before comparing shader bytes, rather than assuming linked IDs
  agree. Independently check the two production child source paths and
  hashes even when they share identical tracked bytes. If an artifact
  omits a needed package or role, keep that comparison unproven; do not
  add a second Windows run or substitute unpinned Linux output.

The output role's per-variant DXC command wall time is reported separately
from the caller's aggregate timer; it is not GPU runtime.
