# Scalable score and voices

The authoring document keeps named instruments, exact note IDs and named track
buses. Optional reusable `patterns` contain a positive `length_ticks` and local
`notes`. A track's `clips` reference those definitions with `pattern`,
`start_tick`, and positive `repeat`. The encoder rejects out-of-range repeats
and checks total expanded storage **before** flattening. A clip does not
recursively instantiate other clips. Equal-tick ordering remains stable. Notes
on the same bus share that bus's gain automation; additional buses have distinct
numeric routing IDs assigned in lexical order after music=0 and effect=1.

Source input within legacy v2 ranges emits its original bytes. Otherwise the
same encoder automatically writes NWAS v3. All fields are little-endian:
32-byte header (magic, u32 version 3, u64 duration, u32 note count, instrument
count, curve count and bus count); legacy 40-byte instrument records; 28-byte
notes (u64 tick, u32 duration, frequency in mHz, velocity in thousandths,
instrument ID, bus ID). Curve headers are u32 bus, u32 key count; each key is
u64 tick/u32 gain in thousandths. Curves are in strictly ascending bus order.
Notes are in nondecreasing onset order. Decoders reject truncation, trailing
bytes, invalid indices, times, ranges or duplicate curves. Resource IDs, note
length and counts have their actual u32 field widths; ticks are limited to
2^53−1 so adjacent ticks remain representable for interpolated playback.
Legacy v1/v2 remain readable, including v1 mono and v2 stereo PCM.

Source admission defaults to a configurable 16 MiB score-working-set estimate
and 64 *simultaneous* voices, not 64 events in a song. The estimate accounts for
expanded events, instruments, keys, and active voices. A specialized player is
bound to a checksummed score and embeds its verified actual peak. Generic native
hosts can pass `AudioResources` into `DecodeSong` to select their own admission
budget. Studio's package-host preview now obtains the verified actual v3 peak
from the export manifest, checks the score bytes and digest, and binds the peak
to the loaded package SHA-256. The native host independently sweeps the decoded
half-open note intervals, checks the declared peak and rejects missing/stale
or insufficient authorization rather than silently dropping notes. Legacy
preview commands retain the default budget. Edit > Audio score budgets validates
a new score copy through the shared compiler and selects it for preview/export;
the original is not overwritten. Physical WASAPI verification remains separate.
Offline RIFF output is separately bound
by that file format’s 32-bit chunk length, not by playback duration. The NWP package retains its independent section/input memory limits.
Physical CPU budget and endpoint qualification still need actual measurements.

On start the native stream indexes interval maxima, sample onsets and immutable
automation records, computes the actual peak at the output rate, and allocates
the active pool. In steady state it visits only audible voices plus boundaries;
there is no callback allocation, lock, whole-score search or file access.
Random seek queries the interval index rather than replaying the full score;
filter reconstruction is bounded to two one-second windows per overlapping
voice. WASAPI starvation recovery reuses this index via `Seek`.
