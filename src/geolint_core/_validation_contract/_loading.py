from __future__ import annotations

from hashlib import sha256
from typing import cast

from geolint_core._diagnostics import _Diagnostic, _raise_contract_error
from geolint_core._rule_types import REGISTRY
from geolint_core._untrusted_yaml import _YamlRejection, read_untrusted_yaml
from geolint_core._validation_contract import ValidationContract
from geolint_core._validation_contract._needs import _ContractNeed
from geolint_core._validation_contract._plan import compile_rule_plan
from geolint_core._validation_contract._schema import display_path, read_contract


def check_validation_contract(source: bytes) -> ValidationContract:
    """Decide every Contract Validation Failure of the source, or return the checked contract.

    Structural diagnostics stop loading; schema, configuration and need diagnostics are
    reported together; plan diagnostics are reported only once those passed.
    """

    document = read_untrusted_yaml(source)
    structural = [
        _Diagnostic(
            diagnostic.code, display_path(diagnostic.path, document.text.at), diagnostic.message
        )
        for diagnostic in document.diagnostics
    ]
    if isinstance(document, _YamlRejection):
        _raise_contract_error(structural)
    contract, diagnostics = read_contract(document.data)
    diagnostics = [*structural, *diagnostics, *_unmet_needs(document.data)]
    if diagnostics or contract is None:
        _raise_contract_error(diagnostics)
    return ValidationContract(
        contract, compile_rule_plan(contract), f"sha256:{sha256(source).hexdigest()}"
    )


def _unmet_needs(document: object) -> list[_Diagnostic]:
    if not isinstance(document, dict):
        return []
    root = cast(dict[object, object], document)
    rules = root.get("rules")
    if not isinstance(rules, list):
        return []
    # A Rule's raw type triggers its needs even when the rest of its declaration is invalid.
    needs = dict.fromkeys(
        need
        for rule in cast(list[object], rules)
        if isinstance(rule, dict)
        and isinstance(rule_type := rule.get("type"), str)
        and rule_type in REGISTRY
        for need in REGISTRY[rule_type].needs
    )
    return [_unmet(need) for need in needs if not need.is_met(root)]


def _unmet(need: _ContractNeed) -> _Diagnostic:
    return _Diagnostic(need.unmet.code, need.path, need.unmet.message)
