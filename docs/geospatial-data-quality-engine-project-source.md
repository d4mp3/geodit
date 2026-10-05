# Geospatial Data Quality Engine — Project Source

> Status: living document kierunkowy, utrzymywany według zasad z §82
> Pierwszeństwo: przy sprzeczności wygrywają `CONTEXT.md` (słownictwo), `docs/adr/` (decyzje), `standards.md` (zasady inżynierskie), `README.md` (publiczny kontrakt CLI i JSON) oraz `docs/roadmap.md` (kolejność prac)
> Główny język: Python ([ADR 0004](adr/0004-python-first-native-code-on-evidence.md))
> Forma w tym repozytorium: silnik (`geolint_core`) + CLI (`geolint_cli`) + biblioteka Python; produkt webowy do odbioru dostaw powstaje osobno ([ADR 0003](adr/0003-delivery-acceptance-is-a-separate-web-product.md))
> Rust: opcjonalny kod natywny dopiero na podstawie profilu, nie fundament pierwszej wersji

---

# 1. Cel dokumentu

Ten dokument jest głównym punktem odniesienia dla rozwoju projektu walidatora danych przestrzennych.

Ma służyć jednocześnie jako:

- źródło kierunku architektonicznego,
- dokument kontekstowy dla modeli LLM i agentów programistycznych,
- opis docelowych możliwości produktu (kolejność prac: `docs/roadmap.md`),
- zbiór zasad projektowych,
- streszczenie najważniejszych decyzji (same decyzje: `docs/adr/`, słownictwo: `CONTEXT.md`),
- ochrona przed przypadkowym rozrostem architektury i przedwczesną optymalizacją.

Terminy pisane wielką literą (Dataset, Layer, Dataset Artifact, Live Dataset, Validation Contract, Rule, Rule Outcome, Finding, Verdict, Validation Run, Run Record, Validation Result, Result Provenance, Technical Failure, Contract Validation Failure) mają znaczenie zdefiniowane w `CONTEXT.md`.

Projekt nie powinien być traktowany wyłącznie jako:

> „CLI do sprawdzania plików GeoPackage”.

Docelowo ma być rozwijany jako:

> **Geospatial Data Quality Engine** — rozszerzalny silnik do deklaratywnej walidacji Datasetów przestrzennych pochodzących z plików, baz danych, storage i źródeł sieciowych.

Odbiór dostaw (Delivery, Contract Publication, Formal Validation) nie jest częścią silnika. To osobny produkt webowy, który korzysta z `geolint_core` jako wersjonowanej biblioteki ([ADR 0003](adr/0003-delivery-acceptance-is-a-separate-web-product.md)).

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

Dziś działa pierwszy wariant dla GeoPackage i ZIP z Shapefile'ami (składnia i flagi: `README.md`). Pozostałe przykłady są kierunkowe. Plik GeoPackage czy GeoParquet to Dataset Artifact z tożsamością treści. Tabela PostGIS to Live Dataset bez tożsamości treści, więc jego Validation Result nie jest odtwarzalny ani porównywalny po treści.

W przyszłości ten sam silnik powinien obsługiwać:

```text
CLI
CI/CD
Python API
```

a pośrednio, przez osobny produkt webowy:

```text
REST API
Web UI
scheduled validation jobs
dataset monitoring
data-quality dashboards
```

Najważniejszą właściwością produktu ma być to, że:

```text
reguła walidacji opisuje CO należy sprawdzić,
a backend wykonawczy decyduje JAK najefektywniej to sprawdzić,
przy czym wybór backendu nie zmienia Validation Result.
```

Zobacz [ADR 0002](adr/0002-backend-invariant-validation-result.md) i [ADR 0005](adr/0005-contract-carries-no-execution-hints.md).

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

Decyzja: [ADR 0004](adr/0004-python-first-native-code-on-evidence.md).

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

Centralną abstrakcją powinna być warstwa źródła danych i logicznego Datasetu, czyli zbioru Layerów walidowanego jako całość względem jednego Validation Contract.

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
              ┌───────────────────────────┐   ┌───────────────────────────┐
              │     Validation Result     │   │        Run Record         │
              │ Verdict, Rule Outcomes,   │   │ czas, host, backend per   │
              │ Findings, Result          │   │ Rule, metryki, budżety    │
              │ Provenance (deterministic)│   │ (non-deterministic)       │
              └─────────────┬─────────────┘   └───────────────────────────┘
                            │
                   ┌────────┼─────────────────────┐
                   ▼        ▼                     ▼
                 CLI    JSON / Findings GPKG    Python API
                        / HTML                    │
                                                  ▼
                                   osobny produkt webowy (ADR 0003)
                                   REST API, Web UI, MapLibre
```

Validation Result nie zależy od tego, który backend wykonał Rule. Wybór backendu, czasy i zużycie zasobów trafiają wyłącznie do Run Record ([ADR 0002](adr/0002-backend-invariant-validation-result.md)).

---

# 6. Warstwa DataSource

## 6.1. Cel

`DataSource` to adapter odczytujący jeden Dataset i jego Layery. Sam Dataset nie jest „źródłem danych”: to logiczny zbiór, a adapter jest sposobem dostępu do niego.

Nie powinien odpowiadać za semantykę reguł walidacyjnych.

Adapter decyduje też o klasyfikacji Datasetu:

```text
Dataset Artifact
→ odczyt jako jedna niezmienna sekwencja bajtów (GeoPackage, ZIP z Shapefile'ami, GeoParquet)
→ tożsamość treści = checksum tych bajtów
→ silnik waliduje dokładnie te bajty, które zahashował

Live Dataset
→ odczyt z systemu, który może się zmienić w trakcie lub po walidacji (np. tabela PostGIS)
→ brak tożsamości treści
→ Result Provenance opisuje źródło i oznacza wynik jako nieodtwarzalny
```

Klasyfikacja zależy od sposobu odczytu, a nie od formatu.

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
GeoPackageSource   (dziś: odczyt GeoPackage i ZIP z Shapefile'ami w geolint_core)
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

Kształt kontraktu w wersji `schema_version: 1` (pełne przykłady: `tests/conformance/v1/contracts/`):

```yaml
schema_version: 1
contract_id: buildings
contract_version: 1.0.0
expected_crs: EPSG:2180
boundary: {bbox: [0, 0, 9, 10]}

rules:
  - rule_id: building_id_required
    type: required_columns
    severity: error
    suggested_action: Add the building_id field.
    config: {layer: buildings, columns: [building_id]}

  - rule_id: building_ids_unique
    type: unique_values
    severity: error
    suggested_action: Give each building a unique ID.
    config: {layer: buildings, field: building_id, null_policy: reject}

  - rule_id: buildings_geometry_valid
    type: geometry_valid
    severity: error
    suggested_action: Repair invalid building geometry.
    config: {layer: buildings}

  - rule_id: buildings_within_boundary
    type: within_boundary
    severity: error
    suggested_action: Move buildings inside the Boundary.
    config: {layer: buildings}
```

Boundary dotyczy całego Datasetu. Poszczególne Rules decydują, które obiekty muszą w nim leżeć.

Reguły odwołujące się do zewnętrznych Datasetów (np. „wewnątrz granicy gminy z innego pliku”) są odłożone. Preferowany kierunek: Reference Dataset jako Dataset Artifact przypięty w kontrakcie przez checksum (`docs/roadmap.md`).

Kontrakt opisuje:

```text
WHAT
```

Nie zawiera żadnych wskazówek wykonawczych: backendu, silnika, dialektu SQL, rozmiaru batcha ani strategii pushdown ([ADR 0005](adr/0005-contract-carries-no-execution-hints.md)). Wybór sposobu wykonania należy do silnika. Strojenie wykonania trafia do Execution Profile lub konfiguracji silnika i jest zapisywane w Run Record. Bajty kontraktu są częścią Result Provenance, więc jeden kontrakt musi pozostać ważny dla GeoPackage, GeoParquet, PostGIS i źródeł zdalnych.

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

Stan obecny: parser kontraktu w `geolint_core/_contracts.py` rozdziela typy Rule łańcuchem `if/elif` po `type`. Zastąpienie go Rule Registry to część milestone'u „Format-independent core”.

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
    ) -> RuleEvaluation:  # Rule Outcome + Findings jednej Rule
        ...
```

Backend zwraca wynik jednej Rule. Validation Result składa silnik dla całego Validation Run.

Warunek wejścia nowego backendu: musi odtworzyć referencyjne wyniki bajt w bajt. Rozbieżność między bibliotekami geometrii to defekt do naprawy albo ograniczenie widoczne w kontrakcie, a nie inny wynik ([ADR 0002](adr/0002-backend-invariant-validation-result.md)).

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

Decyzje plannera (który backend wykonał którą Rule) trafiają do Run Record, nie do Validation Result.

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

# 13. Findings jako stabilny model domenowy

Każda Rule zwraca obserwacje w tym samym modelu: Finding. Finding to jedna atomowa obserwacja o dokładnie jednym obiekcie, Layerze, polu albo całym Datasecie. Agregaty należą do podsumowania Validation Result.

Obecny model (`geolint_core.Finding`):

```python
Finding(
    finding_id=...,
    rule_id="buildings_geometry_valid",
    severity=Severity.ERROR,
    message="Geometry contains a self-intersection.",
    suggested_action="Repair invalid building geometry.",
    target={...},               # obiekt, Layer, pole albo Dataset
    details={...},
    diagnostic_geometry=...,    # dziś Point albo null
)
```

Validation Result zawiera Verdict, po jednym Rule Outcome dla każdej zadeklarowanej Rule (completed albo not evaluated) oraz Findings ukończonych Rules.

Model Validation Result powinien być niezależny od:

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
Validation Result (kanoniczny JSON, result_schema_version 2)
        ↓
CLI / JSON / Findings GeoPackage / HTML / Web / CI
```

Kanoniczny JSON jest deterministyczny bajt w bajt (RFC 8785, ustalona kolejność kluczy). Opis formatu: `README.md`, przykłady: `tests/corpus/json_v1/`.

---

# 14. Severity

Poziomy severity Findingu:

```text
info       non-blocking
warning    non-blocking
error      blocking
critical   blocking
```

Verdict to binarny wniosek o zgodności zawarty w Validation Result:

```text
PASS → brak blocking Findings
FAIL → co najmniej jeden blocking Finding
```

Verdict nie opisuje stanu wykonania. Niemożność ukończenia walidacji to Technical Failure, które nie daje ani Validation Result, ani Verdictu.

Nie należy mieszać trzech osobnych pojęć:

```text
severity Findingu
Verdict
exit code procesu CLI
```

Exit code wynika z Verdictu albo z klasy niepowodzenia (§63). Konfigurowalna polityka typu `fail_on` nie została przyjęta.

---

# 15. Raportowanie

Dostępne dziś (Phase 01):

```text
terminal (status na stderr)
kanoniczny JSON Validation Result
Findings GeoPackage (--findings)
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

Informacje o przebiegu dzielą się na dwa artefakty ([ADR 0002](adr/0002-backend-invariant-validation-result.md)).

Validation Result, deterministyczny:

```text
Result Provenance (bajty Dataset Artifact, bajty i tożsamość kontraktu, build silnika)
Verdict
Rule Outcome dla każdej Rule (completed / not evaluated)
Findings
summary (Findings według severity, liczba Rules declared / completed / not evaluated)
```

Run Record, niedeterministyczny i bez wpływu na Verdict:

```text
timestamp
host
duration
backend, który wykonał każdą Rule
execution metrics
resource budgets
```

Raport dla człowieka (np. HTML) może pokazywać oba, ale nie może wnosić danych z Run Record do Validation Result.

---

# 16. CLI

CLI pozostaje pierwszym i podstawowym interfejsem produktu. Parser: Click ([ADR 0001](adr/0001-click-cli-adapter.md)).

Dziś (pełna składnia i flagi w `README.md`):

```bash
geolint validate data.gpkg --contract contract.yml   # alias: geolint v ... -c ...
```

Kierunek (`geolint contract validate`, `inspect` i `rules list` należą do milestone'u „Format-independent core”):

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
Click
```

Dzisiejsze publiczne API biblioteki to `geolint_core.validate_delivery_package(...)`, `serialize_validation_result_json(result)` oraz publikacja artefaktów w dwóch krokach: `plan_publication(...)` i `publish_validation_result(plan, result)`. Dokumenty wyniku od result schema version 2 mówią Dataset Artifact (`dataset_artifact_sha256`, `dataset_artifact_format`); API Pythona i CLI przechodzą na tę nazwę w kolejnym kroku tego samego milestone'u (`docs/roadmap.md`).

Kierunek po uogólnieniu na dowolny Dataset:

```python
from geolint_core import validate

result = validate(
    source="buildings.parquet",
    contract="buildings.yaml",
)
```

CLI powinno być cienką warstwą nad tym API. Produkt webowy korzysta z tego samego publicznego API. Wszystko, czego potrzebuje z Validation Run (np. tożsamość treści, provenance), musi być wystawione przez publiczne API silnika, a nie wyciągane z jego wnętrza ([ADR 0003](adr/0003-delivery-acceptance-is-a-separate-web-product.md)).

---

# 18. Web API

Web API należy do osobnego produktu webowego w osobnym repozytorium ([ADR 0003](adr/0003-delivery-acceptance-is-a-separate-web-product.md)). Ten produkt zależy od `geolint_core` jako wersjonowanej biblioteki. Prace nad nim zaczynają się dopiero, gdy silnik i CLI dojrzeją.

Warunek wstępny: ustabilizowane

```text
DataSource
Validation Contract
Validation Engine
Validation Result / Findings
```

Dobrym naturalnym wyborem dla Pythonowego projektu jest FastAPI lub podobny framework ASGI.

API nie implementuje oddzielnego walidatora. Uruchamia ten sam silnik, którego używa CLI:

```text
CLI (to repo) ──────────────┐
                            ▼
                      geolint_core
                            ▲
REST API (repo webowe) ─────┘
```

Granica repozytoriów wymusza istniejącą zasadę: core nie importuje infrastruktury webowej, kolejek ani baz danych.

---

# 19. Web UI

Część osobnego produktu webowego (§18). Pojęcia odbioru dostaw (Delivery, Contract Draft, Contract Publication, Formal Validation) są w `CONTEXT.md` pod osobnym nagłówkiem i przejdą do repozytorium webowego, gdy ono powstanie.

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

Decyzja: [ADR 0004](adr/0004-python-first-native-code-on-evidence.md). Rust (Faza 12) to polityka, nie milestone.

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
1. istnieje zacommitowany benchmark,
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

Stan obecny: cotygodniowe i release-candidate przebiegi stress i kalibracji z informacyjnymi raportami wall-clock i RSS (`docs/stress-calibration.md`). Pełny benchmark suite poniżej jeszcze nie istnieje.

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

Wbudowane typy Rule w Phase 01:

```text
required_layers
required_columns
field_types
unique_values
crs_present
crs_matches
geometry_not_empty
geometry_valid
coordinate_range
within_boundary
endpoint_near_feature
```

Poniżej katalog docelowy.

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

Reguły odwołujące się do zewnętrznych Datasetów są odłożone do milestone'u, który ich wymaga (§34).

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

Wymagają drugiego Datasetu. Są odłożone do milestone'u, który ich potrzebuje. Preferowany kierunek: Reference Dataset jako Dataset Artifact przypięty przez checksum w Validation Contract, tak by Result Provenance obejmował też dane referencyjne.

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

# 36. Web jako osobny produkt na jednym silniku

Web to osobne repozytorium ([ADR 0003](adr/0003-delivery-acceptance-is-a-separate-web-product.md)), ale nie osobny walidator. Web UI nie może prowadzić do powstania:

```text
CLI validator
+
web validator
```

To ma być:

```text
geolint_core (Validation Engine, to repo)
       │
       ├── CLI (to repo)
       └── produkt webowy (osobne repo): API + Web
```

Każda Rule pochodzi z silnika i jest dostępna wszędzie bez duplikowania implementacji.

---

# 37. Historia walidacji

Produkt webowy powinien docelowo przechowywać dla każdego Validation Run:

```text
validation run ID
Validation Result (z Result Provenance: tożsamość treści Datasetu, hash kontraktu, build silnika)
Run Record (start, koniec, metryki, backend per Rule)
status: Validation Result albo Technical Failure
summary Findings
artifacts
```

Porównywanie przebiegów po treści jest możliwe tylko dla Dataset Artifact. Live Dataset nie ma tożsamości treści.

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
    geolint validate data/buildings.gpkg \
      --contract contracts/buildings.yml \
      --json report.json \
      --findings findings.gpkg
```

Exit code umożliwia blokowanie pipeline (§63). `--status never` wyłącza komunikaty statusu, a `--error-format json` daje typowane błędy na stderr.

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
CLI basic commands + exit codes   public
Validation Contract v1            public
Validation Result JSON v1         public
geolint_core public API           public
Python internal planner           internal
Rust backend                      experimental
plugin API                        experimental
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

To samo dotyczy wyniku: `result_schema_version` jest niezależny od schematu kontraktu, wersji silnika, compatibility fingerprint, wersji korpusu conformance i Execution Profile. Zmiana nazwy `delivery_package` → Dataset Artifact w publicznym API wymaga result schema version 2.

---

# 42. Security

Każdy wejściowy Dataset jest niezaufany, także lokalny GeoPackage i ZIP z Shapefile'ami (`standards.md`). Dziś chronią przed tym limity zasobów z Execution Profile (np. `max_archive_uncompressed_bytes`) i deadline.

Szczególnej uwagi wymagają źródła:

```text
ZIP archives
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

Dane obserwowalności to Run Record: nigdy nie wpływają na Verdict i nie wchodzą do Validation Result.

W późniejszej fazie silnik (w Run Record) i produkt webowy powinny mierzyć:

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
Validation Result (Verdict + Findings)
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

# 45. Katalog zakresów prac (Fazy 0–12)

Fazy poniżej to katalog zakresów, a nie harmonogram. Kolejność, grupowanie w nazwane milestone'y i status są w `docs/roadmap.md`, który odwołuje się do tych numerów. Kolejność po pierwszym milestone'ie nie jest wiążąca.

| Milestone (`docs/roadmap.md`) | Fazy |
| --- | --- |
| Phase 01 (done) | większość Fazy 1, JSON i exit codes z Fazy 7 |
| Format-independent core | Faza 0, Faza 2, `contract validate`, `inspect`, `rules list` |
| Large datasets & pushdown | Fazy 3–6 |
| Remote sources | Faza 8 |
| Reporting | reszta Fazy 7 (HTML, GeoJSON) |
| Produkt webowy (osobne repo) | Fazy 9–11 |
| polityka, nie milestone | Faza 12 |

## Faza 0 — uporządkowanie obecnego kodu

Cel:

> Przygotować `geolint_core` na wiele formatów i dalszą rozbudowę bez zmiany zachowania.

Zakres:

```text
porządek modeli domenowych (Rule, Finding, Rule Outcome, Validation Result, Severity już istnieją)
utrzymanie CLI jako cienkiego adaptera nad geolint_core
likwidacja dużych bloków if/elif
Rule Registry
wydzielenie odczytu danych za interfejsem
```

Kryterium: certyfikowane bajty wyników (korpus conformance, compatibility fingerprint) pozostają bez zmian.

Nie zmieniamy jeszcze radykalnie modelu danych.

---

## Faza 1 — stabilny Validation Contract

Cel:

> Jeden deklaratywny język opisu reguł.

Status: w większości ukończona w Phase 01 (YAML, `schema_version: 1`, `rule_id`, severity, `suggested_action`, `expected_crs`, Boundary, Contract Validation Failure z exit code 3).

Pozostało:

```text
reference datasets (odłożone, §34)
geolint contract validate contract.yaml (milestone „Format-independent core”)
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

GeoParquet wchodzi razem z result schema version 2: zmianą nazwy `delivery_package` na Dataset Artifact i provenance dla GeoParquet.

---

## Faza 3 — batch processing

Cel:

> Duże datasety nie muszą mieścić się w RAM.

Zakres:

```text
record batches
projection
batch size
streaming Findings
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

Warunek: DuckDB odtwarza referencyjne Validation Results bajt w bajt ([ADR 0002](adr/0002-backend-invariant-validation-result.md)).

---

## Faza 5 — PostGIS source + backend

Cel:

> Walidować duże zbiory bez eksportowania ich z bazy.

Tabela PostGIS to Live Dataset: Result Provenance opisuje źródło i oznacza wynik jako nieodtwarzalny.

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

Ukończone w Phase 01: kanoniczny JSON, Findings GeoPackage, stabilne exit codes.

Pozostały zakres:

```text
HTML
GeoJSON
GeoParquet z Findings
metrics i execution details (z Run Record, nie z Validation Result)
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

Fazy 9–11 należą do osobnego produktu webowego i jego repozytorium ([ADR 0003](adr/0003-delivery-acceptance-is-a-separate-web-product.md)).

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

To polityka, a nie milestone ([ADR 0004](adr/0004-python-first-native-code-on-evidence.md)). Uruchamiana tylko wtedy, gdy benchmark i profil ją uzasadniają.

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
Faza 0
→ fingerprint conformance bez zmian

Faza 1 (Phase 01, ukończona)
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

Faza 9 (repo webowe)
→ ten sam engine działa przez HTTP API

Faza 10 (repo webowe)
→ Findings można analizować na mapie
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
Finding
planner decisions
```

## Conformance (istniejące)

Certyfikowany korpus (`tests/conformance/v1/`, `tests/corpus/json_v1/`) z dokładnymi goldenami JSON i reviewed manifest/fingerprint. Na Linux x86-64 blokuje każdy PR (`docs/linux-certification.md`). To główny dowód, że refaktor albo nowy backend nie zmienił wyników.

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
Findings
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

Dziś repozytorium ma dwa pakiety: `src/geolint_core` (silnik) i `src/geolint_cli` (adapter Click). Poniższy podział to kierunek dla wnętrza `geolint_core`, nie bezwzględny wymóg. `cli/` odpowiada `geolint_cli`, a `api/` należy do repozytorium webowego:

```text
src/geolint_core/

    domain/
        rules/
        findings.py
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
Click
FastAPI
Django / Celery / Redis
SQLAlchemy
S3 clients
MapLibre
```

Logika domenowa powinna być możliwa do testowania bez infrastruktury. Pełna lista zakazanych importów w core: `standards.md`.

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
naprawy danych („self-healing”)
produktu webowego w tym repozytorium
```

---

# 53. Monolith first

Backend produktu webowego (osobne repozytorium) powinien zacząć jako modularny monolit. Silnik jest dla niego biblioteką, a nie usługą.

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
        ├── geolint_core (wersjonowana zależność)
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

Duże decyzje zapisujemy jako ADR w `docs/adr/NNNN-slug.md`.

Przyjęte:

```text
ADR 0001 Use Click directly for Local Validation CLI parsing
ADR 0002 Validation Results are invariant to how Rules are executed
ADR 0003 Delivery acceptance is a separate web product
ADR 0004 Python first; native code only on profiler evidence
ADR 0005 Validation Contracts carry no execution hints
```

Kandydaci na kolejne ADR, gdy decyzja zapadnie:

```text
DataSource abstraction
Arrow adoption
DuckDB execution backend
PostGIS pushdown
Reference Dataset pinned by checksum
```

Format (zgodny z istniejącymi ADR): krótki tekst, a nie formularz z sekcjami.

```markdown
# ADR NNNN: Title

Status: accepted

Decyzja i jej zakres.

Dlaczego tak, z nazwaną odrzuconą alternatywą.

Konsekwencje.
```

LLM nie powinien arbitralnie zmieniać zaakceptowanych ADR bez jawnego powodu. Zmianę decyzji zapisuje się jako nowy ADR, który zastępuje poprzedni (jak ADR 0001 zastąpił wybór Typer z #6).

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

Decyzja: [ADR 0002](adr/0002-backend-invariant-validation-result.md).

Te same:

```text
bajty Dataset Artifact
bajty Validation Contract
kompatybilny build silnika
```

muszą dać bajtowo identyczny kanoniczny JSON Validation Result, niezależnie od tego, który backend wykonał każdą Rule:

```text
PythonBackend
DuckDBBackend
PostGISBackend
```

Rozbieżność wynikająca np. z różnych bibliotek geometrii to defekt do naprawy albo ograniczenie widoczne w kontrakcie, a nie inny wynik. Szybszy backend nie wchodzi, dopóki nie odtworzy wyników referencyjnych.

Gwarancja bajtowa dotyczy wejść z tożsamością treści. Live Dataset jej nie ma: jego Result Provenance oznacza wynik jako nieodtwarzalny, ale w ramach jednego Validation Run wynik nadal nie zależy od backendu.

Ograniczenia i badane perturbacje środowiska: `docs/determinism-evidence.md`.

---

# 61. Execution metadata

Run Record powinien w przyszłości umożliwiać sprawdzenie:

```text
który backend wykonał daną Rule
```

Ta informacja nigdy nie trafia do Validation Result ani do Result Provenance ([ADR 0002](adr/0002-backend-invariant-validation-result.md)).

Przykład wpisu w Run Record:

```json
{
  "rule_id": "buildings_geometry_valid",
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

Należy rozdzielić trzy typy zdarzeń (`CONTEXT.md`):

```text
Finding (+ Verdict FAIL)
→ Dataset nie spełnia kontraktu; walidacja się zakończyła, jest Validation Result

Contract Validation Failure
→ nie da się wczytać jednego kompletnego Validation Contract; walidacja nie startuje

Technical Failure
→ nie da się ukończyć walidacji (Datasetu nie da się odczytać, zostaje odrzucony,
  mechanizm zawodzi, przerwanie); brak Validation Result i Verdictu
```

Przykład:

```text
building_id is null
→ Finding

contract YAML has an unknown rule type
→ Contract Validation Failure

cannot connect to PostgreSQL
→ Technical Failure
```

Technical Failure nie oznacza, że Dataset nie spełnił kontraktu.

---

# 63. Exit codes

Ustalone w Phase 01 i utrzymywane jako stabilne API CLI (źródło: `README.md`, `standards.md`):

```text
0   → PASS: brak blocking Findings
1   → FAIL: co najmniej jeden blocking Finding
2   → Technical Failure (poza nieobsługiwaną treścią)
3   → Contract Validation Failure
4   → nieobsługiwany format treści Datasetu
5   → nie udało się opublikować artefaktu (JSON, Findings GeoPackage)
64  → usage error i błędna konfiguracja Execution Profile
130 → cancellation przed ukończeniem walidacji
```

Nowy exit code dodajemy tylko wtedy, gdy wywołujący musi podjąć inną akcję (np. ponowić próbę przy chwilowo niedostępnym źródle). W pozostałych przypadkach używamy istniejącej klasy, a przyczynę rozróżniamy stabilnym diagnostycznym `code`.

---

# 64. Web execution model

Dotyczy produktu webowego (osobne repozytorium). Każde uruchomienie to jeden Validation Run, który kończy się Validation Result albo Technical Failure.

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

Silnik i CLI nie potrzebują centralnej bazy projektu.

Produkt webowy prawdopodobnie będzie potrzebował:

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

Należy do produktu webowego.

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

Należy natomiast unikać w produkcie webowym konstrukcji, które uniemożliwią późniejszą izolację. Kontekst audytowy (Delivery, projekt, aktor) celowo nie wchodzi do Result Provenance:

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
Open-source CLI                    (to repo)
        ↓
Python library                     (to repo)
        ↓
Docker / CI integrations           (to repo)
        ↓
self-hosted web application        (repo webowe)
        ↓
hosted SaaS / enterprise           (repo webowe)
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
Findings na mapie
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

Ten dokument powinien być aktualizowany przy zmianach kierunkowych (§82).

Nie powinien natomiast przechowywać tymczasowych TODO dotyczących pojedynczego PR. Te trafiają do GitHub Issues.

---

# 71. Instrukcje dla modeli LLM pracujących nad projektem

Poniższa sekcja może być przekazywana agentom programistycznym jako stały kontekst.

---

## LLM PROJECT RULES

### Product intent

This project is a Geospatial Data Quality Engine.

Do not treat it merely as a GeoPackage validator.

Use the domain terms defined in `CONTEXT.md` (Dataset, Dataset Artifact, Live Dataset, Finding, Verdict, Validation Run, Run Record, Technical Failure, and so on).

This repository holds the engine (`geolint_core`) and the CLI (`geolint_cli`). Delivery acceptance, REST API and web UI belong to a separate web product (ADR 0003).

The long-term engine must support:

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
Python API consumed by the web product
```

### Primary language

Python is the primary implementation language (ADR 0004).

Native code (Rust or other) requires a committed benchmark and a profile showing a dominant hotspot in project-controlled code.

Rust is reserved for isolated performance-critical components and possible future WASM execution.

### Architecture

Keep these concepts separate:

```text
Validation Contract
Rule
DataSource
ExecutionBackend
Validation Planner
Validation Result / Finding
Run Record
Reporter
CLI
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

### Validation Contract

The contract declares what to check, never how (ADR 0005): no backend, engine, SQL dialect, batch size or pushdown hints. Execution tuning belongs to the Execution Profile or engine configuration.

### Determinism

The same input bytes, contract bytes and compatible engine build produce byte-identical canonical Validation Result JSON whatever backend ran each Rule (ADR 0002). Backend choice, timings and metrics go to the Run Record only. A new backend ships after it reproduces the reference results.

### CLI

CLI (Click, ADR 0001) must remain a thin interface over `geolint_core`.

Business logic must be reusable from:

```text
CLI
Python API
the web product (through the public core API)
tests
```

### Web

The web product lives in its own repository. Its frontend should use TypeScript and MapLibre.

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

Refactors keep the certified conformance corpus and compatibility fingerprint unchanged.

### Backward compatibility

Treat these as public interfaces when marked stable:

```text
CLI and its exit codes
Validation Contract (schema_version 1)
Validation Result JSON (result_schema_version 2)
geolint_core public API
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
create an ADR (supersede, never silently rewrite, an accepted one)
update CONTEXT.md when a term is added or sharpened
update this document when direction changes (§82)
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
4. czy zmienia bajty kanonicznego Validation Result (korpus conformance, result_schema_version),
5. czy wpływa na więcej niż jeden DataSource,
6. czy wymaga nowego ExecutionBackend,
7. jakie testy będą potrzebne,
8. czy istnieją konsekwencje wydajnościowe,
9. czy potrzebny jest ADR.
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
execution hints in the Validation Contract
backend or timing data in the Validation Result
premature multiprocessing
premature Rust rewrite
premature microservices
generic abstraction with only one implementation
unmeasured performance optimization
```

---

# 74. Pierwszy konkretny plan implementacyjny

Najbliższy kierunek pracy (milestone „Format-independent core”; aktualny status i tickety: `docs/roadmap.md`, GitHub Issues):

```text
STEP 1
Inventory obecnej architektury.

STEP 2
Zidentyfikować w geolint_core:
Rule
Finding
Rule Outcome
Validation Result
Severity
obecną warstwę wejściową (_ingestion.py)
CLI dependencies.

STEP 3
Testy regresyjne obecnego działania.
Istnieją: certyfikowany korpus conformance i goldeny JSON.

STEP 4
Validation Engine oddzielony od CLI.
Istnieje: geolint_core / geolint_cli.

STEP 5
Zastąpić duże if/elif przez Rule Registry.

STEP 6
Validation Contract v1.
Ukończone w Phase 01.

STEP 7
Zaprojektować minimalny DataSource Protocol.

STEP 8
Przenieść obecny GeoPackage reader za GeoPackageSource.

STEP 9
Dodać GeoParquetSource
razem z result schema version 2 (Dataset Artifact zamiast delivery_package, provenance GeoParquet).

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

## Milestone: Format-independent core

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
tego samego modelu Finding i Validation Result
tego samego CLI
```

Różnić powinien się tylko:

```text
DataSource
```

oraz dodatkowo:

```bash
geolint contract validate contract.yaml
geolint inspect buildings.gpkg
geolint rules list
```

Restrukturyzacja z Fazy 0 nie zmienia certyfikowanych bajtów wyników. Result schema version 2 wprowadza Dataset Artifact w dokumentach wyniku i format-neutralne szczegóły `field_types`; API Pythona i CLI przechodzą na tę nazwę w tym samym milestone'ie.

To będzie pierwszy mocny dowód, że architektura zmierza w dobrą stronę.

---

# 76. Drugi milestone

## Milestone: Large datasets & pushdown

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

Planner powinien zapisywać w Run Record:

```text
Rule A → DuckDB
Rule B → Python/Shapely
Rule C → PostGIS
```

Validation Result pozostaje bajtowo identyczny z wynikiem referencyjnym ([ADR 0002](adr/0002-backend-invariant-validation-result.md)).

---

# 77. Trzeci milestone

## Milestone: Reporting

Istnieją już od Phase 01:

```text
machine-readable JSON
spatial Findings export (Findings GeoPackage)
stable exit codes
```

Do zrobienia:

```text
HTML report
GeoJSON
execution metrics (z Run Record)
```

W tym momencie narzędzie zaczyna mieć bardzo praktyczną wartość w:

```text
CI/CD
data pipelines
manual GIS QA
```

---

# 78. Czwarty milestone

## Milestone: Web product (osobne repozytorium)

Zaczyna się dopiero, gdy silnik i CLI dojrzeją ([ADR 0003](adr/0003-delivery-acceptance-is-a-separate-web-product.md)). Obejmuje odbiór dostaw: Delivery, Contract Publication, Formal Validation.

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

Wszystko korzysta z `geolint_core` jako wersjonowanej biblioteki.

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
Mam Dataset przestrzenny.
Nieważne, czy jest w GeoPackage, GeoParquet, DuckDB, PostGIS,
S3 czy pod URL-em.

Mam Validation Contract opisujący, jak powinien wyglądać.

Uruchamiam jeden silnik.

Silnik wybiera najefektywniejszy sposób walidacji.

Dostaję deterministyczny Validation Result,
który mogę analizować w terminalu, CI albo na mapie.
```

Jeżeli architektura przybliża projekt do tego celu — jest zgodna z kierunkiem.

Jeżeli oddala — powinna wymagać mocnego uzasadnienia.

---

# 81. Najważniejsze decyzje na dziś

```text
Python zostaje (ADR 0004).

Rust odkładamy do momentu,
w którym benchmark i profiler wskażą konkretny problem (ADR 0004).

CLI używa bezpośrednio Click (ADR 0001).

Validation Result nie zależy od backendu wykonawczego;
backend i metryki trafiają do Run Record (ADR 0002).

Validation Contract nie zawiera wskazówek wykonawczych (ADR 0005).

Odbiór dostaw to osobny produkt webowy na geolint_core (ADR 0003).

TypeScript + MapLibre pozostają naturalnym wyborem dla Web UI.

WASM jest przyszłym narzędziem obliczeniowym,
nie zamiennikiem frontendowego stosu.

GeoDataFrame nie może być centralnym interfejsem całego systemu.

DataSource + Rule + ExecutionBackend + Planner
to główny kierunek architektury.

Arrow/GeoArrow należy obserwować i stopniowo wykorzystywać
jako warstwę wymiany danych.

DuckDB i PostGIS powinny wykonywać walidację blisko danych.

CLI i produkt webowy mają korzystać z jednego Validation Engine.

Performance musi być mierzony.

Correctness jest ważniejszy niż benchmark marketingowy.
```

---

# 82. Status dokumentu

Ten dokument jest **living document**.

Powinien być aktualizowany w tym samym PR, który zmienia:

```text
główne decyzje architektoniczne (nowy lub zastąpiony ADR)
słownictwo domenowe (CONTEXT.md)
publiczne kontrakty (CLI, exit codes, Validation Contract, Validation Result JSON)
zakres lub skład milestone'ów (docs/roadmap.md)
strategię wykonania
rolę technologii
```

Nie powinien być aktualizowany po każdej małej zmianie implementacyjnej.

Podział odpowiedzialności, każda treść w jednym miejscu:

```text
CONTEXT.md         → znaczenie terminów
docs/adr/          → decyzje i ich uzasadnienie
standards.md       → zasady inżynierskie
README.md          → publiczny kontrakt CLI i JSON
docs/roadmap.md    → kolejność i status milestone'ów
ten dokument       → kierunek i streszczenie, z odnośnikami do powyższych
GitHub Issues      → zadania i TODO pojedynczych PR
```

Przy sprzeczności wygrywają pliki z góry listy. Sprzeczność należy naprawić tutaj, a nie przenosić do kodu.

---

# 83. Następna rekomendowana praca

Pierwsze zadanie dla agenta LLM pracującego na istniejącym repozytorium:

```text
Przeanalizuj obecną architekturę projektu w odniesieniu do dokumentu
"Geospatial Data Quality Engine — Project Source".

Nie implementuj od razu dużego refaktoru.

Najpierw przygotuj raport:

1. jak obecnie przebiega przepływ:
   CLI → loading → validation → Findings / Validation Result → output,

2. które moduły odpowiadają dziś za:
   - reguły,
   - Finding, Rule Outcome i Validation Result,
   - odczyt danych,
   - CLI,
   - raportowanie,

3. gdzie występuje sprzężenie z GeoPackage/GeoDataFrame,

4. gdzie znajdują się duże bloki if/elif związane z regułami,

5. które elementy można wydzielić bez zmiany zachowania,

6. jakie testy regresyjne należy dodać przed refaktorem
   (poza istniejącym korpusem conformance),

7. zaproponuj minimalny plan dojścia do:
   Rule Registry + format-independent Validation Engine.

Nie proponuj Rust, microservices ani Web UI na tym etapie.
Priorytetem jest przygotowanie stabilnego core.
```

To jest rekomendowany punkt rozpoczęcia dalszej pracy.
