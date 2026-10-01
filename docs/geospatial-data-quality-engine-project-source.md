# Geospatial Data Quality Engine — Project Source

> **Historical source material, not maintained.** Where it conflicts with `CONTEXT.md`, `docs/adr/` or `standards.md`, those win.

> Status: dokument kierunkowy / living architecture document
> Główny język: Python
> Docelowa forma: CLI + biblioteka + API + aplikacja webowa
> Rust: opcjonalny backend wydajnościowy w późniejszej fazie, nie fundament pierwszej wersji

---

# 1. Cel dokumentu

Ten dokument jest głównym punktem odniesienia dla rozwoju projektu walidatora danych przestrzennych.

Ma służyć jednocześnie jako:

- źródło kierunku architektonicznego,
- dokument kontekstowy dla modeli LLM i agentów programistycznych,
- roadmapa rozwoju produktu,
- zbiór zasad projektowych,
- miejsce zapisywania najważniejszych decyzji,
- ochrona przed przypadkowym rozrostem architektury i przedwczesną optymalizacją.

Projekt nie powinien być traktowany wyłącznie jako:

> „CLI do sprawdzania plików GeoPackage”.

Docelowo ma być rozwijany jako:

> **Geospatial Data Quality Engine** — rozszerzalny silnik do deklaratywnej walidacji danych przestrzennych pochodzących z plików, baz danych, storage i źródeł sieciowych.

---

# 2. Wizja produktu

Użytkownik powinien móc zdefiniować zestaw wymagań dotyczących danych przestrzennych, a następnie zastosować ten sam kontrakt walidacyjny niezależnie od tego, gdzie znajdują się dane.

Przykładowo:

```bash
geolint validate buildings.gpkg --contract buildings.yaml
```

```bash
geolint validate buildings.parquet --contract buildings.yaml
```

```bash
geolint validate \
  "postgresql://..." \
  --table public.buildings \
  --contract buildings.yaml
```

```bash
geolint validate \
  "https://example.org/data/buildings.parquet" \
  --contract buildings.yaml
```

W przyszłości ten sam silnik powinien obsługiwać:

```text
CLI
CI/CD
Python API
REST API
Web UI
scheduled validation jobs
dataset monitoring
data-quality dashboards
```

Najważniejszą właściwością produktu ma być to, że:

```text
reguła walidacji opisuje CO należy sprawdzić,
a backend wykonawczy decyduje JAK najefektywniej to sprawdzić.
```

---

# 3. Główne założenia

## 3.1. Python pozostaje głównym językiem

Python jest obecnie najlepszym punktem wyjścia ze względu na:

- dojrzały ekosystem GIS,
- łatwą integrację z GDAL/GEOS/PROJ,
- Shapely,
- GeoPandas,
- PyArrow,
- DuckDB,
- PostgreSQL/PostGIS,
- szybkość rozwijania nowych reguł,
- prostotę tworzenia CLI i API,
- łatwe testowanie,
- dużą dostępność developerów i bibliotek.

Python powinien jednak pełnić głównie rolę:

```text
orchestratora
rule engine
planner
API layer
integration layer
```

Ciężkie operacje powinny być delegowane do silników natywnych, kiedy jest to możliwe:

```text
Shapely / GEOS
GDAL
PyArrow
DuckDB
PostgreSQL/PostGIS
w przyszłości Rust
```

---

# 4. Najważniejsza decyzja architektoniczna

Projekt nie może być zbudowany wokół założenia:

```python
def validate(data: GeoDataFrame):
    ...
```

`GeoDataFrame` może być jednym z obsługiwanych sposobów reprezentacji danych, ale nie powinien stać się centralnym kontraktem całej aplikacji.

Powód:

```text
GeoPackage
GeoParquet
PostGIS
DuckDB
FlatGeobuf
HTTP
S3
OGC API Features
```

mają inne właściwości dotyczące:

- sposobu dostępu,
- filtrowania,
- batchowania,
- pushdown,
- streamingu,
- random access,
- pamięci,
- równoległości.

Centralną abstrakcją powinna być warstwa źródła danych i logicznego zbioru danych.

---

# 5. Docelowy model architektury

```text
                         ┌──────────────────────────┐
                         │   Validation Contract    │
                         │ YAML / JSON / Python API │
                         └─────────────┬────────────┘
                                       │
                                       ▼
                         ┌──────────────────────────┐
                         │      Rule Registry       │
                         │ parsing / normalization  │
                         └─────────────┬────────────┘
                                       │
                                       ▼
                         ┌──────────────────────────┐
                         │    Validation Planner    │
                         │  rule → execution plan   │
                         └─────────────┬────────────┘
                                       │
                         ┌─────────────┴─────────────┐
                         │                           │
                         ▼                           ▼
              ┌────────────────────┐      ┌────────────────────┐
              │    Data Sources    │      │ Execution Backends │
              ├────────────────────┤      ├────────────────────┤
              │ GeoPackage         │      │ Python/Shapely     │
              │ GeoParquet         │      │ Arrow              │
              │ FlatGeobuf         │      │ DuckDB             │
              │ DuckDB             │      │ PostGIS            │
              │ PostGIS            │      │ Native/Rust later  │
              │ HTTP               │      └──────────┬─────────┘
              │ S3/Object Storage  │                 │
              └──────────┬─────────┘                 │
                         └──────────────┬─────────────┘
                                        ▼
                              ┌──────────────────┐
                              │   Diagnostics    │
                              │ canonical model  │
                              └────────┬─────────┘
                                       │
                   ┌───────────────────┼────────────────────┐
                   ▼                   ▼                    ▼
                 CLI               JSON/HTML              API
                                                            │
                                                            ▼
                                                       Web UI
                                                       MapLibre
```

---

# 6. Warstwa DataSource

## 6.1. Cel

`DataSource` odpowiada za dostęp do danych.

Nie powinien odpowiadać za semantykę reguł walidacyjnych.

Minimalny koncept:

```python
class DataSource(Protocol):
    def inspect(self) -> DatasetMetadata:
        ...

    def layers(self) -> Sequence[LayerMetadata]:
        ...

    def scan(
        self,
        *,
        layer: str | None = None,
        columns: Sequence[str] | None = None,
        bbox: BBox | None = None,
        batch_size: int | None = None,
    ) -> Iterator[RecordBatch]:
        ...
```

Interfejs może ewoluować. Nie należy implementować go dosłownie bez analizy konkretnego kodu.

## 6.2. Planowane adaptery

Pierwsze źródła:

```text
GeoPackageSource
GeoParquetSource
```

Następnie:

```text
DuckDBSource
PostGISSource
```

Później:

```text
FlatGeobufSource
HttpSource
ObjectStorageSource
```

Dalsze opcje:

```text
OGC API Features
WFS
cloud-native geospatial formats
inne źródła bazodanowe
```

## 6.3. Zasada

Adapter ma umożliwiać wykonanie tylko takiej ilości pracy, jaka jest konieczna.

Przykład:

Reguła:

```text
building_id must not be null
```

dla PostGIS nie powinna powodować:

```sql
SELECT *
FROM buildings;
```

i ładowania całej tabeli do RAM.

Preferowane zachowanie:

```sql
SELECT COUNT(*)
FROM buildings
WHERE building_id IS NULL;
```

---

# 7. Warstwa Dataset / Record Batch

Docelowo należy unikać architektury zakładającej, że cały dataset znajduje się w pamięci.

Preferowany model:

```text
dataset
  ↓
batches
  ↓
validation
```

Przykład:

```text
10 000 000 rekordów

batch 1: 100 000
batch 2: 100 000
...
batch 100
```

Naturalnym kandydatem na wspólną reprezentację danych tablicowych jest Apache Arrow.

Dla geometrii należy obserwować i stopniowo wdrażać standardy GeoArrow.

Nie oznacza to wymogu natychmiastowego przepisania całej aplikacji na Arrow.

Strategia:

```text
obecny model
    ↓
wydzielenie interfejsów
    ↓
batch processing
    ↓
Arrow jako coraz ważniejsza reprezentacja wymiany danych
```

---

# 8. Validation Contract

Kontrakt walidacyjny jest jednym z najważniejszych elementów produktu.

Powinien być:

- czytelny dla człowieka,
- wersjonowalny,
- stabilny,
- deklaratywny,
- niezależny od backendu,
- możliwy do wygenerowania programowo,
- możliwy do walidacji przez JSON Schema lub podobny mechanizm.

Przykład koncepcyjny:

```yaml
version: 1

dataset:
  geometry_type: Polygon
  crs: EPSG:2180

rules:
  - id: building-id-required
    field: building_id
    check: not_null
    severity: error

  - id: valid-status
    field: status
    check: enum
    values:
      - planned
      - constructed
      - demolished

  - id: geometry-valid
    geometry:
      check: valid

  - id: inside-boundary
    geometry:
      check: within
      dataset: municipality_boundary
```

Kontrakt opisuje:

```text
WHAT
```

Nie powinien zawierać informacji typu:

```text
wykonaj to przez DuckDB
wykonaj to przez Shapely
wykonaj to przez PostGIS
```

To jest odpowiedzialność plannera.

---

# 9. Rule Registry zamiast rozrastającego się if/elif

Należy unikać architektury:

```python
if rule.type == "not_null":
    ...
elif rule.type == "enum":
    ...
elif rule.type == "geometry_valid":
    ...
elif rule.type == "within":
    ...
```

Przy kilkudziesięciu lub kilkuset regułach stanie się to trudne do utrzymania.

Preferowany model:

```text
Rule definition
      │
      ▼
Rule Registry
      │
      ├── NotNullRule
      ├── EnumRule
      ├── GeometryValidRule
      ├── WithinRule
      ├── UniqueRule
      └── ForeignKeyRule
```

Przykład koncepcyjny:

```python
RULES = {
    "not_null": NotNullRule,
    "enum": EnumRule,
    "geometry_valid": GeometryValidRule,
}
```

Docelowo system powinien pozwalać na rozszerzanie zestawu reguł bez modyfikowania centralnej funkcji walidującej.

---

# 10. Execution Backend

Jedna reguła może być wykonywana przez różne technologie.

Przykład:

```text
NOT NULL
```

może być sprawdzane przez:

```text
Arrow
DuckDB
PostgreSQL
Python
```

`GeometryValid` może być wykonane przez:

```text
GEOS/Shapely
PostGIS
DuckDB Spatial
w przyszłości Rust/native backend
```

Potrzebna jest abstrakcja backendu wykonawczego.

Przykład koncepcyjny:

```python
class ExecutionBackend(Protocol):
    def supports(
        self,
        rule: Rule,
        source: DataSource,
    ) -> bool:
        ...

    def execute(
        self,
        rule: Rule,
        source: DataSource,
        context: ValidationContext,
    ) -> ValidationResult:
        ...
```

---

# 11. Validation Planner

Planner jest elementem, który docelowo może wyróżnić projekt od prostych walidatorów.

Jego zadaniem jest wybranie najlepszego sposobu wykonania reguły.

Przykład:

```text
Source: PostGIS
Rule: not_null
```

Planner:

```text
→ wykonaj SQL pushdown
```

---

```text
Source: GeoParquet
Rule: enum
```

Planner:

```text
→ DuckDB albo Arrow compute
```

---

```text
Source: GeoPackage
Rule: geometry_valid
```

Planner:

```text
→ GDAL/Pyogrio + Shapely/GEOS
```

W pierwszych wersjach planner może być prostą deterministyczną tabelą decyzji.

Nie należy zaczynać od skomplikowanego cost-based optimizer.

---

# 12. Pushdown

Pushdown powinien być jednym z głównych mechanizmów optymalizacyjnych.

Zamiast:

```text
source
  ↓
load everything
  ↓
Python
  ↓
validate
```

preferowane:

```text
source
  ↓
filter / projection / aggregation
  ↓
minimal result
  ↓
validator
```

Rodzaje pushdown:

```text
column projection
row filtering
bbox filtering
aggregation
null checks
uniqueness checks
foreign-key checks
simple predicates
```

Przykład dla PostGIS:

```sql
SELECT id
FROM buildings
WHERE geometry IS NULL;
```

Przykład dla DuckDB:

```sql
SELECT COUNT(*)
FROM read_parquet('buildings.parquet')
WHERE building_id IS NULL;
```

---

# 13. Diagnostyka jako stabilny model domenowy

Każda reguła powinna zwracać wynik w tym samym modelu diagnostycznym.

Przykład:

```python
Diagnostic(
    rule_id="geometry-valid",
    severity=Severity.ERROR,
    code="invalid_geometry",
    message="Geometry contains a self-intersection.",
    feature_id="12345",
    location=...,
    metadata={...},
)
```

Model diagnostyczny powinien być niezależny od:

```text
CLI
HTML
JSON
Web UI
backendu wykonawczego
```

Dzięki temu:

```text
Validation Engine
        ↓
canonical diagnostics
        ↓
CLI / JSON / HTML / Web / CI
```

---

# 14. Severity

Przykładowe poziomy:

```text
info
warning
error
fatal
```

Nie należy mieszać:

```text
severity
```

z:

```text
czy proces CLI kończy się exit code != 0
```

To powinny być dwa osobne koncepty.

Przykład:

```yaml
policy:
  fail_on:
    - error
    - fatal
```

---

# 15. Raportowanie

Minimalne formaty wynikowe:

```text
terminal
JSON
```

Następnie:

```text
HTML
GeoJSON
GeoParquet z błędnymi obiektami
```

Docelowo:

```text
database/report store
web dashboard
history
comparison between validation runs
```

Raport powinien zawierać co najmniej:

```text
dataset
source
validation contract version
timestamp
duration
rules executed
rules skipped
errors
warnings
feature count
backend used
execution metrics
```

---

# 16. CLI

CLI pozostaje pierwszym i podstawowym interfejsem produktu.

Przykładowy kierunek:

```bash
geolint validate data.gpkg
```

```bash
geolint validate data.parquet --contract contract.yaml
```

```bash
geolint inspect data.gpkg
```

```bash
geolint rules list
```

```bash
geolint contract validate contract.yaml
```

```bash
geolint benchmark data.parquet
```

CLI powinno nadawać się do używania:

```text
lokalnie
w shell script
w Dockerze
w CI/CD
w Kubernetes Job
```

Zasady:

```text
deterministyczne exit codes
machine-readable output
brak interaktywnych pytań w trybie CI
czytelne stderr/stdout
stabilne flagi
```

---

# 17. Python API

Silnik CLI nie może być nierozłącznie związany z parserem argumentów.

Preferowana relacja:

```text
CLI
 ↓
Application Service
 ↓
Validation Engine
```

a nie:

```text
Validation Engine
      ↓
Typer/Click
```

Przykładowe użycie biblioteki:

```python
from geolint import validate

result = validate(
    source="buildings.parquet",
    contract="buildings.yaml",
)
```

CLI powinno być cienką warstwą nad tym API.

---

# 18. Web API

Web API powinno powstać dopiero po ustabilizowaniu:

```text
DataSource
Validation Contract
Validation Engine
Diagnostics
```

Dobrym naturalnym wyborem dla Pythonowego projektu jest FastAPI lub podobny framework ASGI.

API nie powinno implementować oddzielnego walidatora.

Ma uruchamiać ten sam application layer, którego używa CLI.

```text
CLI ────────┐
            ▼
       Application
            ▲
REST API ───┘
```

---

# 19. Web UI

Frontend:

```text
TypeScript
React lub inny framework komponentowy
MapLibre GL JS
```

MapLibre odpowiada za:

```text
renderowanie mapy
warstwy
style
interakcje
zoom
wybieranie obiektów
```

Nie należy przepisywać warstwy mapowej do Rust/WASM bez konkretnego, zmierzonego problemu.

Web UI powinno przede wszystkim służyć do:

```text
upload / wskazanie datasetu
wybór kontraktu
uruchomienie walidacji
podgląd postępu
analiza raportu
filtrowanie błędów
podgląd błędnych geometrii na mapie
historia uruchomień
```

Przykładowy ekran:

```text
Dataset: buildings.parquet

Features:        8 412 992
Errors:              1 328
Warnings:              422
Duration:            18.4 s

Schema          PASS
CRS             PASS
Attributes      FAIL
Geometry        FAIL
Topology        PASS
```

Kliknięcie błędu:

```text
Rule: geometry-valid
Feature ID: 812291
Problem: self-intersection
```

Mapa automatycznie pokazuje obiekt.

---

# 20. WASM

WASM nie jest zamiennikiem TypeScriptu.

Mentalny model:

```text
TypeScript / UI
      │
      ├── MapLibre → renderowanie
      │
      └── WASM → ciężkie obliczenia CPU
```

Potencjalne przyszłe zastosowania WASM:

```text
lokalne parsowanie danych
lokalna walidacja
GeoArrow
geometry algorithms
simplification
coordinate transforms
przetwarzanie plików bez wysyłania ich na serwer
```

Ciekawy długoterminowy scenariusz:

```text
Browser
   │
   ├── TypeScript
   ├── MapLibre
   └── Rust/WASM
          │
          ▼
    validation of local file
```

Dzięki temu użytkownik mógłby zweryfikować część danych bez uploadowania dużego pliku.

Nie jest to jednak priorytet pierwszych wersji.

---

# 21. Rust

Rust nie jest obecnie celem migracji.

Nie planujemy:

```text
rewrite Python → Rust
```

Strategia:

```text
Python first
    ↓
benchmarks
    ↓
profiling
    ↓
identification of hot paths
    ↓
native optimization
    ↓
Rust only when justified
```

Rust może zostać wykorzystany do:

```text
CPU-heavy geometry algorithms
parallel processing
fast parsers
GeoArrow operations
WASM
high-performance native extensions
standalone binary components
```

Integracja z Pythonem może w przyszłości odbywać się np. przez PyO3/maturin.

---

# 22. Warunek wejścia w Rust

Nie wolno proponować przepisania modułu do Rust tylko dlatego, że:

```text
Rust jest szybszy
```

Migrację konkretnego elementu należy rozważyć dopiero wtedy, gdy spełnione są warunki:

```text
1. istnieje benchmark,
2. istnieje profiler pokazujący hotspot,
3. koszt jest w kodzie kontrolowanym przez projekt,
4. problemu nie da się łatwiej rozwiązać przez:
   - lepszy algorytm,
   - pushdown,
   - batch processing,
   - DuckDB,
   - PostGIS,
   - Shapely/GEOS,
   - PyArrow,
5. poprawa będzie istotna dla całkowitego czasu operacji.
```

Przykład złej optymalizacji:

```text
Python validation logic:   2 s
GDAL I/O:                 40 s
GEOS operations:          35 s
```

Przepisanie Python logic:

```text
2.0 s → 0.2 s
```

nie rozwiązuje realnego problemu:

```text
77 s → 75.2 s
```

---

# 23. Benchmark Suite

Benchmarki są częścią produktu, a nie jednorazowym eksperymentem.

Należy przygotować kontrolowane datasety:

```text
10k features
100k features
1M features
10M features
```

Typy danych:

```text
Point
LineString
Polygon
MultiPolygon
```

Formaty:

```text
GeoPackage
GeoParquet
PostGIS
DuckDB
```

Później:

```text
HTTP GeoParquet
Object Storage
FlatGeobuf
```

Mierzone wartości:

```text
wall time
CPU time
peak RAM
I/O
features/sec
startup time
result serialization time
```

Benchmarki powinny obejmować osobno:

```text
I/O
schema validation
attribute validation
geometry validation
spatial relationships
topology-like checks
report generation
```

---

# 24. Profilowanie

Nie optymalizujemy „na oko”.

Proces:

```text
benchmark
   ↓
profile
   ↓
identify bottleneck
   ↓
change
   ↓
benchmark again
```

Wyniki optymalizacji należy dokumentować.

Przykład wpisu:

```text
Before:
GeoParquet / 10M features / not_null
42.3 s
6.2 GB RAM

After DuckDB pushdown:
4.8 s
480 MB RAM
```

To jest wartościowsze niż ogólne stwierdzenie:

```text
now it is faster
```

---

# 25. Klasy reguł

Pierwszy stabilny zestaw powinien skupiać się na regułach powszechnych.

## Schema

```text
required field
forbidden field
field type
geometry column exists
CRS
geometry type
```

## Attribute

```text
not null
enum
regex
min/max
range
unique
length
expression
```

## Geometry

```text
geometry not null
geometry valid
geometry type
empty geometry
Z/M requirements
bbox
```

## Relational

```text
foreign key
reference exists
unique across dataset
```

## Spatial

```text
within
contains
intersects
touches
disjoint
distance
```

## Dataset-level

```text
feature count
duplicate geometry
extent
allowed CRS
allowed geometry types
```

Bardziej zaawansowane reguły topologiczne powinny wejść później.

---

# 26. Plugin architecture

Nie należy budować rozbudowanego systemu pluginów na początku.

Najpierw wewnętrzne interfejsy:

```text
DataSource
Rule
ExecutionBackend
Reporter
```

Jeżeli okażą się stabilne, można udostępnić mechanizm pluginów.

Potencjalnie:

```text
geolint-postgis
geolint-s3
geolint-enterprise-rules
```

Plugin API powinno powstać dopiero po wykorzystaniu tych interfejsów przez kilka własnych implementacji.

Zasada:

> Najpierw udowodnij abstrakcję wewnątrz projektu, potem publikuj ją jako extension API.

---

# 27. Obsługa HTTP

HTTP jest transportem, a nie formatem GIS.

Rozróżniamy:

```text
transport
format
```

Przykłady:

```text
HTTP + GeoParquet
HTTP + FlatGeobuf
HTTP + GeoJSON
S3 + GeoParquet
local filesystem + GeoPackage
```

Warstwa transportowa i parser formatu powinny być rozdzielone, jeśli architektura zacznie tego wymagać.

Nie należy jednak budować tej abstrakcji wcześniej niż potrzebuje jej przynajmniej kilka realnych implementacji.

---

# 28. DuckDB

DuckDB powinien być traktowany jako jeden z głównych execution backendów.

Szczególnie dobrze nadaje się do:

```text
GeoParquet
dużych danych tablicowych
projection
filtering
aggregations
null checks
uniqueness
simple relational validations
```

Może również pełnić rolę:

```text
local query engine
temporary analytical engine
bridge between files and SQL
```

Nie powinien jednak stać się jedynym sposobem wykonywania walidacji.

---

# 29. PostGIS

Dla danych znajdujących się w PostgreSQL/PostGIS należy maksymalnie wykorzystywać bazę.

Preferowane:

```text
query pushdown
ST_IsValid
ST_Within
ST_Intersects
constraints
indexes
aggregations
```

Niepreferowane:

```text
SELECT *
→ transfer przez sieć
→ GeoPandas
→ lokalna walidacja
```

jeżeli tę samą regułę można bezpiecznie i jednoznacznie wykonać w bazie.

Planner powinien w przyszłości potrafić wybierać PostGIS jako backend reguły.

---

# 30. GeoPackage

GeoPackage pozostaje ważnym formatem wejściowym.

Pierwszy etap powinien wspierać go bardzo dobrze, ale nie wolno projektować całej architektury wokół ograniczeń GPKG.

Ważne aspekty:

```text
wiele warstw
metadata
geometry type
CRS
SQLite
indexes
large files
```

---

# 31. GeoParquet

GeoParquet powinien być traktowany jako format pierwszej klasy.

Powody architektoniczne:

```text
columnar storage
cloud friendliness
Arrow ecosystem
DuckDB compatibility
efficient analytical workloads
```

GeoParquet jest szczególnie istotny dla kierunku:

```text
GIS validation
        ↓
geospatial data engineering
```

---

# 32. Arrow / GeoArrow

Arrow powinien być rozważany jako przyszły wspólny język wymiany danych pomiędzy komponentami.

Możliwy kierunek:

```text
GeoPackage ──┐
PostGIS ─────┼──► RecordBatch / Arrow ──► Engine
GeoParquet ──┤
DuckDB ──────┘
```

Korzyści:

```text
batch processing
columnar operations
mniej konwersji
łatwiejsza integracja z silnikami natywnymi
potencjalne zero-copy
łatwiejsza integracja Python ↔ Rust ↔ WASM
```

Nie jest to jednak powód do natychmiastowej migracji całego modelu danych.

---

# 33. Operacje na dużych datasetach

Projekt musi zakładać, że dataset może być większy niż RAM.

Zakazane założenie:

```text
dataset zawsze zmieści się w pamięci
```

Preferowane mechanizmy:

```text
streaming
batching
lazy reads
projection
pushdown
spatial filtering
database execution
temporary spill-to-disk where needed
```

Każda nowa reguła powinna być oceniona pod kątem:

```text
czy wymaga całego datasetu?
czy może działać per batch?
czy wymaga globalnego stanu?
czy można ją wykonać w źródle?
```

---

# 34. Typy reguł pod kątem wykonania

## Row-local

Można wykonywać niezależnie dla rekordów:

```text
not_null
enum
regex
range
geometry_valid
geometry_type
```

Łatwe do batchowania.

## Dataset-global

Wymagają informacji o całym zbiorze:

```text
unique
duplicate geometry
feature count
```

Mogą wymagać:

```text
SQL
DuckDB
hash set
external sorting
temporary database
```

## Cross-dataset

```text
foreign key
within boundary
reference exists
```

Wymagają drugiego datasetu.

## Spatial-neighborhood

```text
overlap
minimum distance
topology
```

Wymagają indeksów przestrzennych lub wyspecjalizowanego backendu.

Planner powinien znać te różnice.

---

# 35. Concurrency

Nie należy automatycznie dodawać multiprocessing do każdej walidacji.

Najpierw określamy, gdzie faktycznie wykonywana jest praca.

Przykładowo:

```text
Python loop → potencjalny problem
GEOS vectorized → native
DuckDB → własny execution engine
PostgreSQL → serwer bazy
GDAL → zależnie od operacji
```

Concurrency powinno wynikać z benchmarków.

---

# 36. Web jako produkt, nie osobny projekt

Web UI nie może prowadzić do powstania:

```text
CLI validator
+
web validator
```

To ma być:

```text
Validation Engine
       │
       ├── CLI
       ├── API
       └── Web
```

Każda reguła powinna być dostępna wszędzie bez duplikowania implementacji.

---

# 37. Historia walidacji

Wersja webowa powinna docelowo przechowywać:

```text
validation run ID
dataset identity
contract version/hash
start time
end time
status
metrics
diagnostic summary
artifacts
engine version
```

Pozwoli to odpowiedzieć:

```text
czy jakość datasetu poprawia się?
kiedy pojawił się nowy błąd?
która wersja danych go wprowadziła?
```

---

# 38. CI/CD

CLI musi być projektowane jako narzędzie CI od początku.

Przykład:

```yaml
- name: Validate GIS dataset
  run: |
    geolint validate data/buildings.parquet \
      --contract contracts/buildings.yaml \
      --output report.json
```

Exit code powinien umożliwiać blokowanie pipeline.

Docelowo raport może być publikowany jako artifact.

---

# 39. Containerization

Projekt powinien mieć oficjalny image OCI/Docker.

Przykład:

```bash
docker run --rm \
  -v "$PWD:/data" \
  geolint/geolint \
  validate /data/buildings.gpkg
```

Image powinien być możliwie:

```text
reproducible
non-root
small enough
versioned
```

Ale nie należy poświęcać funkcjonalności GIS wyłącznie w celu minimalizacji rozmiaru obrazu.

---

# 40. API stabilności

Warto zdefiniować poziomy stabilności:

```text
public
experimental
internal
```

Przykład:

```text
CLI basic commands           public
Validation Contract v1       public
Python internal planner      internal
Rust backend                 experimental
plugin API                   experimental
```

Chroni to projekt przed koniecznością utrzymywania każdego wewnętrznego interfejsu jako publicznego API.

---

# 41. Versioning Validation Contract

Kontrakt powinien mieć wersję niezależną od wersji aplikacji.

Przykład:

```yaml
version: 1
```

Dzięki temu:

```text
geolint 2.4
```

może nadal wykonywać:

```text
contract schema v1
```

W przyszłości można wprowadzić:

```text
contract v2
```

bez łamania istniejących konfiguracji.

---

# 42. Security

Szczególnej uwagi wymagają źródła:

```text
PostGIS
HTTP
S3
remote files
uploaded files
```

Należy uwzględnić:

```text
credentials
secret handling
SSRF
path traversal
malicious archives/files
resource exhaustion
SQL injection
unsafe URLs
temporary files
file size limits
timeouts
```

Nigdy nie należy tworzyć SQL przez bezpośrednie składanie niezaufanych wartości użytkownika.

Web backend powinien traktować wszystkie uploadowane datasety jako niezaufane.

---

# 43. Observability

W późniejszej fazie API/web powinno mierzyć:

```text
validation duration
dataset size
features processed
errors generated
backend selected
memory usage
queue time
failure reason
```

Logi powinny zawierać:

```text
run_id
dataset_id
rule_id
backend
duration
status
```

To pozwoli analizować zarówno awarie, jak i realne bottlenecki.

---

# 44. AI w produkcie

AI może być rozszerzeniem systemu, ale nie silnikiem determinującym wynik walidacji.

Dobry model:

```text
User requirement
      ↓
LLM
      ↓
Validation Contract
      ↓
deterministic engine
      ↓
Diagnostics
```

Przykład:

Użytkownik:

```text
Każdy budynek musi mieć building_id,
geometria musi być poprawna,
status może mieć trzy wartości,
a wszystkie budynki muszą leżeć w granicy gminy.
```

LLM może wygenerować kontrakt YAML.

Silnik deterministycznie sprawdza dane.

AI może również:

```text
wyjaśniać błędy
proponować reguły
generować kontrakty
porównywać raporty
tworzyć podsumowania
```

AI nie powinno zastępować:

```text
ST_IsValid
constraint checking
spatial predicates
schema validation
```

---

# 45. Roadmapa techniczna

## Faza 0 — uporządkowanie obecnego kodu

Cel:

> Oddzielić obecny działający validator od szczegółów CLI i przygotować kod na dalszą rozbudowę.

Zakres:

```text
wydzielenie modeli domenowych
Rule
Diagnostic
ValidationResult
Severity

oddzielenie CLI od engine
likwidacja dużych bloków if/elif
Rule Registry
testy obecnego zachowania
```

Nie zmieniamy jeszcze radykalnie modelu danych.

---

## Faza 1 — stabilny Validation Contract

Cel:

> Jeden deklaratywny język opisu reguł.

Zakres:

```text
YAML/JSON
schema contractu
version: 1
rule IDs
severity
dataset metadata
rules
reference datasets
contract validation
```

Efekt:

```bash
geolint contract validate contract.yaml
```

---

## Faza 2 — DataSource

Cel:

> Odłączyć validation engine od konkretnego formatu pliku.

Pierwsze adaptery:

```text
GeoPackageSource
GeoParquetSource
```

Validation Engine powinien przestać wiedzieć:

```text
czy dane pochodzą z GPKG czy Parquet
```

tam, gdzie nie jest to konieczne.

---

## Faza 3 — batch processing

Cel:

> Duże datasety nie muszą mieścić się w RAM.

Zakres:

```text
record batches
projection
batch size
streaming diagnostics
memory benchmarks
```

W tym momencie warto poważnie rozważyć Arrow jako jeden z modeli wymiany danych.

---

## Faza 4 — DuckDB backend

Cel:

> Wykonywać część reguł bez ładowania danych do Pythona.

Pierwsze reguły:

```text
not_null
enum
range
unique
feature_count
```

Wprowadzić:

```text
ExecutionBackend
```

---

## Faza 5 — PostGIS source + backend

Cel:

> Walidować duże zbiory bez eksportowania ich z bazy.

Zakres:

```text
PostGISSource
SQL pushdown
safe query generation
ST_IsValid
ST_Within
ST_Intersects
indexes awareness
```

---

## Faza 6 — Validation Planner

Cel:

> Automatyczny wybór sposobu wykonania reguły.

Pierwsza implementacja:

```text
rule + source + capabilities
             ↓
          backend
```

Nie budujemy jeszcze optimizer cost model.

---

## Faza 7 — raporty

Zakres:

```text
JSON
HTML
GeoJSON
GeoParquet diagnostics
metrics
execution details
```

Raport HTML powinien być możliwy do otwarcia bez uruchamiania serwera.

---

## Faza 8 — HTTP i object storage

Zakres:

```text
HTTP GeoParquet
HTTP FlatGeobuf
S3-compatible storage
credentials
timeouts
range requests where possible
```

---

## Faza 9 — REST API

Zakres:

```text
FastAPI
validation jobs
upload/reference source
status
results
artifacts
```

Na początku możliwe synchroniczne uruchomienia dla małych datasetów.

Dla większych:

```text
job queue
worker
artifact storage
```

---

## Faza 10 — Web UI

Zakres:

```text
TypeScript
MapLibre
upload
dataset selection
contract editor
validation execution
report viewer
error filtering
map visualization
```

---

## Faza 11 — historia i dashboard

Zakres:

```text
projects
datasets
validation runs
trend of errors
comparison
auditability
```

---

## Faza 12 — Rust hot paths

Uruchamiana tylko wtedy, gdy benchmarki ją uzasadniają.

Możliwe kierunki:

```text
PyO3 native module
GeoArrow
geometry algorithms
parallel validation
WASM
```

---

# 46. Kryteria ukończenia kolejnych etapów

Każdy etap powinien zakończyć się działającym artefaktem.

Przykładowo:

```text
Faza 1
→ documented contract v1
→ parser
→ schema validation
→ tests

Faza 2
→ GPKG i GeoParquet przechodzą przez ten sam engine

Faza 3
→ 10M rekordów bez OOM

Faza 4
→ benchmark pokazujący korzyść DuckDB

Faza 5
→ PostGIS validation bez pełnego transferu datasetu

Faza 6
→ planner wybiera backend

Faza 7
→ standalone HTML report

Faza 9
→ ten sam engine działa przez HTTP API

Faza 10
→ błędy można analizować na mapie
```

---

# 47. Testing Strategy

Warstwy testów:

```text
unit
contract
integration
end-to-end
performance
regression
```

## Unit

```text
Rule parsing
rule semantics
Diagnostic
planner decisions
```

## Contract tests

Każdy DataSource powinien spełniać ten sam zestaw zachowań.

Przykład:

```text
GeoPackageSource
GeoParquetSource
PostGISSource
```

muszą przechodzić wspólny suite testów DataSource.

Analogicznie:

```text
DuckDBBackend
PostGISBackend
PythonBackend
```

dla ExecutionBackend.

## Integration

Realne:

```text
GeoPackage
GeoParquet
DuckDB
PostGIS
```

## E2E

```bash
geolint validate ...
```

i weryfikacja:

```text
exit code
JSON
diagnostics
report
```

---

# 48. Test datasets

Repozytorium powinno posiadać małe deterministyczne datasety zawierające:

```text
valid data
null values
invalid geometry
wrong CRS
wrong geometry type
duplicates
foreign-key error
spatial relationship error
```

Dzięki temu każdy backend może być porównywany na tych samych danych.

---

# 49. Performance regression tests

Nie wszystkie benchmarki powinny blokować CI.

Można rozdzielić:

```text
CI
→ correctness

nightly / manual
→ performance
```

Dla kluczowych operacji warto jednak przechowywać historię wyników.

---

# 50. Suggested package structure

Kierunek, nie bezwzględny wymóg:

```text
src/geolint/

    domain/
        rules/
        diagnostics.py
        contract.py
        dataset.py

    application/
        validate.py
        planner.py
        services.py

    sources/
        base.py
        geopackage.py
        geoparquet.py
        postgis.py
        duckdb.py
        http.py

    backends/
        base.py
        python.py
        duckdb.py
        postgis.py
        native.py

    reporters/
        terminal.py
        json.py
        html.py
        geojson.py

    cli/
        app.py
        commands/

    api/
        ...

    infrastructure/
        ...

tests/
benchmarks/
docs/
contracts/
```

Nie należy tworzyć pustych warstw tylko dlatego, że są pokazane w tym dokumencie.

Struktura ma wynikać z realnych odpowiedzialności kodu.

---

# 51. Dependency Direction

Preferowana zależność:

```text
CLI
API
Reporters
Sources
Backends
      ↓
Application
      ↓
Domain
```

Domain nie powinien importować:

```text
Typer
FastAPI
SQLAlchemy
MapLibre
```

Logika domenowa powinna być możliwa do testowania bez infrastruktury.

---

# 52. Non-goals pierwszych wersji

Nie robimy od razu:

```text
pełnego GIS desktop
QGIS replacement
distributed Spark engine
real-time streaming platform
własnego spatial database
własnego rendering engine
własnego geometry kernel
pełnego topological GIS
Rust rewrite
microservices
Kubernetes-only architecture
AI-first validation
```

---

# 53. Monolith first

Backend webowy powinien zacząć jako modularny monolit.

Nie:

```text
API service
validation service
report service
storage service
auth service
worker service
```

od pierwszego dnia.

Preferowane:

```text
modular application
        │
        ├── API
        ├── engine
        ├── workers
        └── persistence
```

Granice można później wydzielić, jeśli wystąpi realna potrzeba skalowania lub organizacyjna.

---

# 54. Packaging

Docelowe sposoby dystrybucji:

```text
pip / uv
standalone container
possibly standalone binary later
```

CLI powinno być proste do zainstalowania:

```bash
uv tool install geolint
```

lub:

```bash
pipx install geolint
```

Nazwa komendy i package name mogą oczywiście ulec zmianie.

---

# 55. Developer Experience

Projekt powinien być atrakcyjny również dla osób tworzących własne reguły.

Dobre DX oznacza:

```text
clear errors
good type hints
small public API
examples
sample datasets
documentation
predictable contracts
```

Dodanie reguły nie powinno wymagać modyfikowania dziesięciu centralnych plików.

---

# 56. Dokumentacja

Docelowa dokumentacja:

```text
Getting Started
CLI Reference
Validation Contract
Rule Catalog
Data Sources
Execution Backends
Python API
CI/CD
Performance
Architecture
Plugin Development
```

Każda reguła powinna posiadać:

```text
description
configuration
examples
supported backends
limitations
diagnostic codes
```

---

# 57. ADR — Architecture Decision Records

Duże decyzje zapisujemy jako ADR.

Przykłady:

```text
ADR-001 Python remains primary language
ADR-002 Validation Contract is backend-independent
ADR-003 DataSource abstraction
ADR-004 Arrow adoption
ADR-005 DuckDB execution backend
ADR-006 PostGIS pushdown
ADR-007 Web frontend uses TypeScript + MapLibre
ADR-008 Rust optimization policy
```

Template:

```markdown
# ADR-XXX: Title

## Status
Accepted / Proposed / Superseded

## Context

## Decision

## Consequences

## Alternatives considered
```

LLM nie powinien arbitralnie zmieniać zaakceptowanych ADR bez jawnego powodu.

---

# 58. Zasada „measure before optimize”

To jedna z nadrzędnych zasad projektu.

```text
No benchmark
    ↓
No performance claim
```

oraz:

```text
No profiler
    ↓
No rewrite
```

---

# 59. Zasada capability-driven architecture

Źródła i backendy powinny deklarować możliwości.

Przykład:

```python
SourceCapabilities(
    projection=True,
    filtering=True,
    bbox_filter=True,
    sql_pushdown=True,
)
```

Backend:

```python
BackendCapabilities(
    attribute_rules=True,
    spatial_predicates=True,
    geometry_validation=True,
)
```

Planner może wtedy podejmować decyzje bez twardego kodowania:

```python
if isinstance(source, PostGISSource):
```

w wielu miejscach.

---

# 60. Zasada deterministyczności

Te same:

```text
data
contract
engine version
```

powinny generować ten sam logiczny wynik walidacji.

Jeżeli dwa backendy implementują tę samą regułę:

```text
PythonBackend
PostGISBackend
```

wyniki powinny być semantycznie zgodne.

Jeżeli istnieją różnice wynikające np. z implementacji geometrii, muszą być udokumentowane.

---

# 61. Execution metadata

Raport powinien w przyszłości umożliwiać sprawdzenie:

```text
który backend wykonał daną regułę
```

Przykład:

```json
{
  "rule_id": "geometry-valid",
  "backend": "postgis",
  "duration_ms": 821
}
```

To jest ważne dla:

```text
debugowania
wydajności
audytu
porównania backendów
```

---

# 62. Error model

Należy rozdzielić:

```text
validation failure
```

od:

```text
engine failure
```

Przykład:

```text
building_id is null
→ validation diagnostic

cannot connect to PostgreSQL
→ execution error
```

To są dwa różne typy zdarzeń.

---

# 63. Exit codes

Przykładowy kierunek:

```text
0 → validation completed, policy passed
1 → validation completed, policy failed
2 → invalid CLI usage
3 → invalid contract
4 → source access failure
5 → internal execution failure
```

Dokładne wartości należy ustalić później i utrzymywać jako stabilne API CLI.

---

# 64. Web execution model

Małe datasety:

```text
request
  ↓
validation
  ↓
response
```

Duże datasety:

```text
request
  ↓
job
  ↓
queue
  ↓
worker
  ↓
artifacts
  ↓
UI
```

Nie należy jednak wprowadzać kolejki, dopóki synchroniczne API nie zacznie być realnym ograniczeniem.

---

# 65. Persistence

Pierwsza wersja CLI nie potrzebuje centralnej bazy projektu.

Web application prawdopodobnie będzie potrzebowała:

```text
users
projects
datasets
contracts
validation runs
artifacts metadata
```

PostgreSQL jest naturalnym kandydatem.

Pliki/raporty mogą być przechowywane osobno w:

```text
filesystem
S3-compatible object storage
```

---

# 66. Auth

Auth nie jest częścią validation core.

W wersji webowej może zostać dodany jako osobna warstwa.

Validation Engine powinien działać niezależnie od:

```text
user
session
OAuth
JWT
```

---

# 67. Multi-tenancy

Nie projektujemy pełnego multi-tenancy przed powstaniem produktu wymagającego tej funkcji.

Należy natomiast unikać konstrukcji, które uniemożliwią późniejszą izolację:

```text
project_id
owner
artifact namespace
job identity
```

---

# 68. Potencjalny model produktu

Możliwe poziomy użycia:

```text
Open-source CLI
        ↓
Python library
        ↓
Docker / CI integrations
        ↓
self-hosted web application
        ↓
hosted SaaS / enterprise
```

Nie oznacza to decyzji biznesowej o SaaS.

Architektura powinna po prostu nie blokować takiej możliwości.

---

# 69. Potencjalna przewaga produktu

Nie należy konkurować wyłącznie:

```text
liczbą obsługiwanych reguł
```

Bardziej wartościowe może być połączenie:

```text
GIS-aware validation
declarative contracts
many data sources
execution pushdown
large dataset support
CLI + CI
web reporting
map diagnostics
reproducibility
```

---

# 70. Repozytorium jako źródło prawdy

W repozytorium powinny znajdować się:

```text
code
tests
benchmarks
contracts
ADRs
architecture docs
sample data
performance notes
```

Ten dokument powinien być aktualizowany przy zmianach kierunkowych.

Nie powinien natomiast przechowywać tymczasowych TODO dotyczących pojedynczego PR.

---

# 71. Instrukcje dla modeli LLM pracujących nad projektem

Poniższa sekcja może być przekazywana agentom programistycznym jako stały kontekst.

---

## LLM PROJECT RULES

### Product intent

This project is a Geospatial Data Quality Engine.

Do not treat it merely as a GeoPackage validator.

The long-term system must support:

```text
files
GeoParquet
GeoPackage
DuckDB
PostGIS
HTTP
object storage
CLI
CI/CD
REST API
web reporting
```

### Primary language

Python is the primary implementation language.

Do not propose rewriting the project in Rust without benchmark and profiler evidence.

Rust is reserved for isolated performance-critical components and possible future WASM execution.

### Architecture

Keep these concepts separate:

```text
Validation Contract
Rule
DataSource
ExecutionBackend
Validation Planner
Diagnostic
Reporter
CLI/API/UI
```

Do not merge them into one large validation module.

### Data model

Do not make `GeoDataFrame` the universal application boundary.

Code should allow:

```text
batch processing
streaming
query pushdown
Arrow/RecordBatch-based processing
database execution
```

### Performance

Before proposing low-level optimization:

```text
benchmark
profile
identify bottleneck
```

Prefer, in order:

```text
better algorithm
less data movement
projection/filter pushdown
batch processing
DuckDB/PostGIS execution
native library/vectorized operation
Rust optimization
```

### SQL sources

Do not load an entire PostGIS dataset into Python when the validation can be executed safely by SQL.

Prefer query pushdown.

Use parameterized queries and safe identifier handling.

### Rule architecture

Avoid large `if/elif` dispatch chains.

Prefer:

```text
Rule Registry
typed rule definitions
backend capability matching
```

### CLI

CLI must remain a thin interface over the application layer.

Business logic must be reusable from:

```text
CLI
Python API
REST API
workers
tests
```

### Web

Frontend should use TypeScript and MapLibre.

Do not propose replacing MapLibre with Rust/WASM.

WASM may later be used as a CPU computation layer for local/browser-side geospatial processing.

### Testing

Every new rule requires:

```text
unit tests
valid case
invalid case
edge cases
backend equivalence tests when applicable
```

Every new DataSource or ExecutionBackend should pass shared contract tests.

### Backward compatibility

Treat these as public interfaces when marked stable:

```text
CLI
Validation Contract
diagnostic schema
Python public API
```

Avoid unnecessary breaking changes.

### Dependencies

Do not introduce a major dependency without explaining:

```text
what problem it solves
why existing dependencies are insufficient
runtime cost
distribution impact
maintenance impact
```

### Complexity

Prefer the simplest architecture that preserves future extension points.

Do not introduce:

```text
microservices
message brokers
distributed execution
plugin frameworks
Kubernetes-specific abstractions
```

until there is a concrete requirement.

### Documentation

For major architectural changes:

```text
update architecture documentation
create/update ADR
add migration notes when required
```

### Performance claims

Never claim an implementation is faster without benchmark evidence.

### Correctness

Correctness takes priority over raw speed.

A faster backend must not silently change validation semantics.

---

# 72. Instrukcja dla LLM przed rozpoczęciem większego zadania

Agent powinien przed implementacją określić:

```text
1. której warstwy dotyczy zmiana,
2. czy zmienia publiczne API,
3. czy zmienia Validation Contract,
4. czy wpływa na więcej niż jeden DataSource,
5. czy wymaga nowego ExecutionBackend,
6. jakie testy będą potrzebne,
7. czy istnieją konsekwencje wydajnościowe,
8. czy potrzebny jest ADR.
```

Dopiero potem powinien modyfikować kod.

---

# 73. Anti-patterny

Należy aktywnie unikać:

```text
GeoDataFrame everywhere
load everything into RAM
one giant validate() function
if/elif rule dispatch explosion
format-specific logic inside rules
CLI logic inside validation engine
duplicated validation logic in web API
premature multiprocessing
premature Rust rewrite
premature microservices
generic abstraction with only one implementation
unmeasured performance optimization
```

---

# 74. Pierwszy konkretny plan implementacyjny

Najbliższy kierunek pracy:

```text
STEP 1
Inventory obecnej architektury.

STEP 2
Zidentyfikować:
Rule
Diagnostic
ValidationResult
Severity
obecną warstwę wejściową
CLI dependencies.

STEP 3
Dodać testy regresyjne obecnego działania.

STEP 4
Wydzielić Validation Engine z CLI.

STEP 5
Zastąpić duże if/elif przez Rule Registry.

STEP 6
Zaprojektować Validation Contract v1.

STEP 7
Zaprojektować minimalny DataSource Protocol.

STEP 8
Przenieść obecny GeoPackage reader za GeoPackageSource.

STEP 9
Dodać GeoParquetSource.

STEP 10
Uruchomić te same reguły dla GPKG i GeoParquet.

STEP 11
Przygotować benchmark suite.

STEP 12
Dopiero na podstawie wyników zaplanować DuckDB backend.
```

To powinno być pierwszym realnym milestone projektu.

---

# 75. Pierwszy milestone

## Milestone: format-independent validation core

Po jego zakończeniu powinno być możliwe:

```bash
geolint validate buildings.gpkg \
  --contract buildings.yaml
```

oraz:

```bash
geolint validate buildings.parquet \
  --contract buildings.yaml
```

z użyciem:

```text
tych samych reguł
tego samego Validation Engine
tego samego modelu Diagnostic
tego samego CLI
```

Różnić powinien się tylko:

```text
DataSource
```

To będzie pierwszy mocny dowód, że architektura zmierza w dobrą stronę.

---

# 76. Drugi milestone

## Milestone: execution pushdown

Po jego zakończeniu:

```text
GeoParquet
        ↓
DuckDB backend
        ↓
część reguł bez materializacji pełnych danych w Pythonie
```

oraz:

```text
PostGIS
        ↓
SQL execution
        ↓
część reguł wykonywana w bazie
```

Planner powinien generować metadata:

```text
Rule A → DuckDB
Rule B → Python/Shapely
Rule C → PostGIS
```

---

# 77. Trzeci milestone

## Milestone: product-grade reporting

Powinny istnieć:

```text
machine-readable JSON
HTML report
spatial diagnostic export
stable exit codes
execution metrics
```

W tym momencie narzędzie zaczyna mieć bardzo praktyczną wartość w:

```text
CI/CD
data pipelines
manual GIS QA
```

---

# 78. Czwarty milestone

## Milestone: Web Validation Console

Web application:

```text
dataset
contract
validation job
report
map
history
```

Nie tworzy własnej logiki walidacyjnej.

Wszystko korzysta z istniejącego engine.

---

# 79. Pytania, które należy regularnie zadawać

Przy każdej większej funkcji:

```text
Czy ta logika należy do Rule czy DataSource?

Czy wykonanie można przesunąć bliżej danych?

Czy potrzebujemy całego datasetu?

Czy da się przetwarzać batchami?

Czy nowa abstrakcja ma już co najmniej dwa realne zastosowania?

Czy zachowujemy ten sam rezultat między backendami?

Czy mamy benchmark?

Czy użytkownik CLI faktycznie potrzebuje wiedzieć o tej implementacji?

Czy funkcja przybliża projekt do geospatial data-quality engine,
czy tylko zwiększa złożoność?
```

---

# 80. North Star

Docelowo użytkownik powinien móc powiedzieć:

```text
Mam dane przestrzenne.
Nieważne, czy są w GeoPackage, GeoParquet, DuckDB, PostGIS,
S3 czy pod URL-em.

Mam kontrakt opisujący, jak powinny wyglądać.

Uruchamiam jeden silnik.

Silnik wybiera najefektywniejszy sposób walidacji.

Dostaję deterministyczny raport,
który mogę analizować w terminalu, CI albo na mapie.
```

Jeżeli architektura przybliża projekt do tego celu — jest zgodna z kierunkiem.

Jeżeli oddala — powinna wymagać mocnego uzasadnienia.

---

# 81. Najważniejsze decyzje na dziś

```text
Python zostaje.

Rust odkładamy do momentu,
w którym benchmark i profiler wskażą konkretny problem.

TypeScript + MapLibre pozostają naturalnym wyborem dla Web UI.

WASM jest przyszłym narzędziem obliczeniowym,
nie zamiennikiem frontendowego stosu.

GeoDataFrame nie może być centralnym interfejsem całego systemu.

DataSource + Rule + ExecutionBackend + Planner
to główny kierunek architektury.

Arrow/GeoArrow należy obserwować i stopniowo wykorzystywać
jako warstwę wymiany danych.

DuckDB i PostGIS powinny wykonywać walidację blisko danych.

CLI, API i Web mają korzystać z jednego Validation Engine.

Performance musi być mierzony.

Correctness jest ważniejszy niż benchmark marketingowy.
```

---

# 82. Status dokumentu

Ten dokument jest **living document**.

Powinien być aktualizowany, gdy zmieniają się:

```text
główne decyzje architektoniczne
publiczne kontrakty
roadmapa
strategia wykonania
rola technologii
```

Nie powinien być aktualizowany po każdej małej zmianie implementacyjnej.

Szczegółowe decyzje techniczne powinny trafiać do ADR.

---

# 83. Następna rekomendowana praca

Pierwsze zadanie dla agenta LLM pracującego na istniejącym repozytorium:

```text
Przeanalizuj obecną architekturę projektu w odniesieniu do dokumentu
"Geospatial Data Quality Engine — Project Source".

Nie implementuj od razu dużego refaktoru.

Najpierw przygotuj raport:

1. jak obecnie przebiega przepływ:
   CLI → loading → validation → diagnostics → output,

2. które moduły odpowiadają dziś za:
   - reguły,
   - modele diagnostyczne,
   - odczyt danych,
   - CLI,
   - raportowanie,

3. gdzie występuje sprzężenie z GeoPackage/GeoDataFrame,

4. gdzie znajdują się duże bloki if/elif związane z regułami,

5. które elementy można wydzielić bez zmiany zachowania,

6. jakie testy regresyjne należy dodać przed refaktorem,

7. zaproponuj minimalny plan dojścia do:
   Rule Registry + format-independent Validation Engine.

Nie proponuj Rust, microservices ani Web UI na tym etapie.
Priorytetem jest przygotowanie stabilnego core.
```

To jest rekomendowany punkt rozpoczęcia dalszej pracy.
