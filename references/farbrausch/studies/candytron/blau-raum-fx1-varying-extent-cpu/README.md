# VEP1 CPU interpreter R5 (detached, not a workflow)

Implements the limited PROCEED of the independently approved VEP1
DESIGN R1 (52c6b3f8d3ab56e596e2ba71dc0e805ce54f49df19b218f4372189360684b22d):
strict, bounded, explicitly opt-in two-extent RGB8 CPU interpreter and
abstract sequential lease validation. No product parser, shared file,
shipping graph, native queue, physical device, CI or master is changed.
No external packages are required. Run python -B -m unittest -v in
this directory (fifteen tests, approximately 3 seconds).

## Runner API and limits

- read(bytes) accepts only the new detached vep1-cpu-r1 descriptor.
  Unknown or duplicate keys, nonintegral/bool operands, unbounded
  token/nesting, unsupported opcodes, duplicate/unused extents and
  incorrect stage bounds fail closed. Enum positions require exactly
  builtin str before any comparison; caller equality methods never run.
  No fallback to stock formats.
- plan(recipe, (cue_key, viewport_owner, frame_context)) validates
  immutable operands and derives the complete ordered lease schedule.
  Two distinct sorted power-of-two extent classes (axis 2–512),
  2–8 stores, every read bound to root or prior written generation.
- execute(plan, immutable_rgba8_root_bytes) processes the actual
  selected storage for every pixel of every branch store. The root is
  1024×1024, exactly 4 MiB; alpha is ignored. The four CPU-private
  RGBA8 surfaces count toward at most 4 MiB logical scratch.
  CPU scratch headers, Python evaluation overhead and root are separate.
  A completed run issues an opaque capability to the terminal snapshot;
  the snapshot holds only final branch and original root. Other slots
  are torn down before issuance. A same-scope concurrent or outstanding
  result refuses before allocation; call release(token, expected_scope)
  to retire it. One authoritative registry cell per scope holds the
  in-flight claim, then a worker-owned provisional snapshot, then a
  committed token/snapshot. A provisional token is unreadable, remains
  exclusive if the token dies, and can never expire. Only the exact
  post-unwind successful handoff promotes it, after which retirement
  removes authority and snapshot in one mutation and a weak callback
  can discard committed ownership on token loss. Neither touches a
  later identity. No dataclass-field authority or raw pixels leave issue.
- inspect(token, expected_scope) returns only immutable generation/
  extent/transition metadata. presentation(token, expected_scope,
  output_extent, aspect, output_pixel, layers) samples the issued branch
  and root with the usual reduced
  denominator and matte. Optional layers take already resolved RGB8
  codes and Q16 rectangles in stock ADD then MUL order, with clipping.
  Timing/curve decoding is deliberately not duplicated here.

Sampling uses exact integer coordinates and Euclidean clamp-to-edge
bilinear taps in the input lattice. It keeps both saturating
RGB8 pair stores, normalizes author FXColor gain ×4 once, blends
smooth/add before ordinary optional terminal layers, and keeps
legacy one-extent graphs and readers untouched. The neutral branch
test compares to the exact legacy B=0 smooth/add equation for a
constant input, not a packaged old shader or a workload speedup.

## Exact isolated evidence

The included global42-receipt.json reproduces the selected original
operations, not author pixels. It is the same independently
content-bound source receipt
(ffc4888818224de6d58f94b1f8190533dabd77f69e1b88c69f9a1181759606bc).
Nothing archival is executable or shipped here. The exact branch
test processes the actual 256²→128×64→256² lattices of the reconstructed
post on a bounded synthetic RGB pattern, keeping 589824 logical scratch
bytes and measuring three fixed output RGB8 controls from the separate
DESIGN proof (no rerun of its broad negative cases). It checks the
source-derived lifetime of private slot generations, including final
read of root and generation 6; no stale intermediate is accepted. A
failed CPU stage or final freeze tombstones the owning arena and raises
a fresh sanitized signal after clearing inactive traceback frames. The
original error and its context/cause are not chained to the outward
error. Numeric SystemExit codes and KeyboardInterrupt semantics survive;
a fresh invocation may run on the same scope after failure. The tests
inject OOM, interrupt and numeric SystemExit after actual allocation,
both during stage execution and final freeze. They also verify that a
failed presentation cannot expose snapshot frames through its error.
The reservation itself is inside the guarded transaction; interruption
after a successful reserve or a successful internal issue cancels only
that identity claim, whether or not an external caller still holds
the canceled token. A fresh same-scope transaction can then run.
Interruption after retirement leaves the old token unissued, and a later
generation cannot be removed by it. R4 keeps the identity claim live until
owned traceback frames, including chained work exceptions, are scrubbed.
The cancellation observer verifies private storage is absent before the
scope becomes reusable. The caller's pre-existing outer handler is not
cleared as if it were private work. R5 retains that exclusion even if
clearing the outer failed frame drops the last provisional token
before clearing an inner cause. The combined test observes actual
inner bytes still live precisely at this boundary, confirms scope
admission refuses, then confirms those bytes are gone and retry succeeds.
A provisional token never serves a public read.

New opaque token, wrong expected scope, other scope with equal-sized
pixels, stale token after retirement, and attempted field replacement
all refuse. Same-scope overlap from inside a running stage refuses. The
scope registry holds a read lock until a sampled public operation
finishes; release and reuse cannot overlap that read. Multiple frame
contexts do not share working slots. This is public API authority
inside a trusted Python process, not a sandbox against in-process
reflection or monkeypatching of private helpers.

## Native integration remains HOLD

Ledger events (begin, complete_rgb8, terminal_readable) are an
abstract CPU proof of ordering and data ownership, not D3D12
barriers, recorded dispatch behavior or a queue fence. A separate
typed native receiver and proof must bind exact resource states on
the actual queue (UAV→non-pixel SRV producer, SRV→UAV reuse), exact
barriers, descriptor relocation, branch/root lifetime through the
terminal fence, no hidden cross-frame alias, allocation budgets,
actual dispatch and present evidence. No unapproved reader, wire
version, whole-film link, HLSL, device run, CI or master change.
