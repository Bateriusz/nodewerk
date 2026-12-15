# Finite material and owner shadow witness

The explicit Windows selector is
`tests/focused_windows_finite_material.py::test_finite_material_shadow_native`.
It exercises ordinary Common on the queried WARP adapter. It requires the
reviewed Studio memory-budget option and the authenticated focused workflow.
Use only that selector, on the released head, after independent implementation
review and execution readiness. The producer stops before private setup when
the adapter cannot forward the 16 MiB limit. There is no physical mode.

Arm A uses [the editable neutral graph](../../tests/finite_material.nwgraph).
B excludes the entire foreign object from point shadows and changes nothing
else. Each cold session produces one 64×48 RGBA32F frame at tick 0. Receiver
illumination must change while the foreground remains visible. The same-owner
shelf must be ignored, the ordinary peer must still cast a shadow, and its
postlight must affect neighboring receiver pixels through bloom.

[The scalar reference](../../tools/ci/finite_material_pixels.py) intersects
oriented quads and a box analytically. It checks the complete nine-tap
neighborhood at seven positions under nine projection and depth combinations.
The nearest designated wrong response differs by 0.06576257, so 1/128 is the
largest binary power smaller than one eighth of that gap. This radius is a
precommitted WARP decision threshold. A larger discrepancy fails the proof.
It does not estimate a universal shader approximation error. A passing result
has no implication for physical rendering, speed or gallery appearance.

## Independent reception

Preserve the complete original artifact, failed attempts included. Before
dispatch, receive the official offline Linux archive pinned by
`solid_surface_shader_verify.py`, an independent current NW02 build with its
receipt SHA-256, and the original workflow identity. On the exact clean Linux
checkout invoke the following with absolute paths and an externally verified
receipt hash. The identity argument is JSON containing repository, source_ref,
source_sha, head_sha, base_sha, pr_number, run_id and run_attempt. Use the full
refs/heads branch name, numeric PR number and string run ID and attempt.

```sh
python tools/ci/finite_material_native.py verify \
  "$EVIDENCE/finite-material" "$FOCUSED_RECEIPT" "$LINUX_DXC_ARCHIVE" \
  "$NW02" "$NW02_BUILD_RECEIPT" "$NW02_RECEIPT_SHA256" "$IDENTITY"
```

The Linux owner has 180 seconds for work and 20 for retirement. It checks the
original timestamps, source closure, tools, four-resource schedule, captured
commands and fence retirement, then rebinds both ordinary packages. The two
helpers share translation text but have distinct entries. Four distinct IR
comparisons cover six sealed slots using stable replay ordinals and the actual
entry, target, flags and toolchain identities. No producer program is executed
on Linux. Keep the receiver JSON alongside the original artifact.

The Windows private allowance is at most 480 seconds of work plus 20 seconds
for retirement, bounded by focused-job seconds 980 and 1000. The runtime
prerequisite gets at most 90 seconds. Reader, graphics setup and the two
exports share 260 seconds with at most 180 for either export. The serial WARP
window gets 100 seconds total and at most 50 per session. The last 30 seconds
are reserved for evidence. First failure stops siblings. Unconfirmed trees
remain quarantined. No automatic retry is authorized.
