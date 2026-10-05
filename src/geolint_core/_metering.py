"""The one meter of a Validation Run: every resource limit, deadline and cancellation."""

from __future__ import annotations

from collections.abc import Iterator
from time import monotonic

from geolint_core._execution_profile import ExecutionControl, ResourceBudget
from geolint_core._technical_failure import TechnicalFailure

# Candidate pairs are processed in Python one by one; reading the clock for each would
# dominate a cheap pair, so pair work observes interruption once per this many pairs.
_PAIRS_PER_INTERRUPTION_CHECK = 1024


def _clock() -> float:
    """The only time source of a Validation Run; deadline tests substitute it."""

    return monotonic()


class _Meter:
    """Charges one Validation Run's work against its Resource Budget and Execution Control.

    Every charge first observes the deadline and cancellation, then adds to its running
    total and fails the run when a limit is exceeded. Declared counts are charged before
    the data they describe is materialised, so each limit is checked once per read.
    """

    def __init__(
        self, resource_budget: ResourceBudget, execution_control: ExecutionControl
    ) -> None:
        self._budget = resource_budget
        self._deadline = _clock() + execution_control.max_elapsed_seconds
        self._cancellation_token = execution_control.cancellation_token
        self._features = 0
        self._coordinates = 0
        self._variable_width_bytes = 0
        self._findings = 0
        self._spatial_candidate_pairs = 0

    def charge_work(self) -> None:
        """Charge a step of work that no Resource Budget limit bounds."""

        # The deadline is checked first, so a run that is both late and cancelled
        # reports the deadline.
        if _clock() >= self._deadline:
            raise TechnicalFailure(
                "validation_deadline_exceeded",
                "Validation exceeded its execution deadline.",
            )
        if self._cancellation_token is not None and self._cancellation_token.is_cancelled():
            raise TechnicalFailure("validation_cancelled", "Validation was cancelled.")

    def charge_source_bytes(self, count: int) -> None:
        self.charge_work()
        _read_within(count, self._budget.max_source_bytes, "source byte")

    def charge_archive(self, *, entries: int, expanded_bytes: int) -> None:
        self.charge_work()
        _read_within(entries, self._budget.max_archive_entries, "archive entry")
        _read_within(
            expanded_bytes, self._budget.max_expanded_archive_bytes, "expanded archive byte"
        )

    def charge_layer_count(self, count: int) -> None:
        self.charge_work()
        _read_within(count, self._budget.max_layers, "layer")

    def charge_layer(self, *, fields: int, features: int) -> None:
        self.charge_work()
        _read_within(fields, self._budget.max_fields_per_layer, "fields per layer")
        _read_within(features, self._budget.max_features_per_layer, "features per layer")
        self._features += features
        _read_within(self._features, self._budget.max_total_features, "total features")

    def charge_variable_width_value(self, size: int) -> None:
        self.charge_work()
        _read_within(
            size, self._budget.max_variable_width_value_bytes, "bytes per variable-width value"
        )
        self._variable_width_bytes += size
        _read_within(
            self._variable_width_bytes,
            self._budget.max_total_variable_width_bytes,
            "total variable-width bytes",
        )

    def charge_feature_coordinates(self, count: int) -> None:
        self.charge_work()
        _read_within(count, self._budget.max_coordinates_per_feature, "coordinates per feature")
        self._coordinates += count
        _read_within(self._coordinates, self._budget.max_total_coordinates, "total coordinates")

    def charge_finding(self) -> None:
        # Charged before each Finding is admitted, so the Technical Failure fires on the
        # first Finding beyond the limit, wherever its Rule is in the plan.
        self.charge_work()
        self._findings += 1
        if self._findings > self._budget.max_findings:
            raise _limit_exceeded("Validation exceeds the configured Finding limit.")

    def for_rule(self) -> _RuleMeter:
        return _RuleMeter(self)

    def _spatial_candidate_pair_allowance(self, rule_pairs: int) -> int:
        return min(
            self._budget.max_spatial_candidate_pairs_per_rule - rule_pairs,
            self._budget.max_total_spatial_candidate_pairs - self._spatial_candidate_pairs,
        )

    def _charge_spatial_candidate_pairs(self, rule_pairs: int, count: int) -> None:
        # The whole batch is charged before any of it is worked through, so the
        # Technical Failure fires on the batch that crosses either limit.
        self.charge_work()
        self._spatial_candidate_pairs += count
        if (
            rule_pairs + count > self._budget.max_spatial_candidate_pairs_per_rule
            or self._spatial_candidate_pairs > self._budget.max_total_spatial_candidate_pairs
        ):
            raise _limit_exceeded("Validation exceeds the configured spatial candidate-pair limit.")


class _RuleMeter:
    """The meter as one Rule sees it: its own candidate pairs within the run's total."""

    def __init__(self, meter: _Meter) -> None:
        self._meter = meter
        self._spatial_candidate_pairs = 0

    @property
    def spatial_candidate_pair_allowance(self) -> int:
        return self._meter._spatial_candidate_pair_allowance(self._spatial_candidate_pairs)

    def charge_feature_work(self) -> None:
        self._meter.charge_work()

    def charge_spatial_candidate_pairs(self, count: int) -> Iterator[int]:
        self._meter._charge_spatial_candidate_pairs(self._spatial_candidate_pairs, count)
        self._spatial_candidate_pairs += count
        return self._pair_positions(count)

    def _pair_positions(self, count: int) -> Iterator[int]:
        for position in range(count):
            if position % _PAIRS_PER_INTERRUPTION_CHECK == 0:
                self._meter.charge_work()
            yield position


def _read_within(actual: int, limit: int, workload: str) -> None:
    if actual > limit:
        raise _limit_exceeded(f"Delivery Package exceeds the configured {workload} limit.")


def _limit_exceeded(message: str) -> TechnicalFailure:
    return TechnicalFailure("validation_work_limit_exceeded", message)
