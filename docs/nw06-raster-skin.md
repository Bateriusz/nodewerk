# One frame-owned skinned prototype

[The reviewed contract](https://github.com/Bateriusz/nodewerk/issues/113#issuecomment-7746405788)
adds `nw.mesh.skinned_cage@1.0.0` through the ordinary initialization
`nw.residency.generate_mesh` bridge to `nw.render.raster_passes@12.0.0`.
Render12 requires exactly one such prototype, one full source camera window
and directional lights. Static Cage2 and Cage3 peers retain their own
admission. A graph can reference the animated prototype repeatedly in
ordered groups and passes. The frame evaluates it once per active bank.

Use the full package reader and player. Standalone export excludes the
frozen specialization. The ordinary full linked profile and its buffer,
audio, presentation and composition rules apply independently.

## Authored inputs and clock

The closed recipe in `tools/nw06_raster_skin.py` contains a smooth Cage2
with exactly one subdivision, bone rows in parent order, ordered byte
influences summing to 255 per control, a scalar source TCB phase, positive
uniform scale and signed translation in Q16, and a Boolean Z reflection.
Each bone has a global bind SRT and two local pose SRTs. Euler angles are
unwrapped turns. All original positions and UVs cross the Cage2 decimal and
Q40 boundary. UV refinement runs once during preparation. Position
refinement follows skinning on every frame.

Tick already contains the effective local start. The recipe stores the same
window and rational clock that the camera uses. The linker and both readers
check each linked occurrence, including reuse of a previously admitted
bank. Direct duration must equal the window duration. Phase uses split
unsigned products and the reduced ratio. The actor uses integer branches
at keys, a correctly rounded positive binary32 phase ratio even for zero
tension and continuity, and six separate precise Horner operations. Round
the offset times 65536 to nearest even, add the signed Q16 base once, and
take `(bits & 65535) >> 6`. The resulting factor is exactly q/1024.

## Ownership

RPT8 extends the RPT7 directory with a 208-byte header and one kind-1 row.
Each bank uploads only the table, actor recipe and canonical indices, and
any static pairs. The readers derive the exact sections and all connectivity
from anchored directed rings. They check FIFO reciprocal ranks, cyclic
fan membership, new face and anchor order, the canonical quad diagonals
and every ordered normal contribution.

The SKIN root requires serialized Root Signature 1.0. It binds the clock
at b0, typed recipe at t25, raw scratch at u1 and the final raw vertex
buffer at u2. The palette, controls, centres, edges with evens, and
normals execute in that order. Scratch holds 24
words per bone followed by four words per control and refined vertex. The
first four control W words preserve Tick, phase, signed callback bits and q.
The last dispatch writes the complete 32-byte IA rows. Both material passes
bind that same buffer. The two mutable resources have no upload owners.
No parameter may use either mutable resource ID or its reserved
`nw.buffer.init.<id>` name, including ordinary scalar metadata.
State-4 barriers restore the UAVs each evaluation and order the scratch
dependencies. Rebinding the indexed mesh selects the final IA states.

## Admission error budget

The bound concerns the norm of every admitted output. Comparing measured
positions and normal directions to a particular source remains a separate
qualification. In particular the angle reference for the polynomial is the
rounded radian input. Compute each local channel as binary32 subtraction,
multiplication by q/1024 and addition to the first endpoint, separately
rounded. Multiply the resulting turns by binary32 0x40c90fdb once. Preserve
this order in the source oracle, including for large unwrapped turns.

For the ordinary noncontracted additions and products let u be 2^-24.
Use a relative error u plus an additive 2^-120 per operation to cover
flushed subnormal inputs and results on the normalized rotation path.
The rational interval test `test_skin_emitted_rotation_envelope` reads the
emitted constants. It bounds the rounded argument by 1609, nearest quadrant
by 1025 and residual magnitude by 0.787. The high quadrant product is exact
because 1.5703125 is 201/128. The test propagates the low-product error,
coefficient rounding and each Horner multiplication and addition, and adds
the next alternating Taylor term. Sine and cosine have absolute error below
0.00001 on this domain. No sampling or host trigonometry enters admission.

The stored-word proof in `tools/nwp_raster_skin.py` propagates nonnegative
Q16 ceilings. Each guarded stage multiplies its norm upper bound by 1.01,
rounds upward and adds one grid unit. These margins cover the following
local errors before the next stage.

- Endpoint interpolation has error below 8u times the larger endpoint
  magnitude per component, plus a negligible absolute underflow term.
  This follows by bounding the exact difference by twice that magnitude
  and accounting separately for subtraction, product and final addition.
- Euler entries sum at most two products of up to three trigonometric
  factors. Their absolute error is below 0.0001, using
  2 × ((1.00001)^3 − 1) plus eight rounded operations. The Frobenius
  error and therefore spectral error are below 0.0003. The exact rotation
  at the rounded argument has spectral norm one. Scaling the rows,
  including the inverse bind reciprocal, contributes less than 0.00001
  times the largest row scale using even eight u for the reciprocal.
- A length-three dot product uses three products and two sums. Its absolute
  error is at most 6u times the sum of absolute terms plus underflow.
  Cauchy-Schwarz bounds that sum by the row and column norms multiplied.
  Three times the per-entry bound covers an entire matrix. Translation
  adds another rounding to the sum of the two offset bounds. Compose
  already guarded matrices, so each guard only pays for its own operation.
- The four positive byte weights and the largest 65-term smooth stencil
  have exact sum one. Allowing eight u for division, one u for a weighted
  product and up to 65 additions gives relative norm growth below 0.00002
  using the sum of weighted input norms. The even self coefficient at
  valence two is zero. Positive scale and signed translation use the same
  norm-sum bound. The extra Q16 unit exceeds all additive underflow terms
  even through products by the largest permitted affine magnitude, 512.

The final two stencil guards must fit radius 64. Path admission uses that
full radius, normal radius 1.001 and UV radius 46. A coarse transformed
bound above 128 fails without a static fallback. The normal kernel scales
each edge by its largest absolute component before squaring. An edge with
largest component below 1e-24 times any other edge of length at most 128
cannot reach the 1e-20 contribution threshold. The guarded sum normalizes
above squared length 1e-6 and otherwise selects +X.

## Scope

The neutral controls use structural shader records. They check the graph,
clock, geometry data, command order, reentry and budget boundaries. Native
reader, shader compilation, instrumented IA readback, image movement and
source-specific accuracy require their own consuming evidence. This change
does not author a cue or certify performance or physical hardware.
