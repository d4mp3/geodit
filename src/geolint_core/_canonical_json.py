from __future__ import annotations

import json
from collections.abc import Mapping
from decimal import Decimal
from math import isfinite


def canonical_json_bytes(value: object) -> bytes:
    if value is None:
        return b"null"
    if isinstance(value, bool):
        return b"true" if value else b"false"
    if isinstance(value, int):
        return str(value).encode("ascii")
    if isinstance(value, float):
        if not isfinite(value):
            raise ValueError("Canonical JSON requires finite numbers.")
        if value == 0.0:
            return b"0"
        decimal = Decimal(repr(value))
        if 1e-6 <= abs(value) < 1e21:
            fixed = format(decimal, "f")
            if "." in fixed:
                fixed = fixed.rstrip("0").rstrip(".")
            return fixed.encode("ascii")
        mantissa, exponent = format(decimal.normalize(), "e").split("e")
        return f"{mantissa}e{int(exponent):+d}".encode("ascii")
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False).encode("utf-8")
    if isinstance(value, tuple | list):
        return b"[" + b",".join(canonical_json_bytes(item) for item in value) + b"]"
    if isinstance(value, Mapping):
        if not all(isinstance(key, str) for key in value):
            raise TypeError("Canonical JSON object keys must be strings.")
        members = (
            canonical_json_bytes(key) + b":" + canonical_json_bytes(item)
            for key, item in sorted(value.items(), key=lambda pair: pair[0].encode("utf-8"))
        )
        return b"{" + b",".join(members) + b"}"
    raise TypeError("Canonical JSON value has an unsupported type.")
