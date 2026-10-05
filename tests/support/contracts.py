"""Validation Contract documents built from a header and the Rules to declare."""

from __future__ import annotations


def rule(
    rule_id: str,
    rule_type: str,
    config: str,
    *,
    severity: str = "error",
    suggested_action: str = "Correct the Dataset.",
) -> str:
    """One Rule declaration; every value is YAML source text, so tests can declare bad ones."""

    return (
        f"  - rule_id: {rule_id}\n"
        f"    type: {rule_type}\n"
        f"    severity: {severity}\n"
        f"    suggested_action: {suggested_action}\n"
        f"    config: {config}\n"
    )


def contract(
    *rules: str,
    schema_version: str | int = 1,
    contract_id: str = "phase01-reference",
    contract_version: str = "1.0.0",
    expected_crs: str = "EPSG:2180",
    boundary: str | None = None,
) -> bytes:
    """A Validation Contract document; header values and the Boundary are YAML source text."""

    header = (
        f"schema_version: {schema_version}\n"
        f"contract_id: {contract_id}\n"
        f"contract_version: {contract_version}\n"
        f"expected_crs: {expected_crs}\n"
    )
    if boundary is not None:
        header += f"boundary: {boundary}\n"
    body = "rules:\n" + "".join(rules) if rules else "rules: []\n"
    return (header + body).encode()
