from __future__ import annotations

from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING, Annotated, cast

from geolint_core import TechnicalFailure
from geolint_core._facts import _coordinate_range_fact, _spatial_requirements
from geolint_core._findings import _FeatureTarget
from geolint_core._rule_types._configuration import _LayerName, _PositiveFiniteNumber, _Rejection
from geolint_core._rule_types._rule_type import _ContractNeed, _RuleFacts, _RuleType

if TYPE_CHECKING:
    from shapely import STRtree
    from shapely.geometry.base import BaseGeometry

    from geolint_core._ingestion import _GeometryColumnSnapshot
    from geolint_core._rule_types._run import _RuleRun

_Endpoint = tuple[float, float]


@dataclass(frozen=True)
class _EndpointNearFeatureConfiguration:
    line_layer: Annotated[
        str,
        _LayerName(
            missing=_Rejection(
                "missing_required_field", "endpoint_near_feature config is missing line_layer."
            ),
            invalid=_Rejection("invalid_layer_name", "Rule layer must be non-empty text."),
        ),
    ]
    target_layer: Annotated[
        str,
        _LayerName(
            missing=_Rejection(
                "missing_required_field", "endpoint_near_feature config is missing target_layer."
            ),
            invalid=_Rejection("invalid_layer_name", "Rule layer must be non-empty text."),
        ),
    ]
    max_distance_m: Annotated[
        float,
        _PositiveFiniteNumber(
            missing=_Rejection(
                "missing_required_field", "endpoint_near_feature config is missing max_distance_m."
            ),
            invalid=_Rejection(
                "invalid_max_distance",
                "endpoint_near_feature max_distance_m must be positive and finite.",
            ),
        ),
    ]


def _facts(configuration: _EndpointNearFeatureConfiguration) -> _RuleFacts:
    layers = (configuration.line_layer, configuration.target_layer)
    return _RuleFacts(
        requires=tuple(fact for layer in layers for fact in _spatial_requirements(layer)),
        optional_requires=tuple(_coordinate_range_fact(layer) for layer in layers),
    )


def _repeated_selector(configuration: _EndpointNearFeatureConfiguration) -> tuple[str, ...]:
    return (configuration.line_layer, configuration.target_layer)


def _evaluate(run: _RuleRun, configuration: _EndpointNearFeatureConfiguration) -> None:
    from pyproj import CRS

    line_layer, target_layer = configuration.line_layer, configuration.target_layer
    line_column = run.layers[line_layer].geometry
    target_column = run.layers[target_layer].geometry
    if line_column is None or target_column is None:
        raise AssertionError("endpoint_near_feature requires usable geometry")
    metres_per_unit = CRS.from_user_input(run.expected_crs).axis_info[0].unit_conversion_factor
    target_indexes = tuple(run.eligible_features(target_layer))
    tree = (
        run.memoised(
            ("target_tree", target_layer, target_indexes),
            partial(_target_tree, target_column, target_indexes),
        )
        if target_indexes
        else None
    )
    batch: list[tuple[int, int, _Endpoint]] = []
    # Each endpoint may tie with every target, so bound one native query's worst-case output.
    pair_window = min(100_000, run.spatial_pairs.remaining)
    batch_size = min(64, max(1, pair_window // len(target_indexes))) if tree is not None else 64

    for feature_index in run.eligible_features(line_layer):
        endpoints = run.memoised(
            ("endpoints", line_layer, feature_index),
            partial(_feature_endpoints, line_column, feature_index),
        )
        if not endpoints:
            run.emit(
                _FeatureTarget(line_layer, feature_index),
                f"Feature {feature_index} in layer '{line_layer}' has no outer line endpoints.",
                {
                    "reason": "nonlinear_geometry" if endpoints is None else "closed_line",
                    "nearest_target_feature_ref": None,
                    "distance_m": None,
                    "max_distance_m": configuration.max_distance_m,
                },
            )
            continue
        for endpoint_index, endpoint in enumerate(endpoints):
            batch.append((feature_index, endpoint_index, endpoint))
            if len(batch) == batch_size:
                _evaluate_batch(run, configuration, tree, target_indexes, batch, metres_per_unit)
                batch.clear()
    if batch:
        _evaluate_batch(run, configuration, tree, target_indexes, batch, metres_per_unit)


def _target_tree(
    target_column: _GeometryColumnSnapshot, target_indexes: tuple[int, ...]
) -> STRtree:
    from shapely import STRtree, from_wkb
    from shapely.errors import ShapelyError
    from shapely.geometry.base import BaseGeometry

    try:
        return STRtree(
            [cast(BaseGeometry, from_wkb(target_column.values[index])) for index in target_indexes]
        )
    except ShapelyError as error:
        raise TechnicalFailure(
            "validation_engine_failed",
            "The validation engine could not index eligible target geometries.",
        ) from error


def _feature_endpoints(
    line_column: _GeometryColumnSnapshot, feature_index: int
) -> tuple[_Endpoint, ...] | None:
    from shapely import from_wkb
    from shapely.errors import ShapelyError
    from shapely.geometry.base import BaseGeometry

    try:
        geometry = cast(BaseGeometry, from_wkb(line_column.values[feature_index]))
        return _outer_line_endpoints(geometry)
    except ShapelyError as error:
        raise TechnicalFailure(
            "validation_engine_failed",
            "The validation engine could not derive line endpoints.",
        ) from error


def _outer_line_endpoints(geometry: BaseGeometry) -> tuple[_Endpoint, ...] | None:
    from shapely import line_merge
    from shapely.geometry import LineString, MultiLineString

    if isinstance(geometry, MultiLineString):
        chains = line_merge(geometry)
        lines = (chains,) if isinstance(chains, LineString) else tuple(chains.geoms)
    elif isinstance(geometry, LineString):
        lines = (geometry,)
    else:
        return None
    counts: dict[_Endpoint, int] = {}
    for line in lines:
        if line.is_empty or line.coords[0][:2] == line.coords[-1][:2]:
            continue
        for coordinate in (line.coords[0], line.coords[-1]):
            xy = (float(coordinate[0]), float(coordinate[1]))
            counts[xy] = counts.get(xy, 0) + 1
    return tuple(sorted(xy for xy, count in counts.items() if count == 1))


def _evaluate_batch(
    run: _RuleRun,
    configuration: _EndpointNearFeatureConfiguration,
    tree: STRtree | None,
    target_indexes: tuple[int, ...],
    batch: list[tuple[int, int, _Endpoint]],
    metres_per_unit: float,
) -> None:
    import numpy as np
    from shapely.errors import ShapelyError
    from shapely.geometry import Point

    line_layer = configuration.line_layer
    nearest_by_endpoint: dict[int, tuple[float, int]] = {}
    if tree is not None:
        try:
            matches, distances = tree.query_nearest(
                np.asarray([Point(endpoint) for _, _, endpoint in batch], dtype=object),
                all_matches=True,
                return_distance=True,
            )
        except ShapelyError as error:
            raise TechnicalFailure(
                "validation_engine_failed",
                "The validation engine could not evaluate endpoint proximity.",
            ) from error
        run.check_interruption()
        # The whole batch is charged before any of its Findings is emitted, so a pair
        # limit fails before the Finding budget can.
        pair_count = len(distances)
        run.spatial_pairs.charge(pair_count)
        for position in range(pair_count):
            if position % 1024 == 0:
                run.check_interruption()
            batch_index = int(matches[0, position])
            target_index = target_indexes[int(matches[1, position])]
            candidate = (float(distances[position]), target_index)
            current = nearest_by_endpoint.get(batch_index)
            if current is None or candidate < current:
                nearest_by_endpoint[batch_index] = candidate
    for batch_index, (feature_index, endpoint_index, endpoint) in enumerate(batch):
        run.check_interruption()
        nearest = nearest_by_endpoint.get(batch_index)
        distance_m = nearest[0] * metres_per_unit if nearest is not None else None
        if distance_m is not None and distance_m <= configuration.max_distance_m:
            continue
        nearest_index = nearest[1] if nearest is not None else None
        run.emit(
            _FeatureTarget(line_layer, feature_index, part=endpoint_index),
            (
                f"Endpoint {endpoint_index} of feature {feature_index} in layer "
                f"'{line_layer}' is not within {configuration.max_distance_m} metres "
                f"of an eligible feature in layer '{configuration.target_layer}'."
            ),
            {
                "endpoint": endpoint,
                "nearest_target_feature_ref": (
                    {"index": nearest_index} if nearest_index is not None else None
                ),
                "distance_m": distance_m,
                "max_distance_m": configuration.max_distance_m,
            },
            endpoint,
        )


RULE_TYPE = _RuleType(
    name="endpoint_near_feature",
    configuration=_EndpointNearFeatureConfiguration,
    unknown_field=_Rejection(
        "unknown_field", "endpoint_near_feature config contains an unknown field."
    ),
    facts=_facts,
    evaluate=_evaluate,
    repeated_selector=_repeated_selector,
    needs=frozenset({_ContractNeed.PROJECTED_METRIC_CRS}),
)
