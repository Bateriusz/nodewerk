"""Source-free storage and presentation aperture for retained draw tables v9."""

from dataclasses import dataclass
from math import gcd


@dataclass(frozen=True)
class Aperture:
    storage: tuple
    present: tuple
    aspect: tuple

    def __post_init__(self):
        if (len(self.storage) != 2 or any(type(n) is not int or not 2 <= n <= 1024 or n & (n - 1)
                                          for n in self.storage)
                or self.storage[0] * self.storage[1] > 524288):
            raise ValueError('RDL9 invalid source storage extent')
        if len(self.present) != 2 or any(type(n) is not int or not 2 <= n <= 8192 for n in self.present):
            raise ValueError('RDL9 invalid present extent')
        if (len(self.aspect) != 2 or any(type(n) is not int or not 1 <= n <= 65535 for n in self.aspect)
                or gcd(*self.aspect) != 1 or min(self.destination[2:]) < 1):
            raise ValueError('RDL9 invalid presentation aspect or empty aperture')

    @property
    def destination(self):
        width, height = self.present
        a, b = self.aspect
        fitted_width, fitted_height = min(width, height * a // b), min(height, width * b // a)
        return (width - fitted_width) // 2, (height - fitted_height) // 2, fitted_width, fitted_height

    @property
    def viewport(self):
        return 0, 0, *(min(fitted, storage) for fitted, storage in zip(self.destination[2:], self.storage, strict=True))

    def header_words(self):
        return *self.storage, *self.present, *self.aspect, 0, 0
