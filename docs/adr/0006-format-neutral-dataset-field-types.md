# ADR 0006: Dataset fields carry an engine-owned logical type, not OGR vocabulary

Status: accepted

Format adapters read a Dataset Artifact into a Dataset model whose fields carry
an engine-owned logical type and the source type in the format's own
vocabulary. Rules decide on the logical type only. Adapters also canonicalise
field values (explicit null mask) and decode geometry once, so Rules never see
the reading library's value shapes.

We rejected the shortcut of having every adapter translate its types into OGR
names. The bundled GDAL in our pyogrio wheels has no Parquet driver, so
GeoParquet arrives through pyarrow, and mapping Arrow types onto OGR names
would make GDAL's vocabulary the permanent language of the engine.

Consequences: result schema version 1 certifies `actual_ogr_type` and
`actual_ogr_subtype` in `field_types` Findings, and the GeoPackage and Shapefile
adapters keep supplying OGR names as the source type. The GeoParquet adapter
ships only with result schema version 2, where those keys become format-neutral,
matching the roadmap's pairing of GeoParquet provenance with schema version 2.

Amended by #83: value canonicalisation and geometry decoding moved to the core
side of the Dataset Artifact seam, so a pyarrow-based adapter cannot skip them.
An adapter now supplies raw columns and raw WKB. Each raw column still names its
source type and the logical type that source type means, because only the
adapter knows its format's vocabulary.

Amended by #89: result schema version 2 replaced `actual_ogr_type` and
`actual_ogr_subtype` with the logical `actual_type` and an `actual_source_type`
object (`name` and a nullable `subtype`) in the vocabulary of the format that
Result Provenance names in `dataset_artifact_format`.
