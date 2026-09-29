from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from math import isfinite
from re import fullmatch
from types import MappingProxyType
from typing import cast

import yaml
from pyproj import CRS
from pyproj.exceptions import CRSError
from shapely import get_coordinates, wkt
from shapely.errors import ShapelyError
from shapely.geometry import GeometryCollection, MultiPolygon, Polygon, box
from shapely.geometry.base import BaseGeometry
from yaml.events import AliasEvent, CollectionEndEvent, CollectionStartEvent, NodeEvent
from yaml.nodes import MappingNode, Node, ScalarNode, SequenceNode

from geolint_core import ContractValidationError, Severity

# Explicit defensive limits guarding against memory exhaustion and ReDoS from untrusted contracts.
SOURCE_BYTE_LIMIT = 1_048_576
NODE_LIMIT = 20_000
DEPTH_LIMIT = 32
SCALAR_BYTE_LIMIT = 524_288
MAPPING_KEY_BYTE_LIMIT = 256
RULE_LIMIT = 256
BOUNDARY_WKT_COORDINATE_LIMIT = 10_000
TEXT_BYTE_LIMIT = 4_096
IDENTIFIER_BYTE_LIMIT = 128

ROOT_FIELDS = {
    "schema_version",
    "contract_id",
    "contract_version",
    "expected_crs",
    "boundary",
    "rules",
}
REQUIRED_ROOT_FIELDS = {
    "schema_version",
    "contract_id",
    "contract_version",
    "expected_crs",
    "rules",
}
RULE_FIELDS = {"rule_id", "type", "severity", "suggested_action", "config"}
REQUIRED_RULE_FIELDS = {"rule_id", "type", "severity", "suggested_action", "config"}
RULE_TYPES = {
    "required_layers",
    "required_columns",
    "field_types",
    "unique_values",
    "crs_present",
    "crs_matches",
    "geometry_not_empty",
    "geometry_valid",
    "coordinate_range",
    "within_boundary",
    "endpoint_near_feature",
}
SEVERITIES = {"info", "warning", "error", "critical"}
ALLOWED_NODE_TAGS = {
    "tag:yaml.org,2002:map",
    "tag:yaml.org,2002:seq",
    "tag:yaml.org,2002:str",
    "tag:yaml.org,2002:int",
    "tag:yaml.org,2002:float",
    "tag:yaml.org,2002:null",
}


@dataclass(frozen=True)
class _Diagnostic:
    code: str
    path: str
    message: str

    def as_mapping(self) -> Mapping[str, object]:
        return MappingProxyType(
            {
                "code": self.code,
                "path": self.path,
                "message": self.message,
            }
        )


@dataclass(frozen=True)
class _RequiredLayersRule:
    rule_id: str
    severity: Severity
    suggested_action: str
    layers: tuple[str, ...]


@dataclass(frozen=True)
class _RequiredColumnsRule:
    rule_id: str
    severity: Severity
    suggested_action: str
    layer: str
    columns: tuple[str, ...]


@dataclass(frozen=True)
class _FieldTypesRule:
    rule_id: str
    severity: Severity
    suggested_action: str
    layer: str
    field: str
    expected_type: str


@dataclass(frozen=True)
class _UniqueValuesRule:
    rule_id: str
    severity: Severity
    suggested_action: str
    layer: str
    field: str
    null_policy: str


@dataclass(frozen=True)
class _LayerRule:
    rule_id: str
    rule_type: str
    severity: Severity
    suggested_action: str
    layer: str


@dataclass(frozen=True)
class _EndpointNearFeatureRule:
    rule_id: str
    severity: Severity
    suggested_action: str
    line_layer: str
    target_layer: str
    max_distance_m: float


_RuleDeclaration = (
    _RequiredLayersRule
    | _RequiredColumnsRule
    | _FieldTypesRule
    | _UniqueValuesRule
    | _LayerRule
    | _EndpointNearFeatureRule
)


@dataclass(frozen=True)
class _Boundary:
    bbox: tuple[float, float, float, float]
    geometry: BaseGeometry


@dataclass(frozen=True)
class _ValidationContract:
    schema_version: int
    contract_id: str
    contract_version: str
    expected_crs: str
    boundary: _Boundary | None
    rules: tuple[_RuleDeclaration, ...]


def load_validation_contract(source: bytes) -> _ValidationContract:
    diagnostics: list[_Diagnostic] = []
    if len(source) > SOURCE_BYTE_LIMIT:
        diagnostics.append(
            _Diagnostic(
                "source_too_large",
                "$",
                "Validation Contract source exceeds the 1 MiB byte limit.",
            )
        )
        _raise_contract_error(diagnostics)

    try:
        text = source.decode("utf-8")
    except UnicodeDecodeError:
        diagnostics.append(
            _Diagnostic("invalid_utf8", "$", "Validation Contract source must be UTF-8.")
        )
        _raise_contract_error(diagnostics)

    diagnostics.extend(_scan_yaml_events(text))
    documents = _compose_documents(text, diagnostics)
    if len(documents) != 1:
        if len(documents) > 1:
            diagnostics.append(
                _Diagnostic(
                    "multiple_documents",
                    "$",
                    "Validation Contract source must contain exactly one YAML document.",
                )
            )
        _raise_contract_error(diagnostics)

    document = documents[0]
    diagnostics.extend(_inspect_node(document, path="$", depth=1))
    if _has_structural_diagnostics(diagnostics):
        _raise_contract_error(diagnostics)

    data = yaml.safe_load(text)
    if not isinstance(data, dict):
        diagnostics.append(
            _Diagnostic("invalid_document", "$", "Validation Contract must be a mapping.")
        )
        _raise_contract_error(diagnostics)

    document_mapping = cast(dict[object, object], data)
    diagnostics.extend(_validate_root_mapping(document_mapping))

    if diagnostics:
        _raise_contract_error(diagnostics)
    return _build_validation_contract(document_mapping)


def _build_validation_contract(document: dict[object, object]) -> _ValidationContract:
    rule_mappings = cast(list[object], document["rules"])
    rules: list[_RuleDeclaration] = []
    for rule in rule_mappings:
        rule_mapping = cast(dict[object, object], rule)
        config = cast(dict[object, object], rule_mapping["config"])
        rule_type = cast(str, rule_mapping["type"])
        rule_id = cast(str, rule_mapping["rule_id"])
        severity = Severity(cast(str, rule_mapping["severity"]))
        suggested_action = cast(str, rule_mapping["suggested_action"])
        if rule_type == "required_layers":
            layers = cast(list[str], config["layers"])
            rules.append(
                _RequiredLayersRule(
                    rule_id=rule_id,
                    severity=severity,
                    suggested_action=suggested_action,
                    layers=tuple(layers),
                )
            )
        elif rule_type == "required_columns":
            rules.append(
                _RequiredColumnsRule(
                    rule_id=rule_id,
                    severity=severity,
                    suggested_action=suggested_action,
                    layer=cast(str, config["layer"]),
                    columns=tuple(cast(list[str], config["columns"])),
                )
            )
        elif rule_type == "field_types":
            rules.append(
                _FieldTypesRule(
                    rule_id=rule_id,
                    severity=severity,
                    suggested_action=suggested_action,
                    layer=cast(str, config["layer"]),
                    field=cast(str, config["field"]),
                    expected_type=cast(str, config["expected_type"]),
                )
            )
        elif rule_type == "unique_values":
            rules.append(
                _UniqueValuesRule(
                    rule_id=rule_id,
                    severity=severity,
                    suggested_action=suggested_action,
                    layer=cast(str, config["layer"]),
                    field=cast(str, config["field"]),
                    null_policy=cast(str, config["null_policy"]),
                )
            )
        elif rule_type == "endpoint_near_feature":
            rules.append(
                _EndpointNearFeatureRule(
                    rule_id=rule_id,
                    severity=severity,
                    suggested_action=suggested_action,
                    line_layer=cast(str, config["line_layer"]),
                    target_layer=cast(str, config["target_layer"]),
                    max_distance_m=float(cast(int | float, config["max_distance_m"])),
                )
            )
        else:
            rules.append(
                _LayerRule(
                    rule_id=rule_id,
                    rule_type=rule_type,
                    severity=severity,
                    suggested_action=suggested_action,
                    layer=cast(str, config["layer"]),
                )
            )
    boundary = None
    if "boundary" in document:
        definition = cast(dict[str, object], document["boundary"])
        if "bbox" in definition:
            bbox_values = cast(list[int | float], definition["bbox"])
            bbox = tuple(float(value) for value in bbox_values)
            geometry = box(*bbox)
        else:
            geometry = wkt.loads(cast(str, definition["wkt"]))
            bbox = tuple(float(value) for value in geometry.bounds)
        boundary = _Boundary(cast(tuple[float, float, float, float], bbox), geometry)
    return _ValidationContract(
        schema_version=cast(int, document["schema_version"]),
        contract_id=cast(str, document["contract_id"]),
        contract_version=cast(str, document["contract_version"]),
        expected_crs=cast(str, document["expected_crs"]),
        boundary=boundary,
        rules=tuple(rules),
    )


def _scan_yaml_events(text: str) -> list[_Diagnostic]:
    diagnostics: list[_Diagnostic] = []
    try:
        events = list(yaml.parse(text))
    except yaml.YAMLError as error:
        return [
            _Diagnostic(
                "malformed_yaml",
                "$",
                _safe_yaml_error_message(error),
            )
        ]
    # Streaming event scan rejects anchors/aliases before full DOM construction
    # to prevent YAML quadratic expansion (billion laughs) vulnerabilities.
    for event in events:
        if isinstance(event, AliasEvent):
            diagnostics.append(
                _Diagnostic(
                    "forbidden_yaml_alias",
                    "$",
                    "Validation Contract YAML must not use aliases.",
                )
            )
        if isinstance(event, NodeEvent) and event.anchor is not None:
            diagnostics.append(
                _Diagnostic(
                    "forbidden_yaml_alias",
                    "$",
                    "Validation Contract YAML must not use anchors.",
                )
            )
        if isinstance(event, CollectionStartEvent) and event.flow_style:
            continue
        if isinstance(event, CollectionEndEvent):
            continue
    return diagnostics


def _compose_documents(text: str, diagnostics: list[_Diagnostic]) -> list[Node]:
    try:
        return [document for document in yaml.compose_all(text) if document is not None]
    except yaml.YAMLError as error:
        diagnostics.append(
            _Diagnostic(
                "malformed_yaml",
                "$",
                _safe_yaml_error_message(error),
            )
        )
        return []


def _has_structural_diagnostics(diagnostics: list[_Diagnostic]) -> bool:
    return any(
        diagnostic.code
        in {
            "forbidden_yaml_alias",
            "forbidden_yaml_tag",
            "invalid_mapping_key",
            "malformed_yaml",
            "mapping_key_too_large",
            "multiple_documents",
        }
        for diagnostic in diagnostics
    )


def _inspect_node(node: Node, *, path: str, depth: int) -> list[_Diagnostic]:
    diagnostics: list[_Diagnostic] = []
    stack: list[tuple[Node, str, int]] = [(node, path, depth)]
    visited = 0
    while stack:
        current, current_path, current_depth = stack.pop()
        visited += 1
        if visited > NODE_LIMIT:
            diagnostics.append(
                _Diagnostic("too_many_nodes", "$", "Validation Contract has too many nodes.")
            )
            return diagnostics
        if current_depth > DEPTH_LIMIT:
            diagnostics.append(
                _Diagnostic(
                    "container_depth_exceeded",
                    current_path,
                    "Validation Contract exceeds the maximum container depth.",
                )
            )
            continue
        if current.tag not in ALLOWED_NODE_TAGS:
            diagnostics.append(
                _Diagnostic(
                    "forbidden_yaml_tag",
                    current_path,
                    "Validation Contract YAML uses a forbidden tag.",
                )
            )
        if isinstance(current, ScalarNode):
            scalar_byte_count = len(current.value.encode("utf-8"))
            if scalar_byte_count > SCALAR_BYTE_LIMIT:
                diagnostics.append(
                    _Diagnostic(
                        "scalar_too_large",
                        current_path,
                        "Validation Contract scalar exceeds the byte limit.",
                    )
                )
        elif isinstance(current, SequenceNode):
            for index, child in reversed(list(enumerate(current.value))):
                stack.append((child, f"{current_path}[{index}]", current_depth + 1))
        elif isinstance(current, MappingNode):
            seen_keys: set[str] = set()
            for key_node, value_node in reversed(current.value):
                key_path = f"{current_path}.<key>"
                stack.append(
                    (
                        value_node,
                        _mapping_child_path(current_path, key_node),
                        current_depth + 1,
                    )
                )
                stack.append((key_node, key_path, current_depth + 1))
                if key_node.tag != "tag:yaml.org,2002:str":
                    diagnostics.append(
                        _Diagnostic(
                            "invalid_mapping_key",
                            key_path,
                            "Validation Contract mapping keys must be strings.",
                        )
                    )
                    continue
                key = key_node.value
                if len(key.encode("utf-8")) > MAPPING_KEY_BYTE_LIMIT:
                    diagnostics.append(
                        _Diagnostic(
                            "mapping_key_too_large",
                            key_path,
                            "Validation Contract mapping key exceeds the byte limit.",
                        )
                    )
                if key == "<<":
                    diagnostics.append(
                        _Diagnostic(
                            "forbidden_yaml_alias",
                            key_path,
                            "Validation Contract YAML must not use merge keys.",
                        )
                    )
                if key in seen_keys:
                    diagnostics.append(
                        _Diagnostic(
                            "duplicate_key",
                            _mapping_child_path(current_path, key_node),
                            "Validation Contract mappings must not contain duplicate keys.",
                        )
                    )
                seen_keys.add(key)
    return diagnostics


def _mapping_child_path(parent_path: str, key_node: Node) -> str:
    if isinstance(key_node, ScalarNode):
        return f"{parent_path}.{key_node.value}"
    return f"{parent_path}.<key>"


def _validate_root_mapping(document: dict[object, object]) -> list[_Diagnostic]:
    diagnostics: list[_Diagnostic] = []
    text_values: list[tuple[str, object]] = []
    identifier_values: list[tuple[str, object]] = []
    for key in sorted(document, key=lambda item: str(item)):
        if not isinstance(key, str):
            continue
        path = f"$.{key}"
        if key not in ROOT_FIELDS:
            diagnostics.append(
                _Diagnostic("unknown_field", path, "Validation Contract contains an unknown field.")
            )
    for field in sorted(REQUIRED_ROOT_FIELDS):
        if field not in document:
            diagnostics.append(
                _Diagnostic(
                    "missing_required_field",
                    f"$.{field}",
                    "Validation Contract is missing a required field.",
                )
            )

    schema_version = document.get("schema_version")
    if schema_version != 1:
        diagnostics.append(
            _Diagnostic(
                "unsupported_schema_version",
                "$.schema_version",
                "Validation Contract schema_version must be integer 1.",
            )
        )

    contract_id = document.get("contract_id")
    identifier_values.append(("$.contract_id", contract_id))
    if not isinstance(contract_id, str) or not fullmatch(r"[a-z][a-z0-9-]*", contract_id):
        diagnostics.append(
            _Diagnostic(
                "invalid_contract_id",
                "$.contract_id",
                "Validation Contract contract_id must be a lowercase slug.",
            )
        )

    contract_version = document.get("contract_version")
    text_values.append(("$.contract_version", contract_version))
    if not isinstance(contract_version, str) or not fullmatch(
        r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)",
        contract_version,
    ):
        diagnostics.append(
            _Diagnostic(
                "invalid_contract_version",
                "$.contract_version",
                "Validation Contract contract_version must be SemVer major.minor.patch.",
            )
        )

    expected_crs = document.get("expected_crs")
    text_values.append(("$.expected_crs", expected_crs))
    if not isinstance(expected_crs, str) or not fullmatch(r"EPSG:[1-9]\d*", expected_crs):
        diagnostics.append(
            _Diagnostic(
                "invalid_expected_crs",
                "$.expected_crs",
                "Validation Contract expected_crs must be canonical EPSG:<positive-integer>.",
            )
        )

    if "boundary" in document:
        diagnostics.extend(_validate_boundary(document["boundary"]))

    rules = document.get("rules")
    if not isinstance(rules, list) or not rules:
        diagnostics.append(
            _Diagnostic(
                "missing_rules",
                "$.rules",
                "Validation Contract rules must be a non-empty ordered sequence.",
            )
        )
    else:
        diagnostics.extend(_validate_rules(rules, text_values, identifier_values))
        if any(
            isinstance(rule, dict) and rule.get("type") == "endpoint_near_feature" for rule in rules
        ):
            diagnostics.extend(_validate_endpoint_crs(expected_crs))
        if "boundary" not in document and _rules_require_boundary(rules):
            diagnostics.append(
                _Diagnostic(
                    "missing_boundary",
                    "$.boundary",
                    "Boundary is required by coordinate_range and within_boundary Rules.",
                )
            )

    diagnostics.extend(_validate_text_lengths(text_values))
    diagnostics.extend(_validate_identifier_lengths(identifier_values))
    return sorted(diagnostics, key=lambda diagnostic: (diagnostic.path, diagnostic.code))


def _rules_require_boundary(rules: list[object]) -> bool:
    return any(
        isinstance(rule, dict) and rule.get("type") in {"coordinate_range", "within_boundary"}
        for rule in rules
    )


def _validate_rules(
    rules: list[object],
    text_values: list[tuple[str, object]],
    identifier_values: list[tuple[str, object]],
) -> list[_Diagnostic]:
    diagnostics: list[_Diagnostic] = []
    if len(rules) > RULE_LIMIT:
        diagnostics.append(
            _Diagnostic(
                "too_many_rules",
                "$.rules",
                "Validation Contract declares more than 256 Rules.",
            )
        )
    seen_rule_ids: set[str] = set()
    for index, rule in enumerate(rules):
        path = f"$.rules[{index}]"
        if not isinstance(rule, dict):
            diagnostics.append(
                _Diagnostic("invalid_rule", path, "Each Rule declaration must be a mapping.")
            )
            continue
        rule_mapping = cast(dict[object, object], rule)
        for key in sorted(rule_mapping, key=lambda item: str(item)):
            if isinstance(key, str) and key not in RULE_FIELDS:
                diagnostics.append(
                    _Diagnostic("unknown_field", f"{path}.{key}", "Rule contains an unknown field.")
                )
        for field in sorted(REQUIRED_RULE_FIELDS):
            if field not in rule_mapping:
                diagnostics.append(
                    _Diagnostic(
                        "missing_required_field",
                        f"{path}.{field}",
                        "Rule is missing a required field.",
                    )
                )

        rule_id = rule_mapping.get("rule_id")
        identifier_values.append((f"{path}.rule_id", rule_id))
        if not isinstance(rule_id, str) or not fullmatch(r"[a-z][a-z0-9_]*", rule_id):
            diagnostics.append(
                _Diagnostic(
                    "invalid_rule_id",
                    f"{path}.rule_id",
                    "Rule rule_id must be lower_snake_case.",
                )
            )
        elif rule_id in seen_rule_ids:
            diagnostics.append(
                _Diagnostic(
                    "duplicate_rule_id",
                    f"{path}.rule_id",
                    "Rule identifiers must be unique.",
                )
            )
        else:
            seen_rule_ids.add(rule_id)

        rule_type = rule_mapping.get("type")
        text_values.append((f"{path}.type", rule_type))
        if not isinstance(rule_type, str) or rule_type not in RULE_TYPES:
            diagnostics.append(
                _Diagnostic(
                    "unknown_rule_type",
                    f"{path}.type",
                    "Rule type must be one of the sealed Phase 01 built-in types.",
                )
            )

        severity = rule_mapping.get("severity")
        text_values.append((f"{path}.severity", severity))
        if not isinstance(severity, str) or severity not in SEVERITIES:
            diagnostics.append(
                _Diagnostic(
                    "invalid_rule_severity",
                    f"{path}.severity",
                    "Rule severity must be info, warning, error, or critical.",
                )
            )

        suggested_action = rule_mapping.get("suggested_action")
        text_values.append((f"{path}.suggested_action", suggested_action))
        if not isinstance(suggested_action, str) or suggested_action == "":
            diagnostics.append(
                _Diagnostic(
                    "invalid_suggested_action",
                    f"{path}.suggested_action",
                    "Rule suggested_action must be non-empty text.",
                )
            )

        config = rule_mapping.get("config")
        if not isinstance(config, dict):
            diagnostics.append(
                _Diagnostic(
                    "invalid_rule_config",
                    f"{path}.config",
                    "Rule config must be a mapping.",
                )
            )
        elif rule_type == "required_layers":
            diagnostics.extend(_validate_required_layers_config(config, path, text_values))
        elif rule_type == "required_columns":
            diagnostics.extend(_validate_required_columns_config(config, path, text_values))
        elif rule_type == "field_types":
            diagnostics.extend(_validate_field_types_config(config, path, text_values))
        elif rule_type == "unique_values":
            diagnostics.extend(_validate_unique_values_config(config, path, text_values))
        elif rule_type in {
            "crs_present",
            "crs_matches",
            "geometry_not_empty",
            "geometry_valid",
            "coordinate_range",
            "within_boundary",
        }:
            diagnostics.extend(_validate_layer_rule_config(config, path, rule_type, text_values))
        elif rule_type == "endpoint_near_feature":
            diagnostics.extend(_validate_endpoint_near_feature_config(config, path, text_values))
    return diagnostics


def _validate_required_layers_config(
    config: dict[object, object],
    rule_path: str,
    text_values: list[tuple[str, object]],
) -> list[_Diagnostic]:
    config_path = f"{rule_path}.config"
    diagnostics: list[_Diagnostic] = []
    for key in sorted(config, key=lambda item: str(item)):
        if isinstance(key, str) and key != "layers":
            diagnostics.append(
                _Diagnostic(
                    "unknown_field",
                    f"{config_path}.{key}",
                    "required_layers config contains an unknown field.",
                )
            )
    if "layers" not in config:
        diagnostics.append(
            _Diagnostic(
                "missing_required_field",
                f"{config_path}.layers",
                "required_layers config is missing layers.",
            )
        )
        return diagnostics

    layers = config["layers"]
    if not isinstance(layers, list) or not layers:
        diagnostics.append(
            _Diagnostic(
                "invalid_rule_config",
                f"{config_path}.layers",
                "required_layers layers must be a non-empty sequence.",
            )
        )
        return diagnostics

    seen_layers: set[str] = set()
    for index, layer in enumerate(layers):
        layer_path = f"{config_path}.layers[{index}]"
        text_values.append((layer_path, layer))
        if not isinstance(layer, str) or layer == "":
            diagnostics.append(
                _Diagnostic(
                    "invalid_layer_name",
                    layer_path,
                    "required_layers layer names must be non-empty text.",
                )
            )
        elif layer in seen_layers:
            diagnostics.append(
                _Diagnostic(
                    "duplicate_layer_name",
                    layer_path,
                    "required_layers layer names must be unique.",
                )
            )
        else:
            seen_layers.add(layer)
    return diagnostics


def _validate_required_columns_config(
    config: dict[object, object],
    rule_path: str,
    text_values: list[tuple[str, object]],
) -> list[_Diagnostic]:
    config_path = f"{rule_path}.config"
    diagnostics = _validate_config_fields(
        config,
        config_path=config_path,
        rule_type="required_columns",
        required=frozenset({"layer", "columns"}),
    )
    diagnostics.extend(
        _validate_name(config.get("layer"), f"{config_path}.layer", "layer", text_values)
    )
    columns = config.get("columns")
    if not isinstance(columns, list) or not columns:
        diagnostics.append(
            _Diagnostic(
                "invalid_rule_config",
                f"{config_path}.columns",
                "required_columns columns must be a non-empty sequence.",
            )
        )
        return diagnostics
    diagnostics.extend(
        _validate_name_sequence(
            columns,
            path=f"{config_path}.columns",
            name="column",
            text_values=text_values,
        )
    )
    return diagnostics


def _validate_field_types_config(
    config: dict[object, object],
    rule_path: str,
    text_values: list[tuple[str, object]],
) -> list[_Diagnostic]:
    config_path = f"{rule_path}.config"
    diagnostics = _validate_config_fields(
        config,
        config_path=config_path,
        rule_type="field_types",
        required=frozenset({"layer", "field", "expected_type"}),
    )
    diagnostics.extend(
        _validate_name(config.get("layer"), f"{config_path}.layer", "layer", text_values)
    )
    diagnostics.extend(
        _validate_name(config.get("field"), f"{config_path}.field", "field", text_values)
    )
    expected_type = config.get("expected_type")
    text_values.append((f"{config_path}.expected_type", expected_type))
    if expected_type not in {
        "boolean",
        "integer",
        "real",
        "string",
        "date",
        "time",
        "datetime",
        "binary",
    }:
        diagnostics.append(
            _Diagnostic(
                "invalid_expected_type",
                f"{config_path}.expected_type",
                "field_types expected_type must be a schema-v1 logical scalar type.",
            )
        )
    return diagnostics


def _validate_unique_values_config(
    config: dict[object, object],
    rule_path: str,
    text_values: list[tuple[str, object]],
) -> list[_Diagnostic]:
    config_path = f"{rule_path}.config"
    diagnostics = _validate_config_fields(
        config,
        config_path=config_path,
        rule_type="unique_values",
        required=frozenset({"layer", "field", "null_policy"}),
    )
    diagnostics.extend(
        _validate_name(config.get("layer"), f"{config_path}.layer", "layer", text_values)
    )
    diagnostics.extend(
        _validate_name(config.get("field"), f"{config_path}.field", "field", text_values)
    )
    null_policy = config.get("null_policy")
    text_values.append((f"{config_path}.null_policy", null_policy))
    if null_policy not in {"reject", "ignore"}:
        diagnostics.append(
            _Diagnostic(
                "invalid_null_policy",
                f"{config_path}.null_policy",
                "unique_values null_policy must be reject or ignore.",
            )
        )
    return diagnostics


def _validate_layer_rule_config(
    config: dict[object, object],
    rule_path: str,
    rule_type: str,
    text_values: list[tuple[str, object]],
) -> list[_Diagnostic]:
    config_path = f"{rule_path}.config"
    diagnostics = _validate_config_fields(
        config,
        config_path=config_path,
        rule_type=rule_type,
        required=frozenset({"layer"}),
    )
    diagnostics.extend(
        _validate_name(config.get("layer"), f"{config_path}.layer", "layer", text_values)
    )
    return diagnostics


def _validate_endpoint_near_feature_config(
    config: dict[object, object],
    rule_path: str,
    text_values: list[tuple[str, object]],
) -> list[_Diagnostic]:
    config_path = f"{rule_path}.config"
    diagnostics = _validate_config_fields(
        config,
        config_path=config_path,
        rule_type="endpoint_near_feature",
        required=frozenset({"line_layer", "target_layer", "max_distance_m"}),
    )
    diagnostics.extend(
        _validate_name(
            config.get("line_layer"),
            f"{config_path}.line_layer",
            "layer",
            text_values,
        )
    )
    diagnostics.extend(
        _validate_name(
            config.get("target_layer"),
            f"{config_path}.target_layer",
            "layer",
            text_values,
        )
    )
    max_distance = config.get("max_distance_m")
    if (
        isinstance(max_distance, bool)
        or not isinstance(max_distance, int | float)
        or not isfinite(max_distance)
        or max_distance <= 0
    ):
        diagnostics.append(
            _Diagnostic(
                "invalid_max_distance",
                f"{config_path}.max_distance_m",
                "endpoint_near_feature max_distance_m must be positive and finite.",
            )
        )
    return diagnostics


def _validate_endpoint_crs(expected_crs: object) -> list[_Diagnostic]:
    if not isinstance(expected_crs, str):
        return []
    try:
        crs = CRS.from_user_input(expected_crs)
        axes = crs.axis_info[:2]
        conversions = [axis.unit_conversion_factor for axis in axes]
        valid = (
            crs.is_projected
            and len(axes) == 2
            and all(
                isinstance(conversion, int | float) and isfinite(conversion) and conversion > 0
                for conversion in conversions
            )
            and conversions[0] == conversions[1]
        )
    except CRSError:
        valid = False
    if valid:
        return []
    return [
        _Diagnostic(
            "invalid_endpoint_crs",
            "$.expected_crs",
            "endpoint_near_feature requires a projected CRS with compatible "
            "known metre conversions.",
        )
    ]


def _validate_config_fields(
    config: dict[object, object],
    *,
    config_path: str,
    rule_type: str,
    required: frozenset[str],
) -> list[_Diagnostic]:
    diagnostics: list[_Diagnostic] = []
    for key in sorted(config, key=lambda item: str(item)):
        if isinstance(key, str) and key not in required:
            diagnostics.append(
                _Diagnostic(
                    "unknown_field",
                    f"{config_path}.{key}",
                    f"{rule_type} config contains an unknown field.",
                )
            )
    for field in sorted(required):
        if field not in config:
            diagnostics.append(
                _Diagnostic(
                    "missing_required_field",
                    f"{config_path}.{field}",
                    f"{rule_type} config is missing {field}.",
                )
            )
    return diagnostics


def _validate_name(
    value: object,
    path: str,
    name: str,
    text_values: list[tuple[str, object]],
) -> list[_Diagnostic]:
    text_values.append((path, value))
    if isinstance(value, str) and value:
        return []
    return [
        _Diagnostic(
            f"invalid_{name}_name",
            path,
            f"Rule {name} must be non-empty text.",
        )
    ]


def _validate_name_sequence(
    values: list[object],
    *,
    path: str,
    name: str,
    text_values: list[tuple[str, object]],
) -> list[_Diagnostic]:
    diagnostics: list[_Diagnostic] = []
    seen: set[str] = set()
    for index, value in enumerate(values):
        value_path = f"{path}[{index}]"
        diagnostics.extend(_validate_name(value, value_path, name, text_values))
        if isinstance(value, str) and value:
            if value in seen:
                diagnostics.append(
                    _Diagnostic(
                        f"duplicate_{name}_name",
                        value_path,
                        f"Rule {name} names must be unique.",
                    )
                )
            seen.add(value)
    return diagnostics


def _validate_boundary(boundary: object) -> list[_Diagnostic]:
    if not isinstance(boundary, dict):
        return [_Diagnostic("invalid_boundary", "$.boundary", "Boundary must be a mapping.")]
    boundary_mapping = cast(dict[object, object], boundary)
    if set(boundary_mapping) == {"bbox"}:
        bbox = boundary_mapping["bbox"]
        if (
            isinstance(bbox, list)
            and len(bbox) == 4
            and all(_is_finite_number(value) for value in bbox)
            and cast(float, bbox[0]) < cast(float, bbox[2])
            and cast(float, bbox[1]) < cast(float, bbox[3])
        ):
            return []
        return [
            _Diagnostic(
                "invalid_boundary",
                "$.boundary.bbox",
                "Boundary bbox must contain ordered finite minx, miny, maxx, maxy values.",
            )
        ]
    if set(boundary_mapping) == {"wkt"}:
        boundary_wkt = boundary_mapping["wkt"]
        if not isinstance(boundary_wkt, str):
            return [
                _Diagnostic(
                    "invalid_boundary",
                    "$.boundary.wkt",
                    "Boundary WKT must be text.",
                )
            ]
        return _validate_boundary_wkt(boundary_wkt)
    return [
        _Diagnostic(
            "invalid_boundary",
            "$.boundary",
            "Boundary must contain exactly one bbox or wkt definition.",
        )
    ]


def _is_finite_number(value: object) -> bool:
    return not isinstance(value, bool) and isinstance(value, int | float) and isfinite(value)


def _validate_boundary_wkt(boundary_wkt: str) -> list[_Diagnostic]:
    try:
        geometry = wkt.loads(boundary_wkt)
    except ShapelyError:
        return [
            _Diagnostic(
                "invalid_boundary",
                "$.boundary.wkt",
                "Boundary WKT must be a valid Polygon or MultiPolygon.",
            )
        ]
    if not isinstance(geometry, Polygon | MultiPolygon):
        return [
            _Diagnostic(
                "invalid_boundary",
                "$.boundary.wkt",
                "Boundary WKT must be a Polygon or MultiPolygon.",
            )
        ]
    coordinate_count = _count_geometry_coordinate_positions(geometry)
    if coordinate_count > BOUNDARY_WKT_COORDINATE_LIMIT:
        return [
            _Diagnostic(
                "boundary_too_large",
                "$.boundary.wkt",
                "Boundary WKT exceeds the coordinate-position limit.",
            )
        ]
    if (
        geometry.is_empty
        or not geometry.is_valid
        or geometry.has_z
        or geometry.has_m
        or not all(isfinite(float(value)) for point in get_coordinates(geometry) for value in point)
    ):
        return [
            _Diagnostic(
                "invalid_boundary",
                "$.boundary.wkt",
                "Boundary WKT must be a valid two-dimensional Polygon or MultiPolygon.",
            )
        ]
    return []


def _count_geometry_coordinate_positions(geometry: BaseGeometry) -> int:
    if isinstance(geometry, Polygon):
        return len(geometry.exterior.coords) + sum(
            len(interior.coords) for interior in geometry.interiors
        )
    if isinstance(geometry, MultiPolygon | GeometryCollection):
        return sum(_count_geometry_coordinate_positions(part) for part in geometry.geoms)
    return 0


def _validate_text_lengths(values: Iterable[tuple[str, object]]) -> list[_Diagnostic]:
    diagnostics: list[_Diagnostic] = []
    for path, value in values:
        if isinstance(value, str) and len(value.encode("utf-8")) > TEXT_BYTE_LIMIT:
            diagnostics.append(
                _Diagnostic(
                    "text_too_large",
                    path,
                    "Validation Contract text exceeds the byte limit.",
                )
            )
    return diagnostics


def _validate_identifier_lengths(values: Iterable[tuple[str, object]]) -> list[_Diagnostic]:
    diagnostics: list[_Diagnostic] = []
    for path, value in values:
        if (
            isinstance(value, str)
            and len(value.encode("ascii", errors="ignore")) > IDENTIFIER_BYTE_LIMIT
        ):
            diagnostics.append(
                _Diagnostic(
                    "identifier_too_large",
                    path,
                    "Validation Contract identifier exceeds the byte limit.",
                )
            )
    return diagnostics


def _safe_yaml_error_message(error: yaml.YAMLError) -> str:
    problem = getattr(error, "problem", None)
    if isinstance(problem, str) and problem:
        return f"Validation Contract YAML is malformed: {problem}."
    return "Validation Contract YAML is malformed."


def _raise_contract_error(diagnostics: list[_Diagnostic]) -> None:
    deterministic = tuple(
        diagnostic.as_mapping()
        for diagnostic in sorted(diagnostics, key=lambda item: (item.path, item.code))
    )
    raise ContractValidationError(
        "contract_validation_failed",
        "Validation Contract is structurally or semantically invalid.",
        details={
            "schema_version": 1,
            "diagnostics": deterministic,
        },
    )
