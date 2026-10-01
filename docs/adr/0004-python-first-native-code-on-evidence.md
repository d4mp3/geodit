# ADR 0004: Python first; native code only on profiler evidence

Status: accepted

Python remains the implementation language of the engine, CLI and integration
layers, and heavy work is delegated to existing native engines (GDAL, GEOS,
PROJ, and later Arrow, DuckDB or PostGIS). A component may be rewritten in Rust
or another native language only when a committed benchmark and a profile show
that a hotspot in project-controlled code dominates total operation time, and
when a better algorithm, less data movement, pushdown, batching or an existing
native library cannot remove it.

This rules out a Python-to-Rust rewrite. A rewrite of our own code does not
help when I/O and GEOS dominate the runtime, while it would cost the GIS
ecosystem and the speed of writing Rules. Rust stays reserved for isolated
performance-critical components and possible browser-side (WASM) execution.
