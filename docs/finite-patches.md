# Finite oriented surfaces in ordinary Common films

`finite_patches` version1 selects reusable analytic triangles and convex
quadrilaterals on ordinary `nw.geom.box` enclosures. A selected enclosure is
not a visible solid. Every selected object keeps its ordinary geometry ID,
material, parent, transform, animation, BVH row and point-caster identity.
Prototype sharing avoids one object or shader case per individual face.

```json
{
  "finite_patches": {
    "version": 1,
    "prototypes": [{
      "geometry": "envelope",
      "faces": [{
        "origin": [-1, -1, 0],
        "u": [2, 0, 0],
        "v": [0.5, 2, 0],
        "corners": 4,
        "corner2": [1, 1],
        "sides": "front"
      }]
    }]
  }
}
```

The enclosing box must have positive clearance around the complete support,
including its zero-width axis. Its positive thickness is only a culling bound;
the hit test adds no surface thickness. The example uses a skew basis, so both
coordinates come from the full Gram inverse.

## Support and ownership

A triangle has vertices `O, O+U, O+V`. A quad has vertices
`O, O+U, O+aU+bV, O+V`, where `corner2` supplies `(a,b)`. Only a four-corner
face accepts `corner2`. Its positive, reserved convexity conditions are
`a>0`, `b>0`, `a+b>1`. `sides` accepts exactly `front` or `both`.
Geometry selectors must be unique, used ordinary box roots. Every face and
prototype has closed JSON members; duplicate members, booleans in numeric
fields, nonfinite values, collapsed support and unused selectors are refused.

One instance has one material and one caster disposition. Authored source
faces with different ownership therefore need separate ordinary instances,
even if their geometric support overlaps. The renderer does not infer a
material from geometry or merge source faces automatically.

A closed exterior remains a set of oriented finite surfaces. It has no signed
inside volume, implicit cap, Boolean fill or invented interior seam. For an
outward-oriented, front-only exterior, a primary ray starting inside rejects
the outgoing exit. Both-sided surfaces retain either direction with a facing
normal. A registered point occlusion ray tests the actual finite support from
both directions; an excluded caster never reaches the consumer. This does not
claim original raster edge ownership or historical stencil shadows.

## Packed orientation and numeric boundary

Let `A` be the composed local-to-world linear transform, `B` its ordinary
world-to-local inverse and `sigma=sign(det(A))`. For the stored ordered normal
`n`, a front primary hit requires `sigma*dot(n,B*ray)<0`. The world winding
normal is `normalize(sigma*transpose(B)*n)`. A both-sided hit flips that normal
when needed to face the incoming ray.
Before computing its length, the finite consumer divides the world normal
by its largest absolute component. This positive rescaling preserves direction
and prevents a finite tiny normal from disappearing when its length is squared.
An invalid normal rejects that face before selecting the winner in both paths.

The parity table is derived from the same packed NFS1 rows that `frameAt`
traverses. Each static compressed chunk uses an exact dyadic determinant of
its actual stored matrix after signed FTZ. A tracked chunk keeps the ordinary
strictly positive animated-scale keys, including step transitions; this
feature does not expand that existing authoring/wire contract. A static
reflection, including a static reflected parent above a positively animated
child, is supported. An untracked signed scale in a tracked position/rotation
chunk also retains its orientation.

The existing all-interval affine proof must pass first. Its strict
singular-value/error margin keeps the continuous path from nominal kernels
through every permitted rounded product away from rank loss. Consequently
the packed determinant sign cannot change. The parity calculation then follows
the actual compressed parent links, rather than multiplying ideal source
scale signs. It is memoized by object and emitted as a compact constant bitset.

Origin and basis components are finite normal binary32 values or canonical
zero in the local chart `[-512,512]`. Both squared basis lengths must be at
least `2^-20`; the relative Gram determinant must exceed `2^-16`. Admission
checks the stored dual basis, plane support, each canonical corner, convex
turns and positive enclosure reserve. A positive dyadic rescaling puts the
stored normal length below1 without changing its orientation. Actual packed
affine and swept/BVH safety remain required.

The intersection transforms an **unnormalized** local ray, so its parameter
remains world-ray distance. Scalar multiply, add, subtract and divide round
separately to binary32 with explicit signed FTZ. HLSL uses `precise` scalar
operations; the changed DXIL must also be qualified for that operation order.
The domain is `begin <= t < rayEnd`. Zero denominators, nonfinite intermediates,
points outside the enclosing field and failed triangle/quad halfspaces miss.
There is no hidden quad diagonal. Ties use computed distance, ordinary object
ordinal, then the original face ordinal. An analytic winner keeps its own
normal and bypasses SDF normal reconstruction.

The CPU finite-support kernel uses the same stored words and scalar order.
Ordinary host pose evaluation and Common normal normalization retain their
separate existing contracts; a CPU test alone does not establish native pose
or pixel identity. A neutral boundary control uses `3*stored(1/3)`: the
binary32 projection stores exactly1 before the edge test, while retaining the
binary64 product would incorrectly put the point outside.

## Compatibility, storage and cost

The initial route is stateless, one-sample Common `cs_6_0` with O2/O3. History,
particles, media, reflection bounces and unrelated all-object surface profiles
are refused. Source optics, named point lights, ordered ribbons, unlit box/sky
materials, ordered planar layers, NQF2 and linked Glare can coexist when their
geometry ownership is disjoint. Ordinary `convex_fields` can also coexist on
different fields. Old consumers retain their own additional restrictions.

Stationary `solid_surface` color and bump assignments, including a version3
container with a rounded postlight material on an ordinary peer, can coexist.
Patterned finite objects retain the existing isolated world-static canonical
inverse requirement. Color and bump affect albedo and the shading normal;
the finite geometric normal, depth and shadow support do not change. A selected
finite object cannot receive postlight, including through a shared material.
Keep postlight on disjoint ordinary fields.

The ordinary bloom and Reinhard chain can also coexist. Admission reuses the
complete conditional material/radiance/effects proof exactly once, including
when no postlight assignment exists. Its static lit-receiver and valid
normalization premises remain controlling; this is not an all-ray native
finiteness or pixel-parity claim. An animated unpatterned finite object keeps
its earlier support without effects, but must meet the existing static
receiver scope when these effects select the shared proof.

When shadows are enabled, a finite film that declares `solid_surface` or
nonempty effects must also declare the existing explicit
`point_shadow_casters` policy. That policy selects two-sided finite occlusion
in the CPU shadow call as well as Common, retains whole-owner exclusion, and
allows excluded casters to remain primary-visible. Shadow-disabled films do
not need this policy. Legacy finite-only films without either new combination
retain their previous no-policy behavior; an omitted or empty effects record
does not opt them into the new contract.

Constants occupy20 words per face and4 words per prototype, plus one field
selector word and one parity bit per ordinary object. Only CSMain receives
these constants and the finite hit body. Prepare/refit keep their ordinary
source. Existing NFS1 records and prepared/player resources do not change;
source-free readers continue to validate those ordinary records. Independent
source-demand replay authenticates the new declaration and exact primary
marker, and rejects missing or misplaced markers.

Construction reserves4096 bytes and4096 work units per face,1024 per
prototype, explicit field metadata and128 bytes per object for the temporary
orientation walk. Existing geometry allowances, including the64MiB host
ceiling, remain controlling. Disjoint convex proof storage/work shares that
allowance. Runtime accounting charges64 per selected object plus512 per
visited face, with an explicit lookup cost for ordinary peers. It retains
real shadow ranges, BVH/preparation, material, NQF2 and overlay work. Source
text still must fit the existing8MiB limit; the enclosure SDF/scalar/march
fragments remain counted even when the selected runtime bypasses them.

The orientation walk reads each packed object once and follows memoized
parent links. It reuses ordinary Scene admission's strictly positive animated
scale rule and the completed packed all-interval affine certificate. It never
rescans a shared scale-key span, so its reported additional key visits are zero.

Large linked-film parameters use the separately versioned NWP1.3 flag8 /
24MiB **PARM-only** rule described in `nwp-format-v1.md`. Finite patches do not
implicitly request that extension, change other section caps or bypass a
smaller caller budget. Omitting the declaration preserves the prior source,
NFS bytes and role inventory.

## Validation ownership

Mandatory neutral controls cover skew Gram coordinates, triangle/quad edges,
near/far and face ties, separate F32 stores, closed-shell inside origins,
two-sided registered shadows, static reflections with positive child
animation, closed JSON, explicit costs, disjoint convex fields, omission,
source-role ownership and transactional Studio edits. The existing whole-film
wire test also carries one combined NQF2/ribbon/R3/finite/Glare structural
package through both readers. Structural shader containers are not native
qualification.

Coexistence controls use the actual CPU shadow entry point for missing-policy
rejection, back-side blockers, whole-owner exclusion and primary visibility.
They also cover stationary color/bump, disjoint version3 postlight, nearest
ordinary/finite winners, once-only Common/CPU effects proof, its overflow and
animated-receiver refusals, shadow-disabled films and legacy empty-effects
source identity.

Actual production source joins, complete scene admission and rendered
fidelity remain explicit production work. Native execution has a separately
reviewed scope; these controls do not grant physical RTX acceptance.
