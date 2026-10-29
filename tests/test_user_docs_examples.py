from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import sys
from collections.abc import Callable
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
from typing import Any, NamedTuple

import click
import pytest
import yaml
from click.testing import CliRunner, Result

from geolint_cli._execution_profile import effective_execution_profile
from geolint_cli._outcomes import ExitCode
from geolint_cli.main import click_cli
from geolint_core import ExecutionProfile, TechnicalFailureCategory
from geolint_core._rule_types import REGISTRY

REPOSITORY = Path(__file__).parents[1]
USER_DOCS = REPOSITORY / "user-docs"
EXAMPLES = USER_DOCS / "examples"
RULE_TYPE_EXAMPLES = EXAMPLES / "rule-types"
RULE_TYPE_PAGES = USER_DOCS / "rule-types"
CLI_REFERENCE = USER_DOCS / "cli-reference" / "index.md"
UNDERSTANDING_RESULTS = USER_DOCS / "understanding-results" / "index.md"
EXECUTION_LIMITS = USER_DOCS / "execution-limits" / "index.md"
EXAMPLE_EXECUTION_PROFILE = EXAMPLES / "execution-profile.json"
CONCEPTS = USER_DOCS / "concepts" / "index.md"
TROUBLESHOOTING = USER_DOCS / "troubleshooting" / "index.md"
CI_WORKFLOW = EXAMPLES / "github-actions" / "validate-dataset.yml"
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
    "not-evaluated.yml": DocumentedOutcome("fail", 1, 1),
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
# The CLI neither reads a Live Dataset nor records a Run Record, so its users never meet them.
CONCEPTS_LEFT_OUT = {"Live Dataset", "Run Record"}


def _table_rows(page: Path, heading: str) -> list[list[str]]:
    """Table body cells under a heading; a page's tables never contain escaped pipes."""

    lines = page.read_text().splitlines()
    rows = []
    for line in lines[lines.index(heading) + 1 :]:
        if line.startswith("#"):
            break
        if line.startswith("|") and not line.startswith("| ---"):
            rows.append([cell.strip().strip("`") for cell in line.strip("|").split("|")])
    return rows[1:]


def _documented_names(page: Path, heading: str) -> set[str]:
    return {row[0] for row in _table_rows(page, heading)}


def _validate(contract: str, dataset_artifact: str) -> Result:
    return CliRunner().invoke(
        click_cli,
        ["validate", str(EXAMPLES / dataset_artifact), "--contract", str(EXAMPLES / contract)],
    )


def test_every_example_contract_has_a_documented_outcome() -> None:
    contracts = {
        path.relative_to(EXAMPLES).as_posix()
        for path in EXAMPLES.rglob("*.yml")
        if path != CI_WORKFLOW
    }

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


# The CLI reference is generated from Click, so an option without help text has no description.
@pytest.mark.parametrize(
    "option",
    [param for param in click_cli.commands["validate"].params if isinstance(param, click.Option)],
    ids=lambda option: option.opts[0],
)
def test_every_validate_option_documents_itself(option: click.Option) -> None:
    assert option.help


def test_cli_reference_is_generated_from_the_click_commands() -> None:
    # The group would render `validate` twice, once for its `v` alias.
    directive = "::: mkdocs-click\n    :module: geolint_cli.main\n    :command: click_validate\n"

    assert "- mkdocs-click\n" in (REPOSITORY / "mkdocs.yml").read_text()
    assert directive in CLI_REFERENCE.read_text()


def test_every_exit_code_is_documented() -> None:
    assert _documented_names(UNDERSTANDING_RESULTS, "## Exit codes") == {
        str(int(code)) for code in ExitCode
    }


class PublishedOutputs(NamedTuple):
    canonical_json: dict[str, Any]
    findings_geopackage: Path


@pytest.fixture(scope="module")
def failing_first_validation(tmp_path_factory: pytest.TempPathFactory) -> PublishedOutputs:

    directory = tmp_path_factory.mktemp("published")
    result = CliRunner().invoke(
        click_cli,
        [
            "validate",
            str(EXAMPLES / SAMPLE_DATASET_ARTIFACTS[0]),
            "--contract",
            str(EXAMPLES / "lines-and-points-strict.yml"),
            "--json",
            str(directory / "result.json"),
            "--findings",
            str(directory / "findings.gpkg"),
        ],
    )
    assert result.exit_code == 1
    return PublishedOutputs(
        json.loads((directory / "result.json").read_text()), directory / "findings.gpkg"
    )


@pytest.fixture(scope="module")
def unsupported_format_diagnostic(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    dataset_artifact = tmp_path_factory.mktemp("unsupported") / "not-a-dataset.gpkg"
    dataset_artifact.write_bytes(b"not a dataset")
    result = CliRunner().invoke(
        click_cli,
        [
            "validate",
            str(dataset_artifact),
            "--contract",
            str(EXAMPLES / "lines-and-points.yml"),
            "--error-format",
            "json",
        ],
    )
    assert result.exit_code == 4
    diagnostic: dict[str, Any] = json.loads(result.stderr)
    return diagnostic


@pytest.mark.parametrize(
    ("heading", "section"),
    [
        ("### Result fields", lambda document: document),
        ("### Finding fields", lambda document: document["findings"][0]),
        ("### Rule Outcome fields", lambda document: document["rule_outcomes"][0]),
        ("### Summary fields", lambda document: document["summary"]),
        ("### Provenance fields", lambda document: document["provenance"]),
    ],
)
def test_documented_canonical_json_fields_match_the_result(
    failing_first_validation: PublishedOutputs,
    heading: str,
    section: Callable[[dict[str, Any]], dict[str, Any]],
) -> None:
    assert _documented_names(UNDERSTANDING_RESULTS, heading) == set(
        section(failing_first_validation.canonical_json)
    )


@pytest.mark.parametrize("table", ["findings", "validation_result"])
def test_documented_findings_geopackage_columns_match_the_artifact(
    failing_first_validation: PublishedOutputs, table: str
) -> None:
    with closing(sqlite3.connect(failing_first_validation.findings_geopackage)) as database:
        columns = {row[1] for row in database.execute(f"PRAGMA table_info({table})")}

    assert _documented_names(UNDERSTANDING_RESULTS, f"### `{table}` table") == columns


def test_documented_diagnostic_fields_match_a_technical_failure_diagnostic(
    unsupported_format_diagnostic: dict[str, Any],
) -> None:
    assert _documented_names(UNDERSTANDING_RESULTS, "### Diagnostic fields") == set(
        unsupported_format_diagnostic
    )


def test_every_technical_failure_category_is_documented() -> None:
    assert _documented_names(UNDERSTANDING_RESULTS, "### Technical Failure categories") == {
        category.value for category in TechnicalFailureCategory
    }


def test_documented_schema_versions_match_the_published_outputs(
    failing_first_validation: PublishedOutputs,
    unsupported_format_diagnostic: dict[str, Any],
) -> None:
    with closing(sqlite3.connect(failing_first_validation.findings_geopackage)) as database:
        (artifact_schema_version,) = database.execute(
            "SELECT artifact_schema_version FROM validation_result"
        ).fetchone()

    assert {
        field: int(version)
        for _, field, version in _table_rows(UNDERSTANDING_RESULTS, "## Schema versions")
    } == {
        "result_schema_version": failing_first_validation.canonical_json["result_schema_version"],
        "artifact_schema_version": artifact_schema_version,
        "cli_error_schema_version": unsupported_format_diagnostic["cli_error_schema_version"],
    }


def test_example_execution_profile_is_the_default_profile() -> None:
    assert effective_execution_profile(EXAMPLE_EXECUTION_PROFILE, [], None) == (
        ExecutionProfile.default()
    )


def test_every_execution_limit_is_documented() -> None:
    assert _documented_names(EXECUTION_LIMITS, "## Limits") == {
        *asdict(ExecutionProfile.default().resource_budget),
        "max_elapsed_seconds",
    }


@pytest.mark.parametrize(
    ("contract", "exit_code"),
    [
        ("lines-and-points.yml", ExitCode.PASS),
        ("lines-and-points-strict.yml", ExitCode.FAIL),
        ("missing-prerequisite.yml", ExitCode.CONTRACT_FAILURE),
    ],
)
def test_ci_example_fails_the_job_unless_the_verdict_is_pass(
    contract: str, exit_code: ExitCode, tmp_path: Path
) -> None:
    job = yaml.safe_load(CI_WORKFLOW.read_text())["jobs"]["validate"]
    (step,) = [step for step in job["steps"] if step.get("name") == "Validate the Dataset"]

    # The step runs the installed console script from a shell, which Click's test runner
    # cannot do; `bash -e` is GitHub's default shell, so a failing command ends the step.
    result = subprocess.run(
        ["bash", "-e", "-c", step["run"]],
        cwd=tmp_path,
        env=os.environ
        | job["env"]
        | {
            "PATH": f"{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}",
            "DATASET_ARTIFACT": str(EXAMPLES / SAMPLE_DATASET_ARTIFACTS[0]),
            "VALIDATION_CONTRACT": str(EXAMPLES / contract),
        },
        capture_output=True,
        check=False,
        text=True,
    )

    assert result.returncode == exit_code
    assert ("::error::" in result.stdout) is (exit_code is not ExitCode.PASS)


def test_troubleshooting_covers_every_documented_diagnostic_kind() -> None:
    assert _documented_names(TROUBLESHOOTING, "## Find your error") == _documented_names(
        UNDERSTANDING_RESULTS, "### Diagnostic kinds"
    )


def test_concepts_define_the_glossary_terms_verbatim() -> None:
    glossary = re.findall(r"^\*\*(.+)\*\*:$", (REPOSITORY / "CONTEXT.md").read_text(), re.M)

    assert set(re.findall(r"^### (.+)$", CONCEPTS.read_text(), re.M)) == (
        set(glossary) - CONCEPTS_LEFT_OUT
    )
