from __future__ import annotations

from collections.abc import Mapping

import pytest

from conformance_surfaces import validate_through_core_and_cli
from geolint_core import ContractValidationError, ExecutionControl, ResourceBudget, TechnicalFailure
from stress_cases import contract, required, rule

SAFEGUARDS = {
    "source_too_large": 1_048_576,
    "too_many_nodes": 20_000,
    "container_depth_exceeded": 32,
    "scalar_too_large": 524_288,
    "mapping_key_too_large": 256,
    "too_many_rules": 256,
    "boundary_too_large": 10_000,
    "text_too_large": 4_096,
    "identifier_too_large": 128,
}


def generated_contract(safeguard: str, quantity: int) -> bytes:
    base = contract(required("lines"))
    if safeguard == "source_too_large":
        return base + b"\n# " + b"a" * (quantity - len(base) - 3)
    if safeguard == "too_many_nodes":
        return ("[" + ",".join(["x"] * (quantity - 1)) + "]").encode()
    if safeguard == "container_depth_exceeded":
        return ("[" * (quantity - 1) + "x" + "]" * (quantity - 1)).encode()
    if safeguard == "scalar_too_large":
        return base + b"extra: " + b"a" * quantity + b"\n"
    if safeguard == "mapping_key_too_large":
        return base + b"a" * quantity + b": value\n"
    if safeguard == "too_many_rules":
        return contract(
            "".join(
                rule(f"r_{i}", "required_layers", f"layers: [layer_{i}]") for i in range(quantity)
            )
        )
    if safeguard == "boundary_too_large":
        # Two parallel chains and closure give an independently counted valid ring.
        lower = (quantity - 1) // 2
        upper = quantity - lower - 1
        points = [f"{i} 0" for i in range(lower)]
        points += [f"{i} 1" for i in range(upper - 1, -1, -1)]
        points.append("0 0")
        assert len(points) == quantity
        return base + ("boundary:\n  wkt: POLYGON ((" + ",".join(points) + "))\n").encode()
    if safeguard == "text_too_large":
        return base.replace(b"Correct the delivery.", b"a" * quantity)
    if safeguard == "identifier_too_large":
        return base.replace(b"scheduled-stress", b"a" * quantity)
    raise ValueError(safeguard)


@pytest.mark.parametrize("safeguard", SAFEGUARDS)
@pytest.mark.parametrize("offset", [-1, 0, 1], ids=["below", "at", "above"])
def test_generated_contract_safeguard_through_public_core_and_cli(
    safeguard: str,
    offset: int,
) -> None:
    source = generated_contract(safeguard, SAFEGUARDS[safeguard] + offset)
    try:
        validate_through_core_and_cli(
            b"unsupported package",
            source,
            resource_budget=ResourceBudget.phase01_local_v1(),
            execution_control=ExecutionControl(600),
        )
    except ContractValidationError as error:
        diagnostics = error.details["diagnostics"]
        assert isinstance(diagnostics, tuple)
        codes = {item["code"] for item in diagnostics if isinstance(item, Mapping)}
        assert (safeguard in codes) == (offset == 1)
        if safeguard not in {
            "too_many_nodes",
            "container_depth_exceeded",
            "scalar_too_large",
            "mapping_key_too_large",
        }:
            assert offset == 1, codes
    except TechnicalFailure as error:
        assert offset < 1
        assert error.code == "unsupported_package_format"
    else:
        raise AssertionError("Unsupported package unexpectedly completed validation")
