"""One exact editor-to-sample clock for the entire authored Cube."""
from fractions import Fraction


RATE = 48_000
BEAT_Q16 = 152_917
END_BEAT = 504

# Contiguous independently authored camera/arrangement cue IDs in reference order.
SECTIONS = (
    (0, "approach"), (32, "lattice_a"), (48, "lattice_b"), (64, "tilt"),
    (96, "sway"), (128, "fractured_pivot"), (160, "fractured_path"), (192, "near_grid"),
    (224, "cavern"), (312, "return"), (344, "fractured_return"), (376, "inner_lattice"),
    (408, "orbit"), (440, "departure"), (472, "credits"),
)
CREDIT_BEATS = (472, 474, 476, 478, 480, 484, 500)
MUSIC_BEATS = (0, 32, 224, 304, 312, 472, 500, END_BEAT)


def at_beat(beat: int | Fraction) -> int:
    return round(Fraction(beat) * RATE * (1 << 16) / BEAT_Q16)


def at_grid(sixteenth_beats: int) -> int:
    """Absolute 1/16-beat grid (64 positions in a four-beat bar)."""
    return at_beat(Fraction(sixteenth_beats,16))


DURATION = at_beat(END_BEAT)
