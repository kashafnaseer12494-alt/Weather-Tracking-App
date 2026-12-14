"""Decoder for Google/OSRM "encoded polyline" strings (OSRM geometries=polyline6 uses precision 6)."""


def decode(encoded, precision=6):
    """Return a list of (lat, lon) tuples. Raises ValueError for empty, truncated or invalid input."""
    if not isinstance(encoded, str) or not encoded:
        raise ValueError("empty polyline")
    factor = 10 ** precision
    coords, index, lat, lon = [], 0, 0, 0
    n = len(encoded)
    while index < n:
        for axis in (0, 1):
            shift = result = 0
            while True:
                if index >= n:
                    raise ValueError("truncated polyline")
                b = ord(encoded[index]) - 63
                index += 1
                if b < 0 or b > 63:
                    raise ValueError("invalid polyline character")
                result |= (b & 0x1F) << shift
                shift += 5
                if b < 0x20:
                    break
                if shift > 60:
                    raise ValueError("polyline value too large")
            delta = ~(result >> 1) if result & 1 else result >> 1
            if axis == 0:
                lat += delta
            else:
                lon += delta
        coords.append((lat / factor, lon / factor))
    return coords
