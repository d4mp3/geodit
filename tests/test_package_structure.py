from __future__ import annotations

import ast
from importlib import import_module
from pathlib import Path

import geolint_core

_PACKAGE = Path(geolint_core.__file__).parent
_ROOT = _PACKAGE / "__init__.py"

_PUBLIC_TYPES = {
    "ArtifactGenerationError",
    "CancellationToken",
    "CommitState",
    "ContractValidationError",
    "DatasetTarget",
    "ExecutionControl",
    "ExecutionProfile",
    "FeatureTarget",
    "FieldTarget",
    "Finding",
    "FindingTarget",
    "InvalidValidationRequestError",
    "LayerTarget",
    "Point",
    "PublicationPlan",
    "ResourceBudget",
    "ResultProvenance",
    "ResultSummary",
    "RuleOutcome",
    "RuleOutcomeStatus",
    "Severity",
    "SourceType",
    "TechnicalFailure",
    "TechnicalFailureCategory",
    "ValidationContract",
    "ValidationResult",
    "Verdict",
}
_ORCHESTRATION = {
    "load_validation_contract",
    "plan_publication",
    "publish_validation_result",
    "serialize_validation_result_json",
    "validate_delivery_package",
}


def test_the_package_root_re_exports_public_types_and_defines_only_orchestration() -> None:
    assert set(geolint_core.__all__) == _PUBLIC_TYPES | _ORCHESTRATION | {"__version__"}
    for name in _PUBLIC_TYPES:
        public_type = getattr(geolint_core, name)
        home = public_type.__module__
        assert home.startswith("geolint_core._"), name
        assert getattr(import_module(home), name) is public_type, name
    for name in _ORCHESTRATION:
        assert getattr(geolint_core, name).__module__ == "geolint_core", name


def test_no_internal_module_imports_from_the_package_root() -> None:
    offenders = [
        f"{path.relative_to(_PACKAGE)}:{node.lineno}"
        for path in sorted(_PACKAGE.rglob("*.py"))
        if path != _ROOT
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.Import | ast.ImportFrom)
        and "geolint_core" in _imported_modules(node, path)
    ]

    assert offenders == []


def test_only_dataset_artifact_adapters_import_pyogrio_errors() -> None:
    adapters = _PACKAGE / "_dataset_artifact"
    offenders = [
        f"{path.relative_to(_PACKAGE)}:{node.lineno}"
        for path in sorted(_PACKAGE.rglob("*.py"))
        if not path.is_relative_to(adapters)
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.Import | ast.ImportFrom)
        and "pyogrio.errors" in _imported_modules(node, path)
    ]

    assert offenders == []


def test_the_package_root_has_no_type_checking_only_imports() -> None:
    tree = ast.parse(_ROOT.read_text(encoding="utf-8"))
    guarded = [
        node.lineno
        for block in ast.walk(tree)
        if isinstance(block, ast.If) and _is_type_checking(block.test)
        for node in ast.walk(block)
        if isinstance(node, ast.Import | ast.ImportFrom)
    ]

    assert guarded == []


def _imported_modules(node: ast.Import | ast.ImportFrom, path: Path) -> set[str]:
    if isinstance(node, ast.Import):
        return {alias.name for alias in node.names}
    if node.level == 0:
        return {node.module or ""}
    package = ("geolint_core", *path.relative_to(_PACKAGE).parent.parts)
    base = ".".join(package[: len(package) - node.level + 1])
    return {f"{base}.{node.module}" if node.module else base}


def _is_type_checking(test: ast.expr) -> bool:
    if isinstance(test, ast.Name):
        return test.id == "TYPE_CHECKING"
    return isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"
