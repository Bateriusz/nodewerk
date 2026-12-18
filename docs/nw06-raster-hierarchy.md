# Ordered source hierarchy raster consumer

Implementation of the approved reusable Render11 / RPT7 revision-2 contract is
in progress. The authorities are [High R2](https://github.com/Bateriusz/nodewerk/issues/113#issuecomment-7722525406),
its required [R2.1 aspect correction](https://github.com/Bateriusz/nodewerk/issues/113#issuecomment-7722674809),
the independent [Astra](https://github.com/Bateriusz/nodewerk/issues/113#issuecomment-7722758980)
and [Sol](https://github.com/Bateriusz/nodewerk/issues/113#issuecomment-7722731086)
DESIGN approvals, and [coordinator readiness](https://github.com/Bateriusz/nodewerk/issues/113#issuecomment-7722776628).

The first increment implements Cage recipe 3 in the ordinary deterministic
baker. It requires the recipe-2 source half-edge order and a three-component
signed Q16 post-position scale, with nonzero components bounded by 64. The
scale multiplies the already emitted binary32 position words exactly and
rounds once to binary32, ties to even. Normals, UV words and triangle order are
preserved, including under a negative determinant. The final position domain
remains +/-64, and the radius is recomputed outward from final stored words.
Recipe 1 and 2 behavior is unchanged.

The second increment adds the closed signed-Q16 TCB reader, exact rational to
binary32 coefficient conversion, reflected endpoint tangents, explicit knot
values and six separately rounded Horner operations. The zero-T/C case keeps
the existing coefficient builder and shader bytes. A finite integer phase
ratio routine fixes the binary32 boundary without approximate shader division.
Absolute-noise recipe 4 applies absolute value to each octave before weighted
accumulation, then the signed source Fade64 transfer with gamma fixed to one.
The earlier cubic and sine specializations retain their output source.

RPT7 now has independent Python/native revision-2 directory readers, canonical
aspect words 32/33, zero words 34/35 and the 144-byte header. Both readers derive
the adapted viewport and checked reduced sampling denominator. The ownership
route binds the complete prototype, parent/leaf, group, material, image, light,
draw, initialization and frame relationships. Typed linking relocates only
declared resource/root/shader references. The Player recognizes the v5 surface
and includes RPT7 in its ordinary actual-upload-ring budget predicate.

The producer now reads dense Render11 mesh/material/group/light ports and
typed affine7 parents. It applies the leaf's local stages, its private repeated
bank, then each parent in order. Parent rows cannot own banks. Distinct groups
retain separate immutable bank and mutable argument allocations, even when
authored data is reused. Each placement's one argument initializer is shared
only by that placement's one or two material passes. Image sharing requires
the same explicit layered-texture producer. World D/P lamps retain authored
order and masks; no parent rotation or instance replication is applied to them.

Admission checks raw recipe/cage bytes, prospective geometry, node/stage/path
and placement capacities, complete ownership and per-role/aggregate HLSL
charges before the first cage refinement. Standalone public parsing and the
record-only catalog plan share this parsed prefix. An accepted standalone
scene then refines each prototype once, checks its actual geometry capacity
and performs complete path admission; planning returns without refinement.
Point-distance admission encloses every curved vertex path on 64 subintervals
per smooth knot interval. An interval derivative matrix bounds the remainder
around a line; quantization and binary32 transformation reserves are separate.
The distance to the entire line interval, minus that outward remainder, must
clear the source-unit guard. A failed cover is rejected. This is a conservative
analytic admission check, not a sampled-distance acceptance or a driver result.

The post emitter uses unsigned 32-bit limbs for bounded wide products and
half-up RGB8 stores. Quarter/radial samples store after each source pair.
Presentation-domain Merge and each covered late layer perform their own
logical RGB8 store; output writes the exact binary32 table entry for code/255.
Both output specialization and wire readers derive their viewport and reduced
denominator from the canonical aspect and pool/output extents. The scene
remains 1024 square; no extra presentation plane is allocated.

## Validation and dependency ownership

The neutral cage regressions use the existing portable pytest owner and no
native setup. They check normal/UV/index byte preservation, negative
handedness, exact ties, the post-emission versus Q40 boundary, outward bounds,
closed fields and overflow/subnormal refusal. Each test has private in-memory
inputs and can run independently under the existing bounded worker pool.
Local selection stays one worker; it is a small arithmetic check, not a
production bake or export. No new workflow or scheduler is introduced.

The neutral TCB/noise controls also run independently without native setup.
They cover exact ties and signed rationals, nonuniform endpoint reflection,
exact knots and base addition, the zero-T/C compatibility path, per-octave
absolute transfer and rejected mixed/out-of-domain operands. The implementation
helpers and their direct import closure are included in both existing bundle
helper lists; the current source fingerprint includes the two new modules.
The RPT7 wire controls exercise canonical and overflowing aspect domains,
stale layouts, reserved words, foreign mesh/material bindings, placement order,
aliasing and typed relocation. A complete neutral Render11 package now passes
Python and native C++ roundtrip and resource planning, with 29 resources,
14 draws, seven argument owners, six scene rows, five images and 63 roles.
The same reader control rejects stale revision, noncanonical aspect, reserved
words and foreign placement arguments. Shader blobs in this test are explicitly
structural containers; it does not compile or execute HLSL.

Reusable scene controls cover dense-prefix errors, cycles, wrong curve bases,
light reuse, repeat limits, source/unit normals and parent/repeat order. A
point inside the overall scene bound exercises the curved-path certificate;
a coincident vertex lamp is rejected. The actual emitted scalar wide functions
are executed through the existing C++ host-control pattern with uint32 limbs;
uint64 is used only for transport. Exact Python integers supply an independent
threshold/product oracle, including odd denominators, the largest permitted
smooth numerator and negative floor coordinates. A deliberately truncating
quantizer must disagree. No new workflow or scheduler is introduced.

The linked neutral A/B/A control passes both readers and the actual linker at
FHD, QHD and UHD. It retains two private child banks and reenters A at effective
local tick 9600 with the same absolute source-clock origin. The first attempted
fixture used incompatible clock origins and was correctly refused; that first
result is retained. The corrected authored windows preserve the existing
linker's origin equality guard.

The standalone admission regression invokes the public parser with an
individually legal repeat bank whose aggregate placement or binding count
exceeds the scene cap. A bake sentinel proves that each refusal precedes
refinement. A companion accepts the small neutral scene with one bake per
prototype, rejects a coincident point lamp after full geometry admission and
retains ordinary Render10 parsing. These private CPU-only controls join the
existing portable owner and exact node inventory. Independent cases remain
available to the existing worker pool; the companion's vertex-dependent
negative follows its accepted geometry. Local validation uses one bounded
worker and no native setup, lowering, compiler, export or device observation.
The already received actual pair and full master are not prepared again.

New compiler helpers are enrolled by the existing
`tools/nw06_raster_*.py` source-fingerprint dependency in
`tools/ci/product_plan.py`; source-free RPT7 reader dependencies are in both
existing delivery helper lists. LF attributes bind new helper/test bytes under
Windows-style checkout. The single received checkout-byte comparison covers
the earlier exact-float/TCB/wire helpers and neutral controls.

The already received original-source cages, material, TCB, camera, D,D,P,
post and catalog receipts are retained; they are not rerun merely for custody.
The two editable source cues now use the full hierarchy, source curves,
world D,D,P lights and presentation-domain post. A single bounded CPU
preparation received both actual leaves: 29 resources, 32 roots and 93 roles
each. Actor payload bytes match the sealed source adapter result; the room's
three position channels pass an independent rounded product comparison,
with unchanged normal/UV/index bytes. The first comparison's negative-zero
expectation and its correction are preserved separately. Both complete
point-distance interval certificates pass. The complete linked-catalog
forecast and actual preparation ledger remain the next integration gate.
Every added helper joins the existing export/runtime dependency lists when
introduced. General package-version and linked PARM-limit work belongs to the
parallel Debris author; RPT7-specific hooks have this task's single writer.

## Whole-film source reservations

A whole film containing RPT7 opts into a 16 MiB source catalog and a 4,096-role
limit. Its complete reservation is computed at the public composition read,
before parsing can invoke raster admission and refine the first child's mesh.
An internal record-only parser retains graph/port checks and defers source
consumers during this scan. Captured peer bytes are then supplied unchanged to
the normal complete admission. The linker independently rebuilds its complete
reservation before source emission. Ordinary parse/validate defaults continue
to perform full source admission.
RPT7 uses the exact finite role charges above, with grammar inspection but
without cage refinement, source emission or point-path preparation. Legacy
raster banks reserve 1 MiB and 256 roles each; each legacy SDF occurrence
reserves 256 KiB and 32 roles; the master compositor reserves 64 KiB and one
role. These are explicit restrictions of this mixed mode, not proven maxima
of older emitters. Non-RPT7 films retain their existing admission.

The legacy raster quota contains the received retained catalog, whose largest
bank has 624,169 source bytes and whose largest role count is 119. The retained
SDF occurrences have three roles and approximately 100 KiB each. Quotas apply
to operator families and every selected profile, without a Candy-name or hash
allowlist. If a valid older leaf exceeds its mixed-mode quota, that composition
is rejected; it is not silently assigned more source memory. All roles count,
including preparation, refit, graphics and post. Repeated source strings count
for every owned role. A/B/A shares the same raster bank exactly as the existing
linker does; repeated SDF occurrences remain separately owned.

Before each global append, actual role count and UTF-8 bytes must fit the
reserved bank and complete catalog. A separate 8 MiB active-child construction
budget includes intermediate GeneratedShader objects and copies made with
`replace`, even when they share the same source string. This bounds accepted
child source storage without mistaking the smaller 1 MiB final reservation
for a pre-construction allocation limit. The source ledger keeps the retained
prefix plus active-child allowance separate from one additional inherited
8 MiB in-flight role allowance. These string-budget bounds are not claims
about Python object overhead or total process RSS; preparation still requires
its independent worker/time/process-memory envelope. A diagnostic observer
can receive the immutable preflight and final count receipts without changing
the shipping program or package metadata.

The helper is enrolled by the existing `tools/nw06_raster_*.py` compiler
fingerprint; it has no source-free package-reader or physical-bundle role.
Its LF checkout authority is the existing hierarchy-helper pattern. The
portable owner covers early complete overbooking, unique-bank reuse, the
exact legacy quota boundary, repeated/nonprimary-role charges and transient
scope cleanup. Public composition controls place RPT7 after legacy leaves and
prove that overbooking is refused before any raster reader is invoked. The
first attempted scanner used normal parse and the control exposed its hidden
source admission; that failed result is retained. Existing linked A/B/A
controls exercise the ordinary integration.

### Complete retained Candy catalog

The corrected public-entry preparation receives the actual complete FHD film
in 33.68 seconds on one CPU, with peak process RSS 147,572 KiB. Independent
Python and native C++ readers roundtrip the structural package. All twenty
clips remain, with nine unique raster banks. The 445 retained source roles,
including the compositor, have exactly their prior authenticated source hashes;
the six removed placeholder roles are replaced by the 186 paired-cue roles.

| Complete FHD catalog | Actual | Limit or reservation |
| --- | ---: | ---: |
| Resources | 212 | 4,096 records |
| Parameters | 42 | 4,096 records |
| Initialization instructions | 2,363 | 4,096 records |
| Frame instructions | 1,398 | 4,096 records |
| Roots | 202 | 4,096 records |
| Shader roles | 631 | 2,139 reserved; 4,096 maximum |
| Every owned HLSL role, including shared strings | 3,841,963 bytes | 14,197,248 reserved; 16,777,216 maximum |
| Linked cage payloads | 5,457,744 bytes | 8,388,608 maximum |
| Logical resource bytes | 178,332,036 | 178,334,004 conservative design reserve |

The retained SDF scratch maximum is 1,776 bytes, below the prior 3,744-byte
reserve. This explains the 1,968-byte reduction from the design forecast.
Read-only projection of the actual descriptors gives 45,621,636 fixed bytes
plus `64*output_width*output_height`: QHD 281,551,236 and UHD 576,463,236.
These are mathematical resource sizes, not driver allocations or receipts
of full QHD/UHD package preparation. Both larger profiles independently pass
the complete source-only reservation. The earlier neutral linked control
also exercises all three profiles through both readers.

The first whole-master attempt is retained as nonqualifying: composition
validation could prepare meshes before the then-linker-only reservation.
It also used an exact-resource-size expectation against a conservative
reserve. Public-entry tests exposed and closed the admission-order gap;
the corrected receipt accepts the smaller measured scratch allocation.
The structural shader containers used here do not predict production DXIL,
compiled package size, PSO memory, device initialization or native pixels.

Actual compiled/driver budgets, independent final code review,
Ready synthetic-merge CI and later qualification remain required. This
increment does not claim compiled or rendered native output. Physical
RTX validation remains deferred under the owner decision.
