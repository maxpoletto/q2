"""Lossless base-ten encodings for Q2's SQLite INTEGER fields."""

from decimal import Decimal, InvalidOperation


def coefficient(value):
    """Return the shortest integer coefficient and scale, preserving nulls."""
    if value is None:
        return None, None
    if isinstance(value, (float, bool)):
        raise ValueError("Use a decimal string, Decimal or integer")
    try:
        amount = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError("Invalid decimal") from exc
    if not amount.is_finite():
        raise ValueError("Expected a finite decimal")
    if not amount:
        return 0, 0
    sign, digits, exponent = amount.as_tuple()
    while exponent < 0 and digits[-1] == 0:
        digits = digits[:-1]
        exponent += 1
    if exponent < -18 or len(digits) + max(exponent, 0) > 19:
        raise ValueError("Decimal outside Q2 precision")
    number = int(''.join(map(str, digits))) * 10 ** max(exponent, 0)
    return _checked(-number if sign else number), max(0, -exponent)


def _checked(number):
    if not -(1 << 63) <= number < 1 << 63:
        raise ValueError("Integer outside SQLite range")
    return number


def encode(value, scale):
    number, required = coefficient(value)
    if number is None:
        return None
    if not required <= scale <= 18:
        raise ValueError("Cannot encode without rounding")
    return _checked(number * 10 ** (scale - required))


def display(number, scale):
    if number is None:
        return None
    digits = str(abs(number)).zfill(scale + 1)
    if scale:
        digits = (digits[:-scale] + '.' + digits[-scale:]).rstrip('0').rstrip('.')
    return ('-' if number < 0 else '') + digits


def decimal(number):
    """Display an exact ratio to 18 places. Never feed this back into a total."""
    return display(round(number * 10**18),18)
