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
aliasing and typed relocation. Portable C++ syntax and the retained source
reader control are intermediate checks; a complete neutral new-source package
roundtrip remains required after the Render11 producer is connected.

The already received original-source cages, material, TCB, camera, D,D,P,
post and catalog receipts are retained; they are not rerun merely for custody.
Subsequent increments add source TCB, absolute noise, the ordered hierarchy,
typed RPT7 ownership/relocation, logical Q8 output and editable source cues.
Every added helper joins the existing export/runtime dependency lists when
introduced. General package-version and linked PARM-limit work belongs to the
parallel Debris author; RPT7-specific hooks have this task's single writer.

Actual complete-source/compiled/driver budgets, independent final code review,
Ready synthetic-merge CI and later qualification remain required. This first
increment does not claim complete cue adoption or native execution. Physical
RTX validation remains deferred under the owner decision.
