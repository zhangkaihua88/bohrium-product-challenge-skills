"""Numerical Student t probabilities and two-sided 95% critical values."""
from functools import lru_cache
import math
from statistics import NormalDist


def _nonzero(value):
    return value if abs(value) > 1e-300 else math.copysign(1e-300, value)


def _beta_fraction(a, b, x):
    """Continued fraction for the regularized incomplete beta function."""
    c = 1.0
    d = 1.0 / _nonzero(1.0 - (a + b) * x / (a + 1.0))
    value = d
    for m in range(1, 257):
        twice = 2 * m
        even = m * (b - m) * x / ((a + twice - 1) * (a + twice))
        d = 1.0 / _nonzero(1 + even * d)
        c = _nonzero(1 + even / c)
        value *= d * c
        odd = -(a + m) * (a + b + m) * x / ((a + twice) * (a + twice + 1))
        d = 1.0 / _nonzero(1 + odd * d)
        c = _nonzero(1 + odd / c)
        change = d * c
        value *= change
        if abs(change - 1.0) < 3e-14:
            return value
    raise ArithmeticError("Incomplete beta calculation did not converge")


def _regularized_beta(x, a, b):
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    factor = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
                      + a * math.log(x) + b * math.log1p(-x))
    if x <= (a + 1) / (a + b + 2):
        return factor * _beta_fraction(a, b, x) / a
    return 1 - factor * _beta_fraction(b, a, 1 - x) / b


def two_sided_t_probability(statistic, degrees):
    if degrees < 1 or not math.isfinite(degrees) or math.isnan(statistic):
        raise ValueError("Student t requires positive degrees of freedom and a real statistic")
    if degrees >= 1e7:
        return math.erfc(abs(statistic) / math.sqrt(2))
    return _regularized_beta(degrees / (degrees + statistic * statistic), degrees / 2, 0.5)


@lru_cache(maxsize=128)
def critical_t95(degrees):
    if degrees < 1:
        raise ValueError("At least two statistical units are required for a t interval")
    if degrees >= 10000:
        z = NormalDist().inv_cdf(0.975)
        return z + (z**3 + z) / (4 * degrees) + (5 * z**5 + 16 * z**3 + 3 * z) / (96 * degrees**2)
    lo, hi = 0.0, 16.0
    for _ in range(48):
        trial = (lo + hi) / 2
        survival = 0.5 * _regularized_beta(degrees / (degrees + trial**2), degrees / 2, 0.5)
        if survival > 0.025:
            lo = trial
        else:
            hi = trial
    return (lo + hi) / 2
