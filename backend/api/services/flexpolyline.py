"""HERE "flexible polyline" decoder (and an encoder used by the tests).

Format (https://github.com/heremaps/flexible-polyline): a string of 6-bit characters. The first value is the format
version (1), the second is a header (bits 0-3 precision, bits 4-6 third-dimension type, bits 7-10 third-dimension
precision). After that come delta-encoded, sign-folded numbers: lat, lon (and optionally a third value) per point.
"""
_CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
_DECODE = {c: i for i, c in enumerate(_CHARS)}


def _values(text):
    result = shift = 0
    for ch in text:
        try:
            v = _DECODE[ch]
        except KeyError as exc:
            raise ValueError("bad character in polyline") from exc
        result |= (v & 0x1F) << shift
        if v & 0x20:
            shift += 5
        else:
            yield result
            result = shift = 0
    if shift:
        raise ValueError("truncated polyline")


def decode(text):
    """Return a list of (lat, lon) tuples."""
    vals = _values(text)
    try:
        version, header = next(vals), next(vals)
    except StopIteration as exc:
        raise ValueError("empty polyline") from exc
    if version != 1:
        raise ValueError("unsupported polyline version")
    precision = header & 15
    dims = 3 if (header >> 4) & 7 else 2
    factor = 10 ** precision
    last = [0] * dims
    points, idx = [], 0
    for v in vals:
        delta = ~(v >> 1) if v & 1 else v >> 1
        last[idx] += delta
        idx += 1
        if idx == dims:
            points.append((last[0] / factor, last[1] / factor))
            idx = 0
    if idx:
        raise ValueError("truncated polyline")
    return points


def _put(n, out):
    while n >= 0x20:
        out.append(_CHARS[(n & 0x1F) | 0x20])
        n >>= 5
    out.append(_CHARS[n])


def encode(points, precision=5):
    """Encode (lat, lon) tuples. Only needed by the tests."""
    out = []
    _put(1, out)
    _put(precision, out)
    factor = 10 ** precision
    last = [0, 0]
    for p in points:
        for i in (0, 1):
            cur = round(p[i] * factor)
            d = cur - last[i]
            last[i] = cur
            _put((d << 1) if d >= 0 else ((~d) << 1) | 1, out)
    return "".join(out)
