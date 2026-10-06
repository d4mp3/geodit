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

Phase 1 ([#67](https://github.com/d4mp3/geolint/issues/67)) deepened the core
and CLI seams and shipped result schema version 2; its
[acceptance audit](core-phase1-acceptance.md) maps every requirement to evidence.
Phase 1 left these out of scope:

- the `geolint contract validate`, `geolint inspect` and `geolint rules list`
  commands, which build on the Phase 1 modules next;
- the GeoParquet adapter and any pyarrow dependency (schema version 2 needs no
  further change for it);
- Live Datasets, remote sources, alternative execution backends and pushdown;
- the Run Record;
- JSON Schema export of the Validation Contract or of Rule Type configuration;
- an automatic fact-prerequisite lattice;
- templated diagnostic messages;
- changing the phased reporting of Contract Validation Failures;
- deprecated aliases for the old public names, and schema version 1 output
  beside version 2;
- any web product work.

Rules that reference external Datasets are deferred until a milestone needs
them. The preferred direction is a Reference Dataset that is a Dataset Artifact
pinned by checksum in the Validation Contract.

Faza 12 (Rust) is a policy, not a milestone. Data repair ("self-healing") is out
of scope for now.
