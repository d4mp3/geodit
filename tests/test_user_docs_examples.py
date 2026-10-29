from __future__ import annotations

import json
from pathlib import Path
from typing import NamedTuple

import pytest
from click.testing import CliRunner, Result

from geolint_cli.main import click_cli
from geolint_core._rule_types import REGISTRY

REPOSITORY = Path(__file__).parents[1]
USER_DOCS = REPOSITORY / "user-docs"
EXAMPLES = USER_DOCS / "examples"
RULE_TYPE_EXAMPLES = EXAMPLES / "rule-types"
RULE_TYPE_PAGES = USER_DOCS / "rule-types"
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
    "rule-types/required_layers.yml": DocumentedOutcome("fail", 1, 1),
    "rule-types/required_columns.yml": DocumentedOutcome("fail", 1, 1),
    "rule-types/field_types.yml": DocumentedOutcome("fail", 1, 1),
    "rule-types/unique_values.yml": DocumentedOutcome("pass", 0, 0),
    "rule-types/crs_present.yml": DocumentedOutcome("pass", 0, 0),
    "rule-types/crs_matches.yml": DocumentedOutcome("fail", 1, 1),
    "rule-types/geometry_not_empty.yml": DocumentedOutcome("pass", 0, 0),
    "rule-types/geometry_valid.yml": DocumentedOutcome("pass", 0, 0),
    "rule-types/coordinate_range.yml": DocumentedOutcome("fail", 1, 1),
    "rule-types/within_boundary.yml": DocumentedOutcome("fail", 1, 1),
    "rule-types/endpoint_near_feature.yml": DocumentedOutcome("fail", 1, 4),
}
REJECTED_CONTRACTS = ("missing-prerequisite.yml",)


def _validate(contract: str, dataset_artifact: str) -> Result:
    return CliRunner().invoke(
        click_cli,
        ["validate", str(EXAMPLES / dataset_artifact), "--contract", str(EXAMPLES / contract)],
    )


def test_every_example_contract_has_a_documented_outcome() -> None:
    contracts = {path.relative_to(EXAMPLES).as_posix() for path in EXAMPLES.rglob("*.yml")}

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


# A Rule Type page shows only the first Finding of its example; the documented outcome
# already pins how many there are.
@pytest.mark.parametrize("dataset_artifact", SAMPLE_DATASET_ARTIFACTS)
@pytest.mark.parametrize(
    "documented_finding", sorted(path.name for path in RULE_TYPE_EXAMPLES.glob("*.finding.json"))
)
def test_example_contract_emits_the_documented_finding_first(
    documented_finding: str, dataset_artifact: str
) -> None:
    example = RULE_TYPE_EXAMPLES / f"{documented_finding.removesuffix('.finding.json')}.yml"

    result = _validate(example.relative_to(EXAMPLES).as_posix(), dataset_artifact)

    assert json.loads(result.stdout)["findings"][0] == json.loads(
        (RULE_TYPE_EXAMPLES / documented_finding).read_text()
    )


@pytest.mark.parametrize("contract", REJECTED_CONTRACTS)
def test_rejected_example_contract_is_a_contract_validation_failure(contract: str) -> None:
    result = _validate(contract, SAMPLE_DATASET_ARTIFACTS[0])

    assert result.exit_code == 3
    assert result.stdout == ""


@pytest.mark.parametrize("rule_type", sorted(REGISTRY))
def test_every_built_in_rule_type_has_a_page_embedding_its_example(rule_type: str) -> None:
    page = RULE_TYPE_PAGES / f"{rule_type}.md"
    example = RULE_TYPE_EXAMPLES / f"{rule_type}.yml"

    assert f"type: {rule_type}\n" in example.read_text()
    assert f'--8<-- "{example.relative_to(REPOSITORY).as_posix()}"' in page.read_text()
