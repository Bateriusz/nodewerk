"""Private, partial source-emission meter. Not an ordinary CAT producer."""
from contextlib import contextmanager


class _SourceMeter:
    def __init__(self, *, retained_limit=16 * 1024**2, scratch_limit=8 * 1024**2,
                 metadata_limit=128 * 1024):
        for limit in (retained_limit, scratch_limit, metadata_limit):
            if type(limit) is not int or limit < 0:
                raise ValueError("invalid private source meter limit")
        self.retained_limit, self.scratch_limit = retained_limit, scratch_limit
        self.retained = self.scratch = self.peak_scratch = 0
        self.metadata_limit = metadata_limit
        self.metadata = self.peak_metadata = 0

    @contextmanager
    def _live_metadata(self, amount):
        if not 0 <= amount <= self.metadata_limit - self.metadata:
            raise ValueError("CAT emission bounded image descriptor metadata limit")
        self.metadata += amount
        self.peak_metadata = max(self.peak_metadata,self.metadata)
        try:
            yield
        finally:
            self.metadata -= amount

    @contextmanager
    def _live(self, amount):
        if not 0 <= amount <= self.scratch_limit - self.scratch:
            raise ValueError("CAT emission live source scratch limit")
        self.scratch += amount
        self.peak_scratch = max(self.peak_scratch, self.scratch)
        try:
            yield
        finally:
            self.scratch -= amount

    @contextmanager
    def _batch(self):
        before = self.retained
        try:
            yield
        except BaseException:
            self.retained = before
            raise

    def _commit_ascii(self, size, maximum, build):
        # Destination bytes are admitted before the join/specialization runs.
        if not 0 <= size <= maximum or size > self.retained_limit - self.retained:
            raise ValueError("CAT emission retained source limit")
        self.retained += size
        try:
            out = build()
            if type(out) is not str or not out.isascii() or len(out) != size:
                raise ValueError("CAT emission exact source formula differed")
            return out
        except BaseException:
            self.retained -= size
            raise

    def _one_uint(self, leading, value, trailing, *, upper, maximum):
        if type(value) is not int or not 0 <= value <= upper <= 0xffffffff:
            raise ValueError("CAT emission unsigned atom outside admitted domain")
        # No formatting needed to establish the atom's exact width.
        width, power = 1, 10
        while value >= power:
            width += 1
            power *= 10
        with self._live(32):  # one bounded ASCII decimal and fixed scratch
            return self._commit_ascii(len(leading)+width+len(trailing), maximum,
                                      lambda: "".join((leading, str(value), trailing)))

    def _template(self, path, replacements, *, raw_limit, maximum):
        if (type(raw_limit) is not int or not 1 <= raw_limit <= 4096
                or type(replacements) not in (tuple, list) or not 1 <= len(replacements) <= 4
                or any(type(pair) is not tuple or len(pair) != 2 or any(
                    type(value) is not str or not 1 <= len(value) <= 128 or not value.isascii()
                    for value in pair) for pair in replacements)):
            raise ValueError("CAT emission invalid bounded template plan")
        # Bounded physical read, universal-newline copy, decoded ASCII body,
        # and sliced spans are simultaneous scratch, not retained HLSL.
        with self._live(5 * (raw_limit + 1) + 4096):
            with path.open("rb") as stream:
                raw = stream.read(raw_limit + 1)
            if len(raw) > raw_limit or not raw.isascii():
                raise ValueError("CAT emission bounded compositor template")
            source = raw.replace(b"\r\n", b"\n").replace(b"\r", b"\n").decode("ascii")
            spans = []
            size = len(source)
            for anchor, value in replacements:
                i = source.find(anchor)
                if i < 0 or source.find(anchor, i + len(anchor)) != -1:
                    raise ValueError("CAT emission compositor anchor changed")
                spans.append((i, i + len(anchor), value))
                size += len(value) - len(anchor)
            spans.sort()
            if any(a[1] > b[0] for a, b in zip(spans, spans[1:])):
                raise ValueError("CAT emission compositor anchors overlap")

            def build():
                pos = 0
                pieces = []
                for start, end, value in spans:
                    pieces.extend((source[pos:start], value))
                    pos = end
                pieces.append(source[pos:])
                return "".join(pieces)

            return self._commit_ascii(size, maximum, build)

    def _checked_pieces(self, *, role_maximum, scratch, pieces):
        """One already-certified role; reserve all formatting before calling it."""
        with self._live(scratch):
            staged = pieces()
            size = 0
            for part in staged:
                if type(part) is not str or not part.isascii():
                    raise ValueError("CAT emission expected ASCII image fragment")
                size += len(part)
                if size > role_maximum:
                    raise ValueError("CAT emission image exceeds finite prior role charge")
            return self._commit_ascii(size, role_maximum, lambda: "".join(staged))
