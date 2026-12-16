# NW-56: what the focused Windows runs establish

**Evidence note, not policy.** [NW-56](https://github.com/Bateriusz/nodewerk/issues/223)
has evidence for isolated CPU tests, real native work and failure containment
on **different attempts**. None of the runs below qualifies the complete
optimized example on [the inspected main](https://github.com/Bateriusz/nodewerk/commit/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3).
The [CI contract](design-contract.md#focused-test-reference-and-qualification-status)
and [preflight](preflight.md#focused-lifecycle-gate) govern that decision.
This note covers the [R0 scope](https://github.com/Bateriusz/nodewerk/issues/223#issuecomment-7753333907)
only. It changes no checks or permissions.

## Observed: separate questions, separate receipts

Each row identifies a Windows PR Focused Tests **attempt 1**. The first
number is the workflow run number, not a PR. Times are seconds from run
creation to update (including queue), job start to completion, and pytest's
own summary, respectively. The artifact IDs identify the original uploads,
not a promise of availability after retention.

| Question | PR; run ID / job ID | Run / job / pytest (s) | Results; artifact ID |
| --- | --- | ---: | --- |
| #67: audited CPU isolation | #225; [49116127777 / 151086692172](https://github.com/Bateriusz/nodewerk/actions/runs/49116127777/job/151086692172) | 33 / 30 / 1.49 | 2 passed, 1 warning; 16676164804 |
| #18: first fault and cleanup | #225; [49101810141 / 151041422021](https://github.com/Bateriusz/nodewerk/actions/runs/49101810141/job/151041422021) | 76 / 73 / 0.81 | 2 passed; 16671251667 |
| #66: configured film link budget | #225; [49116116761 / 151086657688](https://github.com/Bateriusz/nodewerk/actions/runs/49116116761/job/151086657688) | 278 / 275 / 201.79 | 1 passed; 16676829462 |
| #157: RPT7 native overlap and reload | #288; [49565430712 / 152616217871](https://github.com/Bateriusz/nodewerk/actions/runs/49565430712/job/152616217871) | 161 / 155 / 65.93 | 1 passed; 16893575085 |

All three #225 dispatches used base `ee7811f702be5d16183093ddc3629a974b053d2f`.
#67 and #66 used head `e38039277c550e9d404814cf3efa4555d6c8491a`;
#18 used `c5fb7294430c0940988fd42171a5a5941b1fc63b`.
#66 and #67 even share an artifact **name**: distinguish their run and ID.
The runners reported four allocatable CPUs, not four continuously busy cores.
Setup, runner models, cache state, collector overhead, queue and workloads
are not controlled across rows. The differences are not measured speedups.

### CPU profile: job isolation is not the first-fault trace

The [smoke file](../../tests/focused_windows_bounded_build_smoke.py) contributes
exactly these two nodes to the [CPU declaration](../../ci/focused-workloads.v1.json):

- `tests/focused_windows_bounded_build_smoke.py::test_explicit_nw56_windows_process_control`
- `tests/focused_windows_bounded_build_smoke.py::test_private_focused_worker_scratch`

**#67** used `isolated-cpu`, skipped native provisioning and collected both
nodes under the [audited workers](../../tools/ci/portable_xdist.py). Its
warning concerned assertion rewriting of an already imported plugin.
The [dispatcher](../../.github/workflows/pr-focused-tests.yml) and
[selection logic](../../tools/ci/development.py) distinguish the exact
class from a mixed selection. The whole file includes other controls;
adding them or the native singleton would not reproduce this admission.
The worker audit, JUnit and `focused-receipt.json` concern selected outcomes,
not native compilation or immutable package handoff.

**#18** used the historical `native-serial` outer route, not worker isolation.
Inside [the control](https://github.com/Bateriusz/nodewerk/blob/c5fb7294430c0940988fd42171a5a5941b1fc63b/tools/ci/bounded_build_smoke.py)
the log's `NW56_SMOKE` records exit 7 as the first fault. The queued sibling
never launched, the active stalled tree reached zero, closed and returned
in a reported 0.047 s after the fault (10 s reserve), and the independent peer
succeeded. This is a bounded process failure, not a failing compiler or a
timing sample from #67. The shared [owner](../../tools/ci/runner_budget.py),
[command](../../tools/ci/bounded_build.py) and
[arm](../../tools/ci/independent_builds.py) primitives are not separate proofs.

### Native profile: distinguish link configuration from overlap

**#66** selected
[`tests/test_ci_production_distribution.py::test_real_windows_bunt_three_profile_export_and_native_reader`](https://github.com/Bateriusz/nodewerk/blob/e38039277c550e9d404814cf3efa4555d6c8491a/tests/test_ci_production_distribution.py#L519).
It built the capability checker and linked three Bunt players. The three
`Ninja=4 link-budget=4` lines describe the **film builds**, not the checker
or measured linker utilization. The [historical call without an owner](https://github.com/Bateriusz/nodewerk/blob/e38039277c550e9d404814cf3efa4555d6c8491a/tools/ci/production_distribution.py#L611)
iterated FHD, QHD and UHD serially in one mutable film tree. This is not
RPT7, concurrent profile preparation or evidence of scaling.

**#288 / run #157** selected only
[`tests/focused_windows_rpt7_hierarchy.py::test_rpt7_hierarchy_post_reload_native`](../../tests/focused_windows_rpt7_hierarchy.py)
on `7e3eca396a69d49c7cc406b34ab650ec5db4ea2c`, base
`af2e180cbdb9c71997dd54e19a8f1911b75c248b`. The outer route was
`native-serial` for exclusive native work. Inside the
[proof](../../tools/ci/rpt7_hierarchy_native.py):

1. One runtime/header and NW-02 helper build retired after 18.391 s.
   The [shared setup](../../tools/ci/focused_native_setup.py) binds tool,
   helper and generated-header identities within that attempt.
2. Reader, Graphics Tools, Off and A started together in private roots,
   each with one slot. Off retired after 8.672 s and B started **before A
   finished**. B needed capacity, not A's export. The reader took 38.063 s.
3. Only after preparation and package checks did the capture owner run
   (8.344 s). WARP stayed serial: Off cold, A cold to B hot, then B cold.
   The reload needs A's state; the cold comparison needs an independent
   session. B hot and cold matched byte for byte and differed from A.

The [original receipt](rpt7-hierarchy-proof.md#received-observation-on-2026-12-15)
binds the tree, archive digest and payload index. The [independent Linux
reception](https://github.com/Bateriusz/nodewerk/pull/288#issuecomment-7739229662)
checked the original three 63-role packages, four frames, reuse and negative
controls without running DXC, the Windows helper or a graphics device.
It did not qualify physical RTX, display, performance or a later build.

## Source inspection: why the RPT7 evidence stays historical

Between the #288 observation and the inspected main, the selector, neutral
fixture, proof, reference, setup and shared runner stayed unchanged. The
96×64 Off/A/B [fixture](../../tools/ci/rpt7_hierarchy_reference.py) uses
`hierarchy_document()` with the v11 raster render operator. Its ordinary O2
`compile-package` call takes the [typed-raster return](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/tools/nw03_compiler.py#L4429-L4459).
It reaches neither changed radial `common_keys` query: the one in
[`_lower_film_shader`](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/tools/nw03_compiler.py#L3140)
nor the later [film branch](https://github.com/Bateriusz/nodewerk/blob/22e1e687e3e4def3ddb2cd44a6a90b4dce5eafc3/tools/nw03_compiler.py#L4476)
of `_compile_package_work`.

That narrow control-flow result does **not** make the Windows inputs identical:

- [Root CMake](../../CMakeLists.txt) split out the named bootstrap shader
  dependency. Minimal focused setup still explicitly requests
  `nw_offline_shaders`, `nw_offline_display_shader` and `nw_graph_cli`.
  No target-pruning benefit is inferred.
- [Studio](../../src/studio/CMakeLists.txt) compiles
  [`nwp_format.cpp`](../../src/package/nwp_format.cpp) directly. It gained a
  direct `film_transform_wire.h` include. Retained v12 norm and bit-width
  checks changed, as did transitive fracture and radial wire headers.
  Even without edits to the RPT7 table handler, the reader must not be
  treated as the old binary.
- The setup hashes tracked source inputs. The proof explicitly adds
  `.gitattributes` and `ci/required-portable-nodes.txt`; both changed, as did
  `tools/nw11_build_bundle.py`. A changed inventory matters to custody even
  where no new runtime branch executes.

## Separate evidence: disposable validation in ordinary PRs

These [lifecycle examples](https://github.com/Bateriusz/nodewerk/issues/223#issuecomment-7753195589)
show cleanup and fresh integration, not the canonical example. Both Windows
focused runs and both Ready verdicts below were attempt 1.

- **#255 Prefilter.** [49237805787 / 151476808689](https://github.com/Bateriusz/nodewerk/actions/runs/49237805787/job/151476808689),
  head `61f50e14b811461b450e2915700ae81f52468a9c`, artifact 16728645323:
  `tests/pr_focused/prefilter_check.py::test_prefilter_hot_reload_native`
  passed in 56.99 s. Private Off/A/B arms overlapped (2/1/1 slots); WARP
  stayed ordered. [Reception](https://github.com/Bateriusz/nodewerk/pull/255#issuecomment-7691429974)
  preceded [five-file cleanup review](https://github.com/Bateriusz/nodewerk/pull/255#pullrequestreview-6326503085).
  Final head `2b6b370805f24b80d69aca787489fdfbaa7cd346` qualified on
  synthetic `29a013824ebbc4d44856de533770f3e9eed7417c` via
  [Ready 49241676122 / 151495792496](https://github.com/Bateriusz/nodewerk/actions/runs/49241676122/job/151495792496).
- **#280 Theta Grid.** [49466622140 / 152276534637](https://github.com/Bateriusz/nodewerk/actions/runs/49466622140/job/152276534637),
  head `ba785e2194bc6775d867c6927eb16ef9398155da`, artifact 16844704499:
  `tests/pr_focused/focused_theta_stagec_native.py::test_theta_stagec_ordinary_grid`
  passed in 44.68 s with two serialized WARP children.
  [Reception](https://github.com/Bateriusz/nodewerk/pull/280#issuecomment-7724059682)
  preceded [ten-file cleanup](https://github.com/Bateriusz/nodewerk/pull/280#issuecomment-7724287744).
  Final head `67e1f7687f36dc3b25fa421f8fe543ebe52eb9af` qualified on
  synthetic `b1d6a985dbcac165658e552b7d7209aa15cfab1f` via
  [Ready 49472306974 / 152301628098](https://github.com/Bateriusz/nodewerk/actions/runs/49472306974/job/152301628098).

The [initial #280 commit](https://github.com/Bateriusz/nodewerk/commit/b0c5358959ee17220608b466e54b86e0ada4374e)
was one commit from `5d3d83a5`, a descendant of the #255 merge. Its 37-path
delta inherited none of the disposable files. Dispatcher and registry blobs
(`76eef151` and `d2e498d4`) match across the two focused bases, proof and
final heads, that initial commit and the inspected main.

## Not established: current qualification and adoption

If current reader behavior needs a new Windows observation, the candidate
is **only the existing RPT7 singleton**, unchanged, after a separate scoped
review and release of an eligible same-repository PR's exact source and
lane. No run is requested here. Draft status does not allocate a lane;
the #283 hold stays in place. The existing [bounds](rpt7-hierarchy-proof.md#ownership-and-fixed-envelopes)
and [independent reception](rpt7-hierarchy-proof.md#separate-linux-reception)
would still apply:

- Work is `min(480, 980 - E)` seconds for elapsed job time E; refuse entry
  below 300 s. Runtime 90, preparation 240 leaving 150, capture 120
  (30/60/30), seal 30; no clock reset. Retirement has 20 s, by job
  second 1000. The allocator reserves 2 GiB per slot plus 2 GiB headroom,
  not an RSS guarantee. Keep the 16 MiB runtime check and 256-descriptor cap.
- Check overlap of at least two active operations, child and link allocations,
  exact selected results,
  Windows/tool identities and same-attempt helper, reader and header hashes.
  Confirm process-tree and output retirement before accepting a complete
  seal. Independently receive the original archive against its own source,
  base, ref, PR, run and attempt, not a reconstructed or later payload.

Even that observation would not supply missing failure cases or establish
an adopted example by itself. Outstanding NW-56 evidence includes applicable
negative controls (selection, capacity, failed or stalled children, stale
identity and incomplete transfer), comparable measurements and an independently
reviewed account of the full optimized route. Final qualification, governance
adoption and issue disposition remain separate from this crosswalk.
