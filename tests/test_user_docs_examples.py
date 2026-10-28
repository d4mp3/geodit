from __future__ import annotations

import json
from pathlib import Path
from typing import NamedTuple

import pytest
from click.testing import CliRunner, Result

from geolint_cli.main import click_cli

EXAMPLES = Path(__file__).parents[1] / "user-docs" / "examples"
SAMPLE_DATASET_ARTIFACTS = ("lines-and-points.gpkg", "lines-and-points.zip")


class DocumentedOutcome(NamedTuple):
    verdict: str
    exit_code: int
    finding_count: int


# The user docs promise each outcome for the sample Dataset in either format.
DOCUMENTED_OUTCOMES = {
    "lines-and-points.yml": DocumentedOutcome("pass", 0, 0),
    "lines-and-points-strict.yml": DocumentedOutcome("fail", 1, 4),
    "minimal.yml": DocumentedOutcome("pass", 0, 0),
    "boundary.yml": DocumentedOutcome("fail", 1, 1),
    "crs.yml": DocumentedOutcome("pass", 0, 0),
}
REJECTED_CONTRACTS = ("missing-prerequisite.yml",)


def _validate(contract: str, dataset_artifact: str) -> Result:
    return CliRunner().invoke(
        click_cli,
        ["validate", str(EXAMPLES / dataset_artifact), "--contract", str(EXAMPLES / contract)],
    )


def test_every_example_contract_has_a_documented_outcome() -> None:
    contracts = {path.name for path in EXAMPLES.glob("*.yml")}

    assert contracts == {*DOCUMENTED_OUTCOMES, *REJECTED_CONTRACTS}


@pytest.mark.parametrize("dataset_artifact", SAMPLE_DATASET_ARTIFACTS)
@pytest.mark.parametrize("contract", sorted(DOCUMENTED_OUTCOMES))
def test_example_contract_gives_the_documented_outcome(
    contract: str, dataset_artifact: str
) -> None:
    result = _validate(contract, dataset_artifact)

    document = json.loads(result.stdout)
    assert (
        DocumentedOutcome(document["verdict"], result.exit_code, len(document["findings"]))
        == DOCUMENTED_OUTCOMES[contract]
    )


@pytest.mark.parametrize("contract", REJECTED_CONTRACTS)
def test_rejected_example_contract_is_a_contract_validation_failure(contract: str) -> None:
    result = _validate(contract, SAMPLE_DATASET_ARTIFACTS[0])

    assert result.exit_code == 3
    assert result.stdout == ""
