# Roadmap

Named milestones replace the numbered phases ("Faza 0–12") of the
[project-source vision](geospatial-data-quality-engine-project-source.md). Order
after the first milestone is not binding. Issues are tracked in GitHub.

| Milestone | Covers from the vision |
| --- | --- |
| Phase 01 (done) | Most of Faza 1 (contract v1); JSON and exit codes from Faza 7 |
| **Format-independent core** | Faza 0 (core restructuring, first step), Faza 2 (GeoPackage and GeoParquet through one engine), `geolint contract validate`, `geolint inspect`, `geolint rules list` |
| Large datasets & pushdown | Faza 3–6 |
| Remote sources | Faza 8 |
| Reporting | Remaining Faza 7 (HTML, GeoJSON) |
| Web product (separate repository, [ADR 0003](adr/0003-delivery-acceptance-is-a-separate-web-product.md)) | Faza 9–11 |

Within **Format-independent core**, the Faza 0 restructuring keeps certified
result bytes unchanged. Result schema version 2 then names the Dataset Artifact
in result documents and makes `field_types` details format-neutral, so
GeoParquet provenance needs no further schema change. The Python interface,
Technical Failures and the CLI (`cli_error_schema_version` 2) use the same
Dataset Artifact vocabulary.

Rules that reference external Datasets are deferred until a milestone needs
them. The preferred direction is a Reference Dataset that is a Dataset Artifact
pinned by checksum in the Validation Contract.

Faza 12 (Rust) is a policy, not a milestone. Data repair ("self-healing") is out
of scope for now.
