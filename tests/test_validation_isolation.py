from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path
from queue import Queue
from threading import Barrier, Event, local
from typing import Any

import pyogrio.raw
import pytest
from shapely import STRtree

from geolint_core import (
    ExecutionControl,
    ResourceBudget,
    TechnicalFailure,
    ValidationResult,
    serialize_validation_result_json,
    validate_delivery_package,
    write_findings_geopackage,
)
from gpkg_inspector import inspect_findings

_CORPUS = Path(__file__).parent / "conformance" / "v1"
_WAIT_SECONDS = 20


@dataclass(frozen=True)
class _Case:
    package: bytes
    contract: bytes
    budget: ResourceBudget


class _Cancellation:
    def __init__(self) -> None:
        self.event = Event()

    def is_cancelled(self) -> bool:
        return self.event.is_set()


def _cases() -> list[_Case]:
    contract = (_CORPUS / "contracts" / "reference.yml").read_bytes()
    return [
        _Case(
            (_CORPUS / "packages" / name).read_bytes(),
            contract.replace(b"geolint-phase01-reference", f"isolation-{index}".encode()),
            replace(
                ResourceBudget.phase01_local_v1(),
                max_spatial_candidate_pairs_per_rule=pairs,
                max_total_spatial_candidate_pairs=pairs,
                max_findings=10 + index,
            ),
        )
        for index, (name, pairs) in enumerate(
            [("baseline.zip", 4), ("invalid_line.gpkg", 2), ("mismatched_crs.gpkg", 1)]
        )
    ]


def _validate(case: _Case, cancellation: _Cancellation | None = None) -> ValidationResult:
    return validate_delivery_package(
        case.package,
        case.contract,
        resource_budget=case.budget,
        execution_control=ExecutionControl(60, cancellation),
    )


@pytest.mark.parametrize("cancel_one", [False, True])
def test_overlapping_calls_isolate_results_controls_and_temporary_resources(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cancel_one: bool
) -> None:
    cases = _cases()
    references = [_validate(case) for case in cases]
    assert [result.verdict for result in references] == ["pass", "fail", "fail"]
    assert references[0].findings == ()
    assert any(f.rule_id == "lines_geometry_valid" for f in references[1].findings)
    assert references[1].rule_outcomes[0].status == "completed"
    assert references[2].rule_outcomes[0].status == "not_evaluated"
    reference_artifacts = []
    for index, reference in enumerate(references):
        path = tmp_path / f"reference-{index}.gpkg"
        write_findings_geopackage(reference, path)
        reference_artifacts.append(inspect_findings(path))

    original_read = pyogrio.raw.read
    worker = local()
    arrived: Queue[tuple[int, Path]] = Queue()
    releases = [Event() for _ in cases]
    spatial_overlap = Barrier(2, timeout=_WAIT_SECONDS)
    original_nearest = STRtree.query_nearest

    def held_native_read(path: str | Path, *args: Any, **kwargs: Any) -> Any:
        if not worker.held:
            worker.held = True
            arrived.put((worker.index, Path(path).parent))
            assert releases[worker.index].wait(_WAIT_SECONDS), "Native-read gate was not released"
        return original_read(path, *args, **kwargs)

    def overlapping_nearest(tree: STRtree, *args: Any, **kwargs: Any) -> Any:
        candidates = original_nearest(tree, *args, **kwargs)
        if not worker.queried:
            worker.queried = True
            spatial_overlap.wait()
        return candidates

    def run(index: int, cancellation: _Cancellation) -> ValidationResult:
        worker.index, worker.held, worker.queried = index, False, False
        return _validate(cases[index], cancellation)

    monkeypatch.setattr(pyogrio.raw, "read", held_native_read)
    monkeypatch.setattr(STRtree, "query_nearest", overlapping_nearest)
    for repetition in range(2):
        for release in releases:
            release.clear()
        cancellations = [_Cancellation() for _ in cases]
        with ThreadPoolExecutor(max_workers=len(cases)) as pool:
            futures = [pool.submit(run, index, token) for index, token in enumerate(cancellations)]
            try:
                directories = dict(arrived.get(timeout=_WAIT_SECONDS) for _ in cases)
                assert len(set(directories.values())) == len(cases)
                assert all(directory.is_dir() for directory in directories.values())
                if cancel_one:
                    cancellations[2].event.set()
                    releases[2].set()
                    with pytest.raises(TechnicalFailure) as failure:
                        futures[2].result(timeout=_WAIT_SECONDS)
                    assert failure.value.code == "validation_cancelled"
                    assert not directories[2].exists()
                    assert all(directories[index].is_dir() for index in (0, 1))
                for release in releases:
                    release.set()
                for index, future in enumerate(futures):
                    if cancel_one and index == 2:
                        continue
                    result = future.result(timeout=_WAIT_SECONDS)
                    assert result == references[index]
                    assert serialize_validation_result_json(
                        result
                    ) == serialize_validation_result_json(references[index])
                    path = tmp_path / f"overlap-{repetition}-{index}.gpkg"
                    write_findings_geopackage(result, path)
                    assert inspect_findings(path) == reference_artifacts[index]
                assert all(not directory.exists() for directory in directories.values())
            finally:
                for release in releases:
                    release.set()
