"""Portable WorldFrame admission controls; no renderer activation."""
from fractions import Fraction
from pathlib import Path
import random
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from nw06_world_frame import (WorkBudget, WorldCoordinate, WorldFrameError,
                              parse_decimal, parse_exact_decimal)

_UNIT = 1 << 24
_CELL = 1 << 32
_TOP = (1 << 95) - 1
_BOTTOM = -(1 << 95)


def _parse(token):
    token = token.encode("ascii")
    return parse_decimal(token, WorkBudget(len(token), 97 * 48))


def _oracle(token):
    # Used only with bounded, valid oracle inputs, not hostile test vectors.
    return round(Fraction(token) * _UNIT)


def _decimal(n, halfway=0):
    """Exact decimal spelling of n quanta + halfway * .5 quanta."""
    num = (2 * n + halfway) * 5**25
    sign = "-" if num < 0 else ""
    digits = str(abs(num)).zfill(26)
    return sign + digits[:-25] + "." + digits[-25:]


@pytest.mark.parametrize("token", ["+0", "-0e+21", "1.25", "+.0625e01", "5.",
                                  "001.0e2", "-.3", "-0.0000000298023223876953125"])
def test_ordinary_oracle_and_canonical_bytes(token):
    coord = _parse(token)
    assert coord.relative_quanta(WorldCoordinate(0, 0)) == _oracle(token)
    assert WorldCoordinate.decode(coord.encode()) == coord
    assert len(coord.encode()) == 12


def test_independent_exact_oracle_at_ties_and_carries():
    rng = random.Random(417)
    ns = [-_CELL, -2, -1, 0, 1, 2, _CELL - 1, _CELL,
          *[rng.randrange(_BOTTOM + 1, _TOP - 1) for _ in range(80)]]
    for n in ns:
        for halfway in (-1, 0, 1):
            s = _decimal(n, halfway)
            c = _parse(s)
            assert (c.cell, c.remainder) == divmod(_oracle(s), _CELL)


def test_seam_endpoints_and_widening():
    assert _parse(_decimal(-1)) == WorldCoordinate(-1, _CELL - 1)
    assert _parse(_decimal(_CELL, -1)) == WorldCoordinate(1, 0)
    assert _parse(_decimal(-_CELL, -1)) == WorldCoordinate(-1, 0)
    low = _parse(_decimal(_BOTTOM, -1))
    top = _parse(_decimal(_TOP))
    assert (low.cell, low.remainder) == (-(1 << 63), 0)
    assert (top.cell, top.remainder) == ((1 << 63) - 1, _CELL - 1)
    assert top.cell - low.cell == 2**64 - 1
    assert top.relative_quanta(low) == 2**96 - 1
    assert low.relative_quanta(top) == -(2**96 - 1)
    assert top.encode() == b"\xff" * 7 + b"\x7f" + b"\xff" * 4
    for s in (_decimal(_TOP, 1), _decimal(_BOTTOM, -1) + "1"):
        with pytest.raises(WorldFrameError, match="rounds outside"):
            _parse(s)


def test_relative_precision_survives_extreme_anchor():
    for anchor in (0, 2**25, 2**45, -2**45, 2**65, -2**65):
        eye = _parse(f"{anchor}.875")
        # Use cell-local offsets so cancellation is exercised without syntax
        # that changes sign direction at negative anchors.
        pos = WorldCoordinate(eye.cell, eye.remainder - 1)
        assert pos.relative_quanta(eye) == -1
        assert pos.relative_f64(eye) == -2**-24


def test_saturated_exponents_bounded_prefix_and_long_cancellation():
    zero = WorldCoordinate(0, 0)
    assert _parse("1e-1000000000") == _parse("-0e+" + "9" * 100_000) == zero
    with pytest.raises(WorldFrameError, match="rounds outside"):
        _parse("1e+" + "9" * 100_000)
    assert _parse("1" + "0" * 100_000 + "e-100000") == _parse("1")
    half = _decimal(0, 1)
    assert _parse(half + "0" * 100_000) == zero
    assert _parse(half + "0" * 100_000 + "1").remainder == 1
    with pytest.raises(WorldFrameError, match="invalid decimal exponent"):
        _parse("1e-" + "9" * 100_000 + "x")


def test_budget_reserved_before_lexing_and_actual_span_used():
    source = b"junk-1.25suffix"
    ledger = WorkBudget(5, 97 * 48)
    assert parse_decimal(source, ledger, start=4, end=9) == _parse("-1.25")
    assert ledger.lexical_bytes == 0
    assert 0 < ledger.comparison_digits < 97 * 48
    short = WorkBudget(4, 97 * 48)
    with pytest.raises(WorldFrameError, match="lexical work allowance"):
        parse_decimal(b"garbage", short, end=5)
    assert (short.lexical_bytes, short.comparison_digits) == (4, 97 * 48)
    with pytest.raises(WorldFrameError, match="byte span"):
        parse_decimal(b"1", WorkBudget(99, 99), end=2)


def test_one_shared_ledger_preserves_comparison_work_across_fast_exits():
    bad = b"1e-" + b"9" * 100_000 + b"x"
    lexemes = b"x", b"0", b"1e-1000000000", b"1", b"1e1000000000", bad
    ledger = WorkBudget(sum(map(len, lexemes)), 97 * 48)
    with pytest.raises(WorldFrameError, match="significand"):
        parse_decimal(lexemes[0], ledger)
    for token in lexemes[1:3]:
        assert parse_decimal(token, ledger) == WorldCoordinate(0, 0)
    with pytest.raises(WorldFrameError, match="invalid decimal exponent"):
        parse_decimal(bad, ledger)
    assert ledger.comparison_digits == 97 * 48
    with pytest.raises(WorldFrameError, match="rounds outside"):
        parse_decimal(lexemes[4], ledger)
    assert ledger.comparison_digits == 96 * 48
    assert parse_decimal(lexemes[3], ledger) == _parse("1")
    assert ledger.lexical_bytes == 0


def test_overflow_charges_its_single_attempt_but_not_any_search():
    token = b"1e1000000000"
    ledger = WorkBudget(2 * len(token) + 1, 48)
    with pytest.raises(WorldFrameError, match="rounds outside"):
        parse_decimal(token, ledger)
    assert ledger.comparison_digits == 0
    with pytest.raises(WorldFrameError, match="comparison work allowance"):
        parse_decimal(token, ledger)
    assert parse_decimal(b"0", ledger) == WorldCoordinate(0, 0)
    assert (ledger.lexical_bytes, ledger.comparison_digits) == (0, 0)


@pytest.mark.parametrize("digit_allowance,calls", [(0, 0), (47, 0), (48, 1), (95, 1)])
def test_comparison_exhaustion_precedes_unaffordable_comparison(
        monkeypatch, digit_allowance, calls):
    import nw06_world_frame as frames

    comparator = frames._compare_midpoint
    attempts = []

    def observe(*args):
        attempts.append(args[-1])
        return comparator(*args)

    monkeypatch.setattr(frames, "_compare_midpoint", observe)
    ledger = WorkBudget(2, digit_allowance)
    with pytest.raises(WorldFrameError, match="comparison work allowance"):
        parse_decimal(b"1", ledger)
    assert len(attempts) == calls
    assert ledger.comparison_digits == digit_allowance - calls * 48
    assert parse_decimal(b"0", ledger) == WorldCoordinate(0, 0)
    assert ledger.lexical_bytes == 0


@pytest.mark.parametrize("bad", [b"", b".", b"+", b"e1", b"1e", b"1E-", b"1e++3",
                                 b"1.0.0", b" 1", b"1\x00", b"NaN", b"Infinity", b"1_0"])
def test_lexical_errors_are_closed(bad):
    with pytest.raises(WorldFrameError):
        parse_decimal(bad, WorkBudget(len(bad), 97 * 48))


@pytest.mark.parametrize("wire", [b"", bytes(11), bytes(13), bytearray(12)])
def test_wrong_wire_shape_rejected(wire):
    with pytest.raises(WorldFrameError, match="12 bytes"):
        WorldCoordinate.decode(wire)


@pytest.mark.parametrize("bad", [(-(1<<63)-1, 0), (1<<63, 0), (0, -1),
                                (0, _CELL), (False, 0), (0, True)])
def test_noncanonical_construction_rejected(bad):
    with pytest.raises(WorldFrameError):
        WorldCoordinate(*bad)


def test_conversion_work_is_bounded_independently_of_exponent(monkeypatch):
    import nw06_world_frame as frames

    comparator = frames._compare_midpoint
    retained = []

    def observe(order, prefix, sticky, lower):
        retained.append(len(prefix))
        return comparator(order, prefix, sticky, lower)

    monkeypatch.setattr(frames, "_compare_midpoint", observe)
    assert _parse("1e-1000000000") == WorldCoordinate(0, 0)
    assert retained == []
    with pytest.raises(WorldFrameError, match="rounds outside"):
        _parse("1e1000000000")
    assert retained == [1]
    retained.clear()
    assert _parse(_decimal(0, 1) + "0" * 100_000 + "1").remainder == 1
    assert 0 < len(retained) <= 97
    assert max(retained) == 48


def test_exact_world_lattice_preserves_authored_axes():
    for n in (_BOTTOM, -_CELL - 1, -1, 0, 1, _CELL + 1, _TOP):
        token = _decimal(n).encode()
        work = WorkBudget(len(token), 98 * 48)
        coord = parse_exact_decimal(b'[' + token + b']', work, start=1, end=1 + len(token))
        assert coord == WorldCoordinate(*divmod(n, _CELL))
        assert work.lexical_bytes == 0
    for token in (b'-0e999', b'+0001.25000e2', b'129.' + b'0' * 10000):
        assert parse_exact_decimal(token, WorkBudget(len(token), 98 * 48)) == _parse(token.decode())
    for token in (b'1e-9999', b'-0.0000000298023223876953125', b'0.1',
                  b'1.' + b'0' * 10000 + b'1', _decimal(_TOP + 1).encode(),
                  _decimal(_BOTTOM - 1).encode(), b'1e9999', b'1' + b'0' * 10000 + b'x'):
        with pytest.raises(WorldFrameError):
            parse_exact_decimal(token, WorkBudget(len(token), 98 * 48))


def test_exact_comparison_has_separate_work_charge():
    work = WorkBudget(1, 97 * 48)
    rounded = parse_decimal(b'1', work)
    used = 97 * 48 - work.comparison_digits
    with pytest.raises(WorldFrameError, match='comparison'):
        parse_exact_decimal(b'1', WorkBudget(1, used + 47))
    work = WorkBudget(1, used + 48)
    assert parse_exact_decimal(b'1', work) == rounded
    assert work.comparison_digits == 0
    assert parse_exact_decimal(b'-0', WorkBudget(2, 0)) == WorldCoordinate(0, 0)
