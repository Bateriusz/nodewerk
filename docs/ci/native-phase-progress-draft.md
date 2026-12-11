# NW-55 parent phase observations (offline Draft)

This is the additive [NW-55 phase-A observation slice](https://github.com/Bateriusz/nodewerk/issues/220), not a
workflow, new timeout policy, or Windows qualification. Its parent is the
published NW-53 commit agreed in #220. The current stock command stays off;
explicit opt-in is the final extra flag:

    python tools/ci/start004_projection_native.py --reader-receipt READER --revision EXACT_HEAD_SHA --dxc DXC --out NEW_OUTPUT --native-phase-progress

Nothing invokes that opt-in in the current workflow. On an independently
authorized exact Windows run, the parent can report flushed stderr lines
prefixed with NW55 and keep matching JSONL observations in
NEW_OUTPUT/native-phase-progress.jsonl. Child JSON, command journal, raw
frames, and the original proof receipt remain separate and unchanged. In
particular, START and a successful protocol ACK do not mean a frame passed
image comparison. Existing qualification still depends on the stock proof.

The additive observations identify authenticated input/reader preparation,
source staging, each ordinary package, shader inspection, named DXC role
replays and controls, capture role, reader launch/ready, frame submission,
ACK, readback/comparison acceptance, retirement and cleanup. Fields are
closed identifiers, range-checked ordinals/ticks/slots, UTC projected from
the monotonic run origin, duration and elapsed milliseconds, the original
work/fence configuration, work remainder, and an effective remainder only
when explicitly observed from the original capture calculation. Optional
local owner is unknown rather than inferred from a failed subprocess. No
commands, paths, output streams, environment, exceptions or raw proof bytes
are copied into the new records. Nested phase durations are not additive to
elapsed time. Before cleanup, the parent records the observed initial
failure; the unchanged legacy cleanup path can still raise a different
exception, which is independently logged as secondary.

The parent enqueues at most 128 pending compact records; each is limited to
640 bytes and the run admits at most 768 attempts. The worker uses a duplicate
raw console descriptor to avoid holding the host Python stream's interpreter
shutdown lock if the sink stalls. No proof step waits on that writer. A
best-effort drain of up to 100 ms happens only after the stock proof receipt
and summary. Queue overrun produces an incomplete trace when the sink can
still publish it; a broken sink or hard cancellation may produce no terminal
TRACE marker at all. Neither can qualify a timing measurement or change
the stock proof. The worker reports immediately by raw writes when healthy;
heartbeat, live Runner visibility, and any change to process watchdog or
cleanup reservation are intentionally excluded from this Draft.

Local controlled subprocess/clock, saturated sink, source and legacy
capture/coordinator tests are not Windows timings. Before any activation,
verify exact-source on an authorized supported runner, record actual
toolchain/reader/adapter/cache context, controlled failures, observed
overhead, unchanged proof schema and the original failure. The later
measured deadline hierarchy and any update to normative CI policy are
separately reviewed. No broad repeat of the known failure is requested.
