# Plan akceptacyjnych testów użytkownika (UAT) dla `geolint`

| | |
|---|---|
| Wersja dokumentu | 0.1 (szkic do przeglądu) |
| Data przygotowania | 2026-10-07 |
| Badany artefakt | `geolint` 0.2.0 (`pyproject.toml:3`), gałąź `refactor/core-architecture`, HEAD `0f88de3` |
| Środowisko przebiegu przygotowawczego | Linux x86-64, CPython 3.14.5, GDAL 3.12.4 / GEOS 3.13.1 / PROJ 9.5.1 (wheel `pyogrio`), odcisk zgodności `135e2def…736afb9` zgodny z certyfikowanym (`tests/conformance/v1/cases.json:4`) |
| Status planu | Polecenia i oczekiwane wyniki poniżej zostały **uruchomione** na tym środowisku: sterownik z Dodatku B (104 scenariusze automatyczne, 0 niezgodności) oraz scenariusze ręczne pojedynczo. **Nie wykonano:** otwarcia Findings GeoPackage w QGIS (OUT-02, krok opcjonalny), GEO-04 w postaci dokładnie takiej jak w tekście (wykonano równoważny wariant ad hoc), niczego na macOS/Windows; GitHub Issues były nieosiągalne (rozdz. 9, O-5). |

**Konwencja źródeł.** Każde twierdzenie ma źródło w postaci `ścieżka:linia` (lub numeru issue).
Oznaczenia: **(odczyt)** – wprost z kodu lub dokumentu; **(obs.)** – zaobserwowane w przebiegu
przygotowawczym 2026-10-07; **(wniosek)** – wniosek wyciągnięty przeze mnie, nie wprost zapisany w repozytorium.
Czego nie dało się ustalić, jest w rozdziale 9 („Pytania otwarte”), a nie zgadnięte.
Pliki `docs/onboarding-*.md` i `docs/reading-guide.md` (nieśledzone szkice) potraktowano jako wtórne i nie oparto na nich żadnego twierdzenia.

---

## 1. Cel i zakres

### 1.1 Cel

Potwierdzić z perspektywy użytkownika końcowego (osoby uruchamiającej CLI na paczce danych i kontrakcie YAML),
że `geolint validate` działa zgodnie z deklarowanym kontraktem zachowania:

1. poprawny zbiór danych zgodny z kontraktem daje werdykt **PASS** i kod wyjścia `0`;
2. celowo zepsute dane wywołują **dokładnie te** Findings (reguła, severity, cel, przyczyna), które zaplanowano;
3. niepoprawny kontrakt, nieobsługiwany lub uszkodzony zbiór, przekroczone limity i przerwanie
   kończą się **właściwym kodem wyjścia i diagnostyką** (a nie fałszywym PASS/FAIL);
4. wynik jest **powtarzalny** (te same bajty wejścia i kontraktu → te same bajty JSON) i można go odczytać
   maszynowo (kanoniczny JSON `result_schema_version` 2) oraz w GIS (Findings GeoPackage).

### 1.2 W zakresie (to, co istnieje w kodzie)

- Jedyna komenda użytkownika: `geolint validate` (alias `v`) (odczyt: `src/geolint_cli/main.py:32-112`).
- Wejście: jeden lokalny **Dataset Artifact** – GeoPackage albo ZIP z Shapefile’ami; ścieżka lub stdin `-`
  (`README.md:42`, `src/geolint_core/_dataset_artifact/__init__.py:24`, `geopackage.py:45-52`, `shapefile_zip.py:83-84`).
- Kontrakt: plik YAML, `schema_version: 1`, 11 wbudowanych typów reguł (`src/geolint_core/_rule_types/__init__.py:25-42`).
- Wyjścia: kanoniczny JSON (stdout lub `--json PATH`), opcjonalny Findings GeoPackage (`--findings PATH`),
  status ludzki na stderr, diagnostyka błędów (`--error-format text|json`), 8 kodów wyjścia (`README.md:93-101`).
- Sterowanie wykonaniem: `--execution-profile`, `--limit POLE=N`, `--max-elapsed-seconds`, przerwanie Ctrl+C
  (`README.md:187-210`).

### 1.3 Poza zakresem (jawnie)

| Pozycja | Dlaczego poza zakresem | Źródło |
|---|---|---|
| Komendy `geolint contract validate`, `geolint inspect`, `geolint rules list` | Nie istnieją; planowane w kolejnym etapie. Zachowanie obecne: `No such command`, kod `64` (**obs.**) | `HEAD:docs/roadmap.md:28-29` (plik usunięty w drzewie roboczym), `docs/adr/0007-built-in-declarative-rule-types.md:7-9`, `docs/core-phase1-acceptance.md:369-381` |
| GeoParquet, pyarrow, Live Dataset (baza danych), źródła zdalne, inne backendy/pushdown | Nie zaimplementowane | `docs/core-phase1-acceptance.md:373-381`, `HEAD:docs/roadmap.md:30-32` |
| Run Record, eksport JSON Schema kontraktu/typów reguł, szablonowane komunikaty | Nie zaimplementowane | `docs/core-phase1-acceptance.md:377-378` |
| Produkt webowy (przyjmowanie dostaw, publikacja kontraktów, formalna walidacja) | Osobne repozytorium | `docs/adr/0003-delivery-acceptance-is-a-separate-web-product.md:5-10`, `CONTEXT.md:91-109` |
| Naprawa danych („self-healing”) | Poza zakresem | `HEAD:docs/roadmap.md:46-47` |
| Reguły z zewnętrznym zbiorem referencyjnym | Odłożone | `HEAD:docs/roadmap.md:42-44` |
| Twarde limity czasu/pamięci procesu, zatrzymanie natywnych wywołań GDAL/GEOS | Tylko kooperatywne; egzekwuje je nadzorca procesu | `README.md:208-210` (sekcja „Execution controls”, ostatni akapit) |
| Przenośność macOS/Windows i bajtowa tożsamość poza certyfikowanym stosem | Weryfikuje CI, nie UAT | `tests/conformance/v1/README.md:94-129`, `docs/linux-certification.md:24-30` |
| Testy jednostkowe/regresyjne obecne w `tests/` (patrz rozdz. 5) | Już zautomatyzowane; UAT ma sprawdzać zachowanie widoczne dla użytkownika | `tests/conformance/v1/cases.json:874-945` |

### 1.4 Terminologia (z `CONTEXT.md`)

Używam słownika projektu: **Dataset Artifact** (`CONTEXT.md:17-19`), **Validation Contract** (`:31-33`),
**Contract Validation Failure** – kontrakt nie daje się załadować, walidacja się nie zaczyna, brak wyniku i werdyktu (`:35-37`),
**Technical Failure** – nie da się ukończyć walidacji; to *nie* jest FAIL (`:65-67`), **Finding** – pojedyncza obserwacja
z severity `info|warning` (nieblokujące) lub `error|critical` (blokujące) (`:79-81`), **Verdict** – PASS gdy brak blokujących Findings,
w przeciwnym razie FAIL (`:83-85`), **Rule Outcome** – `completed` albo `not_evaluated` (`:75-77`).

---

## 2. Wymagania wstępne i przygotowanie środowiska

### 2.1 Wymagane oprogramowanie

| Wymaganie | Wartość | Źródło |
|---|---|---|
| Python | `>=3.14` (przebieg: 3.14.5) | `pyproject.toml:6` |
| Menedżer pakietów | `uv` (przebieg: dostępny w `~/.local/bin/uv`) | `README.md:31-37` |
| Zależności uruchomieniowe | `numpy`, `click==8.4.1`, `pyogrio`, `pyproj`, `pyyaml`, `shapely` (koła binarne zawierają GDAL/GEOS/PROJ) | `pyproject.toml:8-15`, `README.md:25-29` |
| Narzędzia do inspekcji wyników (opcjonalne, ale potrzebne w OUT-02) | `ogrinfo` (GDAL; w przebiegu systemowe 3.8.4), `sqlite3`, `jq`, `zip` | (obs.) |
| Locale (tylko dla uruchamiania pełnego zestawu testów repo) | `C` i `en_US.UTF-8` | `README.md:212-216` |

### 2.2 Instalacja i uruchomienie

```bash
git clone https://github.com/d4mp3/geolint.git && cd geolint     # lub istniejący klon
git rev-parse --short HEAD                                       # zapisz w arkuszu wyników
uv sync --locked                                                 # README używa: uv sync --group dev
export REPO="$PWD"
export GL="$REPO/.venv/bin/geolint"                              # równoważnie: uv run geolint
"$GL" --version                                                  # oczekiwane: geolint, version 0.2.0
```

`uv sync --group dev` jest poleceniem z README (`README.md:37`); `--locked` użyto w CI (`docs/linux-certification.md:31-32`)
i gwarantuje wersje z `uv.lock`. Polecenie `geolint` pochodzi z `[project.scripts]` (`pyproject.toml:24-25`).

### 2.3 Przygotowanie katalogów i paczki UAT

```bash
export UAT="$HOME/uat-geolint/pkg"      # paczka danych i kontraktów (rozdz. 3)
export WORK="$HOME/uat-geolint/out"     # wyniki przebiegu (nigdy w repozytorium)
mkdir -p "$WORK"
"$REPO/.venv/bin/python" build_uat_package.py "$UAT" --repo "$REPO"     # Dodatek A, ok. 12 s
```

Skrypty z dodatków zapisz jako `build_uat_package.py`, `run_uat.py`, `check_result.py` (poza repozytorium).
Skrypt budujący tylko **czyta** `tests/conformance/v1/{packages,contracts}` i nic w repozytorium nie zapisuje.

### 2.4 Pomocnicza funkcja powłoki używana w scenariuszach

```bash
# v ID DANE KONTRAKT [opcje...]  -> JSON: $WORK/ID.json, Findings: $WORK/ID.gpkg
v() { local id=$1 data=$2 contract=$3; shift 3
  "$GL" validate "$UAT/data/$data" -c "$UAT/contracts/$contract" \
    --json "$WORK/$id.json" --findings "$WORK/$id.gpkg" --replace \
    --status never --error-format json "$@"
  echo "exit=$?"; }
```

### 2.5 Przebieg automatyczny (scenariusze oznaczone [A])

```bash
python3 run_uat.py "$UAT" "$WORK" --geolint "$GL" --repo "$REPO" | tee "$WORK/arkusz-auto.md"   # ok. 30 s; kod wyjścia 0 = wszystko zgodne
```

Sterownik (Dodatek B) wypisuje na stdout tabelę Markdown `ID | Dane | Kontrakt | Status | Obserwacja` (gotową do wklejenia w arkusz z rozdz. 7),
a podsumowanie `RAZEM: N scenariuszy, niezgodnych: K` na stderr. Dla każdego scenariusza zapisuje `$WORK/<ID>.json` i `$WORK/<ID>.gpkg`
(w przypadku błędów nie zapisuje nic – i to jest sprawdzane).

### 2.6 Kontrola wstępna (smoke) przed UAT

```bash
"$GL" validate "$REPO/tests/conformance/v1/packages/baseline.gpkg" \
   -c "$REPO/tests/conformance/v1/contracts/reference.yml" --status always >/dev/null; echo $?   # oczekiwane: 0
```

Zaobserwowano także, że wybrane testy automatyczne repo przechodzą w tym środowisku:
`python -m pytest -q -p no:cacheprovider tests/test_conformance_corpus.py tests/test_cli_outcomes.py tests/test_console_script.py`
→ `52 passed` (**obs.**). Pełny zestaw (`uv run pytest`) wymaga zbudowania producenta ZIP
(`bash tests/conformance/v1/generators/setup_zip_producer.sh`: kompilator C, make, curl, tar) (`README.md:220-226`) i nie jest częścią UAT.

---

## 3. Opis paczki danych UAT

### 3.1 Układ katalogów

```
$UAT/
├── data/            # 11 plików skopiowanych z fixture'ów repo + 17 wygenerowanych (tabele 3.2 i 3.3)
└── contracts/       # 9 kontraktów skopiowanych z repo (c00_*, c_*) + 48 wygenerowanych (r*, x*, stress_light)
```

Paczka jest budowana deterministycznie skryptem z Dodatku A (ziarno generatora losowego stałe; GDAL zapisuje
GeoPackage, więc bajty plików mogą się różnić między wersjami GDAL – UAT nie porównuje bajtów danych wejściowych
z żadnym wzorcem, tylko wyniki walidacji).

### 3.2 Zasób z repozytorium (używany bez zmian)

Wszystkie pliki z `tests/conformance/v1/` są „immutable test data” (`tests/conformance/v1/README.md:15-18`). Semantyka danych
bazowych (**obs.** `ogrinfo`): warstwa `lines` (2 obiekty `LINESTRING (0 0,10 0)` i `LINESTRING (0 10,10 10)`, pole `line_id` = `A`,`B`)
i warstwa `points` (4 punkty `(0 1)`, `(10 1)`, `(0 9)`, `(10 9)`, pole `point_id` = `P1..P4`), CRS EPSG:2180.

| Plik w paczce | Źródło w repo | Rola w UAT | Oczekiwany wynik wg korpusu (`cases.json`) |
|---|---|---|---|
| `data/baseline.gpkg` | `tests/conformance/v1/packages/baseline.gpkg` | dane „zielone” GeoPackage (77 824 B) | PASS (`cases.json:20`) |
| `data/baseline.zip` | `packages/baseline.zip` | dane „zielone” Shapefile ZIP | PASS (`:66`) |
| `data/duplicate_id.gpkg` | `packages/duplicate_id.gpkg` | zduplikowane `line_id` | FAIL, 2× `line_ids_unique` (`:110`) |
| `data/null_line.gpkg` | `packages/null_line.gpkg` | pusta (NULL) geometria linii | FAIL, `lines_geometry_not_empty` (`:153`) |
| `data/invalid_line.gpkg` | `packages/invalid_line.gpkg` | niepoprawna geometria (samoprzecinający się poligon w warstwie linii) | FAIL, `lines_geometry_valid` (`:192`) |
| `data/mismatched_crs.gpkg` | `packages/mismatched_crs.gpkg` | warstwa `lines` w EPSG:4326 | FAIL, `lines_crs_matches` + 3× `not_evaluated` (`:230`) |
| `data/missing_line_crs.zip` | `packages/missing_line_crs.zip` | ZIP bez `.prj` dla `lines` | FAIL, `lines_crs_present` + 4× `not_evaluated` (`:279`) |
| `data/malformed.gpkg` | `packages/malformed.gpkg` | obcięty GeoPackage (128 B) | Technical Failure, kod 2 (`:732`) |
| `data/incomplete.zip` | `packages/incomplete.zip` | brak wymaganych składników Shapefile | Technical Failure, kod 2 (`:758`) |
| `data/unsafe.zip` | `packages/unsafe.zip` | element ZIP z `..` w ścieżce | Technical Failure, kod 2 (`:784`) |
| `data/unsupported.bin` | `packages/unsupported.bin` | nieznana zawartość | Unsupported Format, kod 4 (`:706`) |
| `contracts/c00_reference.yml` | `contracts/reference.yml` | kontrakt wzorcowy: wszystkie 11 typów reguł, 15 reguł, Boundary WKT w kształcie litery L | (patrz wyżej) |
| `contracts/c_endpoint_strict.yml` | `contracts/endpoint_strict.yml` | `max_distance_m: 0.5` | FAIL, 4× `endpoints_near_points` (`:332`) |
| `contracts/c_boundary_narrow.yml` | `contracts/boundary_narrow.yml` | Boundary `bbox: [0,0,9,10]` | FAIL, 2× `lines_coordinate_range` (`:379`) |
| `contracts/c_boundary_wkt.yml` | `contracts/boundary_wkt.yml` | Boundary trójkąt | FAIL, `lines_within_boundary` (`:420`) |
| `contracts/c_field_type_mismatch.yml` | `contracts/field_type_mismatch.yml` | `expected_type: integer` dla tekstowego `line_id` | FAIL, `line_id_type` (`:458`) |
| `contracts/c_missing_column.yml` | `contracts/missing_column.yml` | wymaga nieistniejącego pola | FAIL, `absent_column` (`:496`) |
| `contracts/c_missing_layer_{info,warning,critical}.yml` | `contracts/missing_layer_*.yml` | brakująca warstwa o różnym severity | PASS/PASS/FAIL (`:534`, `:574`, `:614`) |

Wzorcowy kontrakt: `tests/conformance/v1/contracts/reference.yml:1-81` (treść – patrz 3.4).

### 3.3 Dane wygenerowane (Dodatek A, `build_data`)

| Plik | Zawartość | Cel (scenariusze) |
|---|---|---|
| `empty_geometry.gpkg` | druga linia = `LINESTRING EMPTY` | RT-07e, GEO-03 |
| `null_line_id.gpkg` | `line_id` = `A`, `NULL` | RT-04n, RT-04i |
| `int_line_id.gpkg` | `line_id` jako integer 64-bit | RT-03g, RT-03i |
| `closed_and_polygon_lines.gpkg` | w warstwie `lines`: linia zamknięta (pierścień) i poligon | RT-11c |
| `z_geometry.gpkg` | linie 3D (z=5) | RT-08z, GEO-02 |
| `outside_boundary.gpkg` | druga linia kończy się w `(12 10)`, poza `bbox [0,0,10,10]` | RT-09f, RT-10f |
| `far_endpoints.gpkg` | punkt `P4` przesunięty do `(10 5)` (5 m od końca linii) | RT-11f, RT-11e |
| `wgs84_lines.gpkg` | linie w EPSG:4326 (lon/lat) | RT-06w |
| `only_lines.gpkg` | tylko warstwa `lines` | RT-01f, DEP-03 |
| `empty_features.gpkg` | warstwy `lines` i `points` z 0 obiektów | GEO-01 |
| `zip_extra_member.zip` | `baseline.zip` + `README.txt` | DAT-08 |
| `zip_bad_prj.zip` | `lines.prj` zawiera tekst niebędący WKT | RT-05u |
| `plain_sqlite.db` | SQLite bez Application ID GeoPackage | DAT-01 |
| `not_a_dataset.txt` | zwykły tekst | DAT-02 |
| `empty_file.gpkg` | plik 0 B | DAT-09 |
| `truncated.zip` | pierwsze 900 B `baseline.zip` | DAT-05 |
| `large.gpkg` | 50 000 linii + 50 000 punktów (7,4 MB) | STR-01..04 |

### 3.4 Kontrakty wygenerowane (Dodatek A, `VALID_CONTRACTS` i `INVALID_CONTRACTS`)

Każdy kontrakt „jednoregułowy” musi zawierać reguły dostarczające fakty wymagane przez testowaną regułę
(inaczej to kontrakt niepoprawny – patrz CTR-17/18): `required_layers` dostarcza obecność warstwy,
`required_columns` – obecność pola, `crs_present` → `crs_matches` → `geometry_not_empty` → `geometry_valid`
są wymagane przez reguły przestrzenne (`src/geolint_core/_facts.py:16-24,81-85`;
`_rule_types/crs_matches.py:75`, `geometry_valid.py:52-54`, `coordinate_range.py:64-67`,
`within_boundary.py:70-73`, `endpoint_near_feature.py:219-222`). Przykład (`r03_field_types_string.yml`,
**obs.** wygenerowany):

```yaml
schema_version: 1
contract_id: uat-r03
contract_version: 1.0.0
expected_crs: EPSG:2180
rules:
  - rule_id: required_layers
    type: required_layers
    severity: error
    suggested_action: Napraw dane.
    config: {layers: [lines, points]}
  - rule_id: line_id_required
    type: required_columns
    severity: error
    suggested_action: Napraw dane.
    config: {layer: lines, columns: [line_id]}
  - rule_id: line_id_type
    type: field_types
    severity: error
    suggested_action: Napraw dane.
    config: {layer: lines, field: line_id, expected_type: string}
```

Pełne zestawienie (nazwa pliku → przeznaczenie):

| Plik | Przeznaczenie |
|---|---|
| `r01_required_layers.yml` … `r11_endpoint_near_feature.yml` | po jednym kontrakcie na typ reguły, z wymaganymi dostawcami faktów |
| `r03b_field_types_integer.yml`, `r04b_unique_ignore.yml`, `r11b_endpoint_loose.yml` (5 m) | warianty (`expected_type: integer`, `null_policy: ignore`, szerszy próg) |
| `r12_severity_warning_only.yml`, `r12b_severity_critical.yml` | reguła o severity `warning` / `critical` dla brakującej warstwy `extra` |
| `r13_wgs84_crs.yml` | `expected_crs: EPSG:4326` |
| `stress_light.yml` | lekki kontrakt na duży zbiór (6 reguł) |
| `x01_…` – `x30_…` | **niepoprawne** kontrakty, każdy z jednym zamierzonym błędem (tabela w CTR) |

---

## 4. Macierz: funkcja → scenariusze

| # | Funkcja (znaleziona w kodzie) | Źródło | Scenariusze |
|---|---|---|---|
| F1 | Instalacja, entry point `geolint`, `--version`, `--help` | `pyproject.toml:24-25`, `main.py:26-29` | ENV-01, USE-01 |
| F2 | Komenda `validate` i alias `v`; argumenty/opcje | `main.py:32-67,111-112` | USE-02..USE-08, HP-01 |
| F3 | Wejście ze ścieżki i ze stdin `-` | `_inputs.py:46-60`, `README.md:42` | HP-03, DAT-09, DAT-10 |
| F4 | Format GeoPackage / Shapefile ZIP, rozpoznanie po bajtach | `geopackage.py:45-52`, `shapefile_zip.py:83-84`, `_dataset_artifact/__init__.py:45-50` | HP-01, HP-02, DAT-01..08 |
| F5 | Kontrakt: schemat v1, klucze, ograniczenia pól | `_schema.py:37-185` | CTR-04..12, CTR-21..22, CTR-26..28 |
| F6 | Kontrakt: bezpieczne wczytanie YAML (alias, tagi, duplikaty, UTF-8, wiele dokumentów) | `_untrusted_yaml.py:24-153,303-401` | CTR-01..03, CTR-23..25, CTR-29, KG-01 |
| F7 | Kontrakt: wymagane „potrzeby” (Boundary, rzutowany metryczny CRS) | `_needs.py:64-85` | CTR-13..16 |
| F8 | Kontrakt: plan zależności reguł (dostawcy faktów, selektory) | `_plan.py:97-146` | CTR-17..19, DEP-01..06 |
| F9 | 11 typów reguł (pass/fail) | `_rule_types/*.py` | RT-01..RT-11 |
| F10 | Severity i Verdict (blokujące/nieblokujące) | `_severity.py:14-22`, `_verdict.py` | SEV-01..03, HP-05 |
| F11 | Rule Outcome `not_evaluated`, wykluczanie obiektów | `_validation.py:69-101`, `_run.py:115-135` | DEP-01..06 |
| F12 | Boundary `bbox` / `wkt` | `_boundary.py:30-94` | RT-09, RT-10, CTR-13..15 |
| F13 | `expected_crs`, obecność i zgodność CRS, kolejność osi | `crs_present.py:27-53`, `crs_matches.py:32-59` | RT-05, RT-06, CTR-06..07, CTR-16 |
| F14 | Geometria: NULL / pusta / niepoprawna / Z / zamknięta / nieliniowa | `geometry_*.py`, `endpoint_near_feature.py:86-102` | RT-07, RT-08, RT-11c, GEO-01..03 |
| F15 | Kanoniczny JSON, schemat wyniku v2 | `_result_schema.py:92-99,138-231`, `README.md:103-` | OUT-01, DET-01..05 |
| F16 | Findings GeoPackage (układ tabel, CRS, geometria punktowa) | `_result_schema.py:32-60`, `_findings_geopackage.py:37-100` | OUT-02, OUT-03 |
| F17 | Publikacja artefaktów: atomowość, `--replace`, aliasowanie, rozłączność | `_publication.py:60-166` | OUT-04, OUT-05 |
| F18 | Kontrakt kodów wyjścia 0/1/2/3/4/5/64/130 | `_outcomes.py:23-31`, `README.md:93-101` | EXC-01 |
| F19 | Diagnostyka błędów: tekst vs JSON (`cli_error_schema_version` 2) | `_presentation.py:66-101`, `_outcomes.py:79-145` | OUT-06, DAT-*, CTR-*, LIM-* |
| F20 | Status na stderr (`auto/always/never`), podgląd ≤10 Findings | `_presentation.py:104-169` | OUT-07 |
| F21 | Execution Profile, limity zasobów, termin | `_execution_profile.py` (core `:24-128`, CLI `:49-137`) | LIM-01..11, LIM-13 |
| F22 | Przerwanie Ctrl+C → 130 | `main.py:84`, `_interrupts.py:15-30` | LIM-12 |
| F23 | Provenance i determinizm bajtowy | `_provenance.py:33-42`, `docs/determinism-evidence.md` | DET-01..06 |
| F24 | Duże zbiory i górne granice | `docs/stress-calibration.md:20-34` | STR-01..04 |
| F25 | Kolejność rozstrzygania błędów (profil → wyjścia → kontrakt → dane) | `main.py:84-105`, `docs/adr/0001-click-cli-adapter.md:22-25` | PRE-01..03, CTR-32 |

---

## 5. Co jest już pokryte testami automatycznymi (i czego dodaje UAT)

Testy repo nie są „do powielania”, ale wyznaczają, gdzie UAT daje nową wartość: **użytkownik uruchamia zainstalowany program na własnych plikach**.

| Obszar | Istniejące pokrycie (źródło) | Co dodaje UAT |
|---|---|---|
| 22 przypadki korpusu (baseline gpkg/zip, 11 typów reguł, 8 błędów) z bajtowo dokładnym JSON | `tests/conformance/v1/cases.json:18-873`, `tests/test_conformance_corpus.py`, `tests/test_conformance_adapter.py` | Powtórzenie na instalacji użytkownika (HP-01/02, DET-04), czytelność wyników dla człowieka |
| Macierz adaptera CLI: stdin, alias `v`, plik JSON, Findings, status, 8 kodów | `tests/conformance/v1/adapter_matrix.json:3-29`, `tests/test_cli_outcomes.py:54-325` | Kod 130 i 5 poza fault-injection; zachowania terminala |
| Reguły: pass/fail, wykluczanie obiektów, remisy, granice | `tests/test_*_validation.py`, `tests/test_endpoint_near_feature.py`, `cases.json:874-945` | Przypadki *na plikach*, nie w pamięci (korpus „Rule Type” działa na Datasetach w pamięci: `conformance/v1/README.md:61-63`) |
| Kontrakt: schemat, limity, aliasy YAML | `tests/test_validation_contract_loading.py`, `test_contract_yaml_gate.py`, `test_generated_contract_safeguards.py` | 30 niepoprawnych plików jako użytkownik je zobaczy (kod wyjścia + diagnostyka) |
| Limity zasobów w każdym punkcie, termin, anulowanie | `tests/test_resource_budgets.py`, `test_resource_limit_failures.py`, `test_execution_control.py`, `docs/stress-calibration.md` | Użycie `--limit`, `--execution-profile` z linii poleceń |
| Determinizm (locale, hash seed, ścieżki, kolejność) | `tests/test_result_determinism.py`, `test_environmental_determinism.py`, `docs/determinism-evidence.md:1-69` | Dwa uruchomienia + zmiana nazwy/katalogu/zmiennych środowiska (DET-01..03) |
| Findings GeoPackage – logiczna zgodność z JSON | `tests/test_findings_geopackage.py`, `tests/gpkg_inspector.py`, `tests/corpus/gpkg_v2.json` | Otwarcie narzędziami GIS (`ogrinfo`, `sqlite3`) – OUT-02 |

**Luki w istniejących testach, które UAT świadomie wypełnia** (wniosek z przeszukania `tests/`; nie znaleziono asercji):
warstwy z 0 obiektów dla całego pipeline’u (GEO-01; jedyna wzmianka `tests/test_dataset_evaluation.py:343` dotyczy wariantu w pamięci),
uprawnienia plików wynikowych (OUT-04, obserwacja 0600), tryb `--status auto` na prawdziwym TTY (OUT-07).

---
## 6. Scenariusze testowe

**Jak czytać.** Scenariusze oznaczone **[A]** są wykonywane automatycznie przez `run_uat.py` (Dodatek B; porównuje kod wyjścia,
werdykt, listę Findings `reguła/severity/target.kind[/details.reason]`, liczbę `not_evaluated` oraz – gdzie podano wzorzec –
bajty JSON z `tests/conformance/v1/expected-json/`). Ten sam scenariusz można wykonać ręcznie poleceniem `v` z 2.4.
Scenariusze **[R]** wykonuje się ręcznie według kroków. Kolumna „Źródło” wskazuje, skąd wzięto *oczekiwanie*;
wynik **(obs.)** to wartość zaobserwowana w przebiegu przygotowawczym.

Zapis Findings: `reguła/severity/cel` (cel = `target.kind`), a po drugim ukośniku ewentualnie `details.reason`.
Wszystkie scenariusze wynikowe `v …` kończą się wypisaniem `exit=<kod>`.

Kryterium zaliczenia – wspólne dla scenariuszy wynikowych: **kod wyjścia, verdict i lista Findings (kolejność, reguła, severity,
cel, przyczyna) zgodne z oczekiwaniem, `rules_not_evaluated` zgodne, powstały oba pliki (JSON i GPKG) i przechodzą `check_result.py` (OUT-01)**.
Wspólne kryterium dla scenariuszy błędów: **kod wyjścia, `kind`, `code`, `category` i wskazane `details` zgodne, stdout pusty, brak plików wynikowych**.

### 6.1 ENV – instalacja i uruchomienie [R]

| ID | Cel / kroki | Oczekiwany wynik | Źródło |
|---|---|---|---|
| ENV-01 | Potwierdzić instalację i dostępność CLI. `"$GL" --version; "$GL" --help; "$GL" validate --help` | `geolint, version 0.2.0`; `--help` kończy się kodem 0 i wymienia polecenia `v` i `validate` („Validate a local Dataset Artifact.”); `validate --help` pokazuje `-c, --contract PATH [required]`, `--json PATH [default: -]`, `--findings PATH`, `--replace`, `--execution-profile PATH`, `--limit TEXT`, `--max-elapsed-seconds TEXT`, `--status [auto\|always\|never]`, `--error-format [text\|json]` (**obs.**) | `main.py:26-67`, `pyproject.toml:3,24-25` |
| ENV-02 | Odcisk zgodności stosu. `jq '.provenance \| {compatibility_fingerprint, details}' "$WORK/HP-01.json"` oraz `jq '.provenance.compatibility_manifest' "$WORK/HP-01.json"` | Na certyfikowanym stosie (Linux x86-64, CPython 3.14.5, GDAL 3.12.4, GEOS 3.13.1, PROJ 9.5.1, pyogrio 0.13.0, Shapely 2.1.2, pyproj 3.7.2, NumPy 2.5.1): `compatibility_fingerprint` = `135e2defd349600af18adbfd3d35ddf10d59b2133de2e4023e4d0f520736afb9` (**obs.** – zgodny). Na innym stosie: rzeczywisty stos zapisany w manifeście; różnica nie jest błędem, ale wyłącza porównanie bajtowe w DET-04 | `tests/conformance/v1/cases.json:4`, `README.md:18` (Tech Stack), `docs/linux-certification.md:24-30` |
| ENV-03 | (opcjonalnie) Testy automatyczne repo jako kontrola środowiska: `"$REPO/.venv/bin/python" -m pytest -q -p no:cacheprovider tests/test_conformance_corpus.py tests/test_cli_outcomes.py tests/test_console_script.py` | `52 passed` (**obs.**, ~8 s). Nie zapisuje nic w śledzonych plikach | `tests/test_console_script.py`, `tests/test_cli_outcomes.py:54-325` |

### 6.2 USE – użyteczność CLI i błędy użycia [R]

Kryterium wspólne: kod wyjścia `64`, stdout pusty, komunikat Click na stderr jest **zwykłym tekstem** (także przy `--error-format json`, bo błędy parsera nie są dokumentem JSON).

| ID | Polecenie | Oczekiwany stderr (**obs.**) | Źródło |
|---|---|---|---|
| USE-01 | `"$GL"` (bez argumentów) | `Usage: geolint [OPTIONS] COMMAND [ARGS]...` + opis i lista `v`, `validate`; kod 64 | `_outcomes.py:160-183` |
| USE-02 | `"$GL" validate` | `Error: Missing argument 'DATASET_ARTIFACT'.` | `main.py:33-35` |
| USE-03 | `"$GL" validate "$UAT/data/baseline.gpkg"` | `Error: Missing option '--contract' / '-c'.` | `main.py:36-43` |
| USE-04 | `"$GL" validate "$UAT/data/baseline.gpkg" -c "$UAT/contracts/c00_reference.yml" --bogus` | `Error: No such option '--bogus'.` | `_outcomes.py:160-172` |
| USE-05 | `… --status loud` | `Error: Invalid value for '--status': 'loud' is not one of 'auto', 'always', 'never'.` | `main.py:66` |
| USE-06 | `"$GL" frobnicate`; `"$GL" rules list`; `"$GL" contract validate x`; `"$GL" inspect x` | `Error: No such command '…'.` (cztery razy). Komendy `rules`, `contract`, `inspect` są poza zakresem (1.3) – ten scenariusz dokumentuje, że ich nie ma | `_outcomes.py:175-183`, `HEAD:docs/roadmap.md:28-29` |
| USE-07 | Alias: `"$GL" v "$UAT/data/baseline.gpkg" -c "$UAT/contracts/c00_reference.yml" --status never \| cmp - "$WORK/HP-01.json"` (po HP-01 – wynik porównywany na stdout vs plik) | kod 0, bajty identyczne z wynikiem `validate` (**obs.**) | `main.py:111-112`, `adapter_matrix.json:7` |
| USE-08 | `"$GL" validate "$UAT/data/baseline.gpkg" -c "$UAT/contracts/c00_reference.yml" --error-format json --bogus` | nadal tekst: `Error: No such option '--bogus'.` (kod 64) | `README.md:83-84` |

### 6.3 HP – ścieżka pozytywna

| ID | Dane / kontrakt | Kroki | Oczekiwany wynik | Źródło |
|---|---|---|---|---|
| **HP-01 [A]** | `baseline.gpkg` / `c00_reference.yml` | `v HP-01 baseline.gpkg c00_reference.yml`<br>`cmp "$WORK/HP-01.json" "$REPO/tests/conformance/v1/expected-json/baseline_gpkg.json" && echo ZGODNE`<br>`jq '{verdict, summary}' "$WORK/HP-01.json"` | `exit=0`; `verdict":"pass"`; `rules_declared 15, rules_completed 15, rules_not_evaluated 0, findings_total 0`; wszystkie 15 `rule_outcomes` mają `status":"completed"`; `provenance.details`: `dataset_artifact_format":"geopackage"`, `geometry_crs":"EPSG:2180"`, `validation_contract_id":"geolint-phase01-reference"`, `validation_contract_version":"1.0.0"`; `dataset_artifact_sha256` = `sha256:cca39e34ce9e72703cd9335f3b22e1f016dadb6d28edf54226913c53d0a4b5de`; `validation_contract_sha256` = `sha256:e012e841884986db2cffbfaa51d546d255b3f7c8050356aa6fef45bbdd2f9a12`; plik JSON 2942 B; na certyfikowanym stosie `cmp` zgodne (**obs.**) | `cases.json:20-64`, `README.md:62-69` |
| **HP-02 [A]** | `baseline.zip` / `c00_reference.yml` | `v HP-02 baseline.zip c00_reference.yml` | `exit=0`; pass; `dataset_artifact_format":"shapefile_zip"`; `dataset_artifact_sha256` = `sha256:6a7030b23c64f7963c89999389398614479a05a5d72a02db856f92f92b2e03ee`; bajty JSON = `expected-json/baseline_zip.json` (certyfikowany stos) | `cases.json:66-108` |
| **HP-03 [R]** | `baseline.gpkg` przez stdin | `cat "$UAT/data/baseline.gpkg" \| "$GL" validate - -c "$UAT/contracts/c00_reference.yml" --status never > "$WORK/HP-03.json"; echo "exit=${PIPESTATUS[1]}"; cmp "$WORK/HP-03.json" "$WORK/HP-01.json" && echo IDENTYCZNE`<br>wariant pusty stdin: `"$GL" validate - -c "$UAT/contracts/c00_reference.yml" --error-format json < /dev/null` | `exit=0`, JSON identyczny z HP-01 (**obs.**). Pusty stdin: `exit=2`, `{"…","kind":"dataset_artifact_access_failure","code":"dataset_artifact_access_failed","message":"Dataset Artifact is empty.",…}` (**obs.**). Kontrakt ze stdin **nie** jest obsługiwany: `-c -` → `exit=3`, `contract_access_failed` (**obs.**) | `README.md:42,50-51`, `_inputs.py:51-59`, `adapter_matrix.json:5` |
| **HP-04 [R]** | `baseline.gpkg` / `c00_reference.yml` | `v HP-04 baseline.gpkg c00_reference.yml`<br>`sqlite3 "$WORK/HP-04.gpkg" "select count(*) from findings; select verdict from validation_result;"` | Findings GeoPackage powstaje także dla PASS: `0` oraz `pass`; plik ok. 40 960 B (**obs.**) | `README.md:53-55`, `_publication.py:147-166` |
| **HP-05a/b [A]** | `baseline.gpkg` / `c_missing_layer_info.yml`, `c_missing_layer_warning.yml` | `v HP-05a baseline.gpkg c_missing_layer_info.yml`; `v HP-05b baseline.gpkg c_missing_layer_warning.yml` | `exit=0`, verdict `pass`, dokładnie 1 Finding `absent_layer/info/layer` (HP-05a) i `absent_layer/warning/layer` (HP-05b) – Findings nieblokujące nie zmieniają werdyktu; bajty = `expected-json/missing_layer_info.json` / `missing_layer_warning.json` | `cases.json:534-613`, `_severity.py:14-22` |

### 6.4 RT – każdy typ reguły: wariant zielony (p) i czerwony (f)

Cel: dla każdego z 11 typów reguł pokazać, że poprawne dane przechodzą, a celowo zepsute generują **dokładnie** wskazany Finding.
Komunikaty z kodu pozwalają zweryfikować treść (kolumna „Komunikat”, **obs.**). Wszystkie scenariusze **[A]**.

| ID | Dane | Kontrakt | Oczekiwany wynik | Komunikat / szczegóły (**obs.**) | Źródło reguły |
|---|---|---|---|---|---|
| RT-01p | `baseline.gpkg` | `r01_required_layers.yml` | 0 / pass / brak Findings | – | `required_layers.py:38-41` |
| RT-01f | `only_lines.gpkg` | `r01_required_layers.yml` | 1 / fail / `required_layers/error/layer` | „Required layer 'points' is missing.” | j.w. |
| RT-02p | `baseline.gpkg` | `r02_required_columns.yml` | 0 / pass | – | `required_columns.py:49-58` |
| RT-02f | `baseline.gpkg` | `c_missing_column.yml` | 1 / fail / `absent_column/error/field`; bajty = `missing_column.json` | „Required column 'absent' is missing from layer 'lines'.” | j.w.; `cases.json:496` |
| RT-03p | `baseline.gpkg` | `r03_field_types_string.yml` | 0 / pass | – | `field_types.py:58-80` |
| RT-03f | `baseline.gpkg` | `r03b_field_types_integer.yml` | 1 / fail / `line_id_type/error/field` | `details`: `actual_type":"string"`, `expected_type":"integer"`, `actual_source_type":{"name":"OFTString","subtype":"OFSTNone"}`; komunikat „… has source type 'OFTString/OFSTNone', not expected logical type 'integer'.” | j.w. |
| RT-03g | `int_line_id.gpkg` | `r03_field_types_string.yml` | 1 / fail / `line_id_type/error/field` (typ całkowity vs oczekiwany `string`) | – | j.w. |
| RT-03i | `int_line_id.gpkg` | `r03b_field_types_integer.yml` | 0 / pass | – | `_ogr.py:133-148` (mapowanie typów) |
| RT-04p | `baseline.gpkg` | `r04_unique_reject.yml` | 0 / pass | – | `unique_values.py:82-133` |
| RT-04f | `duplicate_id.gpkg` | `r04_unique_reject.yml` | 1 / fail / 2× `line_ids_unique/error/feature` (obiekty 0 i 1) | „… contains a duplicate value.”; `details.observed_value` zawiera `type`, `display`, `truncated`, `byte_length`, `sha256`; `diagnostic_geometry` = punkt reprezentatywny obiektu `(0 0)` i `(0 10)` | j.w. |
| RT-04n | `null_line_id.gpkg` | `r04_unique_reject.yml` | 1 / fail / 1× `line_ids_unique/error/feature` (obiekt 1) | „… contains a rejected null value.”; `observed_value.type":"null"` | j.w.; `unique_values.py:47-58` |
| RT-04i | `null_line_id.gpkg` | `r04b_unique_ignore.yml` (`null_policy: ignore`) | 0 / pass | NULL ignorowany | j.w. |
| RT-05p | `baseline.gpkg` | `r05_crs_present.yml` | 0 / pass | – | `crs_present.py:27-53` |
| RT-05f | `missing_line_crs.zip` | `r05_crs_present.yml` | 1 / fail / `lines_crs_present/error/layer/missing` | „Layer 'lines' has no coordinate reference system.” | j.w.; `cases.json:279` |
| RT-05u | `zip_bad_prj.zip` | `r05_crs_present.yml` | 1 / fail / `lines_crs_present/error/layer/unusable` | „… has an unusable coordinate reference system.” (nieczytelny `.prj` = CRS „unusable”, nie „missing”) | `shapefile_zip.py:239-247`, `_canonical.py:225-233` |
| RT-06p | `baseline.gpkg` | `r06_crs_matches.yml` | 0 / pass | – | `crs_matches.py:32-59` |
| RT-06f | `mismatched_crs.gpkg` | `r06_crs_matches.yml` | 1 / fail / `lines_crs_matches/error/layer` | `details`: `actual_crs":"EPSG:4326"`, `expected_crs":"EPSG:2180"` | j.w. |
| RT-06w | `wgs84_lines.gpkg` | `r13_wgs84_crs.yml` (`expected_crs: EPSG:4326`) | 0 / pass (porównanie CRS ignoruje kolejność osi) | tabela `findings` w Findings GeoPackage ma wtedy `srs_id` 4326 (**obs.**: CRS artefaktu = `expected_crs` kontraktu) | `crs_matches.py:44`, `_provenance.py:36` |
| RT-07p | `baseline.gpkg` | `r07_geometry_not_empty.yml` | 0 / pass | – | `geometry_not_empty.py:29-53` |
| RT-07n | `null_line.gpkg` | `r07_geometry_not_empty.yml` | 1 / fail / `lines_geometry_not_empty/error/feature/null` | „Feature 1 in layer 'lines' has null geometry.” | j.w. |
| RT-07e | `empty_geometry.gpkg` | `r07_geometry_not_empty.yml` | 1 / fail / `…/error/feature/empty` | „… has empty geometry.” | j.w. |
| RT-08p | `baseline.gpkg` | `r08_geometry_valid.yml` | 0 / pass | – | `geometry_valid.py:27-44` |
| RT-08f | `invalid_line.gpkg` | `r08_geometry_valid.yml` | 1 / fail / `lines_geometry_valid/error/feature/invalid` | `details`: `geometry_type`, `has_z`, `has_m` | j.w.; `cases.json:192` |
| RT-08z | `z_geometry.gpkg` | `r08_geometry_valid.yml` | 0 / pass (geometria 3D poprawna) | – | `tests/test_geometry_validation.py` (pokrycie: poprawne Z/M) |
| RT-09p | `baseline.gpkg` | `r09_coordinate_range.yml` (`bbox [0,0,10,10]`) | 0 / pass (punkty na granicy bbox są w zakresie, `<=`) | – | `coordinate_range.py:36-47` |
| RT-09f | `outside_boundary.gpkg` | `r09_coordinate_range.yml` | 1 / fail / `lines_coordinate_range/error/feature/out_of_range` | „… has coordinates outside the Boundary BBOX.”; `diagnostic_geometry` = pierwszy wierzchołek poza zakresem `(12 10)` | j.w. |
| RT-09g | `baseline.gpkg` | `c_boundary_narrow.yml` (`bbox [0,0,9,10]`) | 1 / fail / 2× `lines_coordinate_range/error/feature/out_of_range`; bajty = `boundary_narrow.json` | – | `cases.json:379` |
| RT-10p | `baseline.gpkg` | `r10_within_boundary.yml` (WKT litera L) | 0 / pass (`covers`: dotknięcie granicy dopuszczalne) | – | `within_boundary.py:32-62` |
| RT-10f | `outside_boundary.gpkg` | `r10_within_boundary.yml` | 1 / fail / `lines_within_boundary/error/feature/outside_boundary` | „… extends outside the Boundary.”; `diagnostic_geometry` (**obs.**) = `(10 10)` | j.w. |
| RT-10g | `baseline.gpkg` | `c_boundary_wkt.yml` (trójkąt) | 1 / fail / 1× `lines_within_boundary/…/outside_boundary`; bajty = `boundary_wkt.json` | – | `cases.json:420` |
| RT-11p | `baseline.gpkg` | `r11_endpoint_near_feature.yml` (1 m) | 0 / pass (odległości końców do najbliższych punktów = 1 m = próg; równość przechodzi) | – | `endpoint_near_feature.py:190-191` |
| RT-11f | `far_endpoints.gpkg` | `r11_endpoint_near_feature.yml` | 1 / fail / `endpoints_near_points/error/feature` | `details`: `distance_m":5`, `endpoint":[10,10]`, `max_distance_m":1`, `nearest_target_feature_ref":{"index":3}`; `diagnostic_geometry` = koniec linii `(10 10)` | `endpoint_near_feature.py:186-209` |
| RT-11e | `far_endpoints.gpkg` | `r11b_endpoint_loose.yml` (5 m) | 0 / pass (dokładnie 5 m = próg) | – | j.w. |
| RT-11s | `baseline.gpkg` | `c_endpoint_strict.yml` (0,5 m) | 1 / fail / 4× `endpoints_near_points/error/feature`; bajty = `endpoint_strict.json` | – | `cases.json:332` |
| RT-11c | `closed_and_polygon_lines.gpkg` | `r11_endpoint_near_feature.yml` | 1 / fail / 2 Findings: `…/feature/closed_line` i `…/feature/nonlinear_geometry` (brak „zewnętrznych” końców) | „… has no outer line endpoints.” | `endpoint_near_feature.py:91-101,133-151` |

### 6.5 SEV – severity i werdykt [A]

Kryterium: tylko `error` i `critical` są blokujące; `info`/`warning` zostają w Findings, ale werdykt pozostaje PASS (`_severity.py:14-22`, `CONTEXT.md:79-85`).

| ID | Dane / kontrakt | Oczekiwany wynik |
|---|---|---|
| SEV-01 | `baseline.gpkg` / `r12_severity_warning_only.yml` | 0 / pass / 1 Finding `optional_extra_layer/warning/layer`; `summary.findings_warning=1`, `findings_blocking=0` |
| SEV-02 | `baseline.gpkg` / `r12b_severity_critical.yml` | 1 / fail / 1 Finding `optional_extra_layer/critical/layer`; `findings_critical=1`, `findings_blocking=1` |
| SEV-03 | `baseline.gpkg` / `c_missing_layer_critical.yml` | 1 / fail / `absent_layer/critical/layer`; bajty = `missing_layer_critical.json` (`cases.json:614`) |

### 6.6 DEP – zależności reguł i `not_evaluated` [A]

Cel: Finding blokujący na „prerekwizycie” (warstwa/pole/CRS) wstrzymuje reguły zależne (`not_evaluated` z `root_blocking_finding_ids`),
a Finding na pojedynczym obiekcie wyklucza tylko ten obiekt – reszta jest nadal oceniana (`_run.py:115-135`, `_validation.py:69-101`).

| ID | Dane / kontrakt | Oczekiwany wynik | Źródło |
|---|---|---|---|
| DEP-01 | `mismatched_crs.gpkg` / `c00_reference.yml` | 1 / fail / 1 Finding `lines_crs_matches/error/layer`; **3** reguły `not_evaluated` (`endpoints_near_points`, `lines_within_boundary`, `lines_coordinate_range`), każda z `root_blocking_finding_ids:["F000001"]`; bajty = `mismatched_crs.json` | `cases.json:230-277` |
| DEP-02 | `missing_line_crs.zip` / `c00_reference.yml` | 1 / fail / `lines_crs_present/error/layer/missing`; **4** `not_evaluated` (dochodzi `lines_crs_matches`); bajty = `missing_line_crs.json` | `cases.json:279-330` |
| DEP-03 | `only_lines.gpkg` / `c00_reference.yml` | 1 / fail / `required_layers/error/layer`; **5** `not_evaluated` (wszystkie reguły warstwy `points` i `endpoints_near_points`) (**obs.**) | `_facts.py:16-24` |
| DEP-04 | `null_line.gpkg` / `c00_reference.yml` | 1 / fail / 1 Finding (obiekt NULL); **0** `not_evaluated` – drugi obiekt nadal oceniany; bajty = `null_line.json` | `cases.json:153-190` |
| DEP-05 | `invalid_line.gpkg` / `c00_reference.yml` | 1 / fail / `lines_geometry_valid/error/feature/invalid`; 0 `not_evaluated`; bajty = `invalid_line.json` | `cases.json:192-228` |
| DEP-06 | `duplicate_id.gpkg` / `c00_reference.yml` | 1 / fail / 2× `line_ids_unique`; 0 `not_evaluated`; bajty = `duplicate_id.json` | `cases.json:110-151` |

Kolejność Findings w wyniku: według kolejności deklaracji reguły w kontrakcie, potem rodzaj celu (dataset < layer < field < feature),
warstwa, pole, indeks obiektu… (`src/geolint_core/_findings.py:149-176`); identyfikatory `F000001…` nadawane po tym uporządkowaniu (`:56-58`).
Kryterium: `check_result.py` (OUT-01) potwierdza sekwencyjność `finding_id`.

### 6.7 GEO – przypadki brzegowe geometrii i CRS

| ID | Dane / kontrakt | Oczekiwany wynik | Uwagi / źródło |
|---|---|---|---|
| GEO-01 **[A]** | `empty_features.gpkg` (0 obiektów w obu warstwach) / `c00_reference.yml` | **obs.**: 0 / pass / brak Findings. Dane puste przechodzą wzorcowy kontrakt | Oczekiwanie nie wynika z żadnego dokumentu ani testu (rozdz. 9, **O-2**); scenariusz rejestruje zachowanie faktyczne i wymaga decyzji właściciela |
| GEO-02 **[A]** | `z_geometry.gpkg` / `c00_reference.yml` | 0 / pass (linie 3D akceptowane przez wszystkie 15 reguł) | `geometry_valid.py:37-43` (raportuje `has_z`/`has_m`), `tests/test_geometry_validation.py` |
| GEO-03 **[A]** | `empty_geometry.gpkg` / `c00_reference.yml` | 1 / fail / `lines_geometry_not_empty/error/feature/empty`, 0 `not_evaluated` | `geometry_not_empty.py:45-53` |
| GEO-04 **[R]** | `baseline.zip` przepakowany z katalogiem `delivery/` (`nested.zip`) | 0 / pass – nazwa warstwy to rdzeń nazwy pliku (`stem.name`), katalogi są dozwolone (**obs.**) | `shapefile_zip.py:171-175,192-193` |
| (przekrojowo) | RT-05u, RT-06w, RT-07e, RT-08z, RT-11c, DAT-08 | patrz 6.4, 6.9 | |

GEO-04, kroki: zbuduj archiwum z prefiksem katalogu (Python: `zipfile`, `writestr('delivery/'+n, data)` dla każdego członka `baseline.zip`) i uruchom `v GEO-04 …` – w paczce nie ma tego pliku, bo jest to wariant jednorazowy.

### 6.8 CTR – kontrakt niepoprawny lub nieczytelny

Cel: każdy błąd w kontrakcie kończy się **kodem 3** i **bez** wyniku/werdyktu; diagnostyka wskazuje `code` i ścieżkę `path` (po nazwach ze schematu,
nigdy po tekście użytkownika: `$.<field>`, `$.<key>`). Kontrakt jest sprawdzany **przed** odczytem danych (CTR-32). Wszystkie **[A]** na `baseline.gpkg`
z `--error-format json`; oczekiwane `kind":"contract_validation_failure"`, `code":"contract_validation_failed"`, `message":"Validation Contract is structurally or semantically invalid."`,
`details.schema_version":1`, a lista `details.diagnostics[]` zawiera wskazane kody (diagnostyki posortowane po `(path, code)`: `_contract_validation_failure.py:39-51`).
Dopuszczalne są kody dodatkowe (kolumna „Inne kody”) – występują razem z głównym.

| ID | Plik (`$UAT/contracts/`) | Wada | Kod główny (path, **obs.**) | Inne kody (**obs.**) | Źródło |
|---|---|---|---|---|---|
| CTR-01 | `x01_malformed_yaml.yml` | niezamknięty nawias | `malformed_yaml` (`$`) | `malformed_yaml` (zdublowany) | `_untrusted_yaml.py:130-135` |
| CTR-02 | `x02_alias.yml` | kotwica + alias | `forbidden_yaml_alias` (`$`) | 3 diagnostyki tego kodu | `_untrusted_yaml.py:212-227` |
| CTR-03 | `x03_forbidden_tag.yml` | `!!python/object/apply:os.getcwd` | `forbidden_yaml_tag` (`$.expected_crs`) | – | `_untrusted_yaml.py:330-335` |
| CTR-04 | `x04_unknown_field.yml` | nieznany klucz główny | `unknown_field` (`$.<field>`) | – | `_schema.py:304-306` |
| CTR-05 | `x05_schema_version_2.yml` | `schema_version: 2` | `unsupported_schema_version` (`$.schema_version`) | – | `_schema.py:97-106` |
| CTR-06 | `x06_missing_expected_crs.yml` | brak `expected_crs` | `missing_required_field` (`$.expected_crs`) | `invalid_expected_crs` | `_schema.py:129-139` |
| CTR-07 | `x07_lowercase_epsg.yml` | `epsg:2180` | `invalid_expected_crs` (`$.expected_crs`) | – | `_schema.py:137` (wzorzec `EPSG:[1-9]\d*`) |
| CTR-08 | `x08_version_not_semver.yml` | `contract_version: 1.0` | `invalid_contract_version` | – | `_schema.py:118-127` |
| CTR-09 | `x09_unknown_rule_type.yml` | `type: no_such_rule` | `unknown_rule_type` (`$.rules[0].type`) | – | `_schema.py:50-60` |
| CTR-10 | `x10_bad_severity.yml` | `severity: fatal` | `invalid_rule_severity` (`$.rules[0].severity`) | – | `_schema.py:61-71` |
| CTR-11 | `x11_duplicate_rule_id.yml` | powtórzone `rule_id` | `duplicate_rule_id` (`$.rules[1].rule_id`) | – | `_schema.py:42-49` |
| CTR-12 | `x12_empty_rules.yml` | `rules: []` | `missing_rules` (`$.rules`) | – | `_schema.py:169-183` |
| CTR-13 | `x13_missing_boundary.yml` | `within_boundary` bez `boundary` | `missing_boundary` (`$.boundary`) | – | `_needs.py:64-73` |
| CTR-14 | `x14_bad_bbox.yml` | `bbox: [10,0,0,10]` (minx > maxx) | `invalid_boundary` (`$.boundary.bbox`) | – | `_boundary.py:49-61` |
| CTR-15 | `x15_wkt_not_polygon.yml` | `wkt: 'POINT (1 1)'` | `invalid_boundary` (`$.boundary.wkt`) | – | `_boundary.py:68-92` |
| CTR-16 | `x16_endpoint_geographic_crs.yml` | `endpoint_near_feature` przy `EPSG:4326` | `invalid_endpoint_crs` (`$.expected_crs`) | – | `_needs.py:76-85`, `endpoint_near_feature.py:222` |
| CTR-17 | `x17_non_blocking_provider.yml` | `required_layers` ma severity `warning`, a inna reguła go wymaga | `non_blocking_prerequisite_provider` (`$.rules[0].severity`) | – | `_plan.py:127` |
| CTR-18 | `x18_missing_provider.yml` | `field_types` bez `required_columns` | `missing_prerequisite_provider` (`$.rules[1]`) | – | `_plan.py:119` |
| CTR-19 | `x19_repeated_selector.yml` | dwie reguły `crs_present` dla tej samej warstwy | `repeated_rule_selector` (`$.rules[2]`, `$.rules[3]`) | `duplicate_prerequisite_provider` | `_plan.py:107,143` |
| CTR-20 | `x20_max_distance_zero.yml` | `max_distance_m: 0` | `invalid_max_distance` (`$.rules[9].config.max_distance_m`) | – | `endpoint_near_feature.py:51-62` |
| CTR-21 | `x21_bad_expected_type.yml` | `expected_type: number` | `invalid_expected_type` | – | `field_types.py:22,43-55` (dozwolone: boolean, integer, real, string, date, time, datetime, binary; `json` i `uuid` wykluczone) |
| CTR-22 | `x22_bad_null_policy.yml` | `null_policy: maybe` | `invalid_null_policy` | – | `unique_values.py:47-58` |
| CTR-23 | `x23_duplicate_key.yml` | dwa razy `contract_id` | `duplicate_key` (`$.contract_id`) | – | `_untrusted_yaml.py:392-399` |
| CTR-24 | `x24_two_documents.yml` | dwa dokumenty YAML (`---`) | `multiple_documents` (`$`) | – | `_untrusted_yaml.py:139-148` |
| CTR-25 | `x25_invalid_utf8.yml` | bajty `\xff\xfe` | `invalid_utf8` (`$`) | – | `_untrusted_yaml.py:118-128` |
| CTR-26 | `x26_unknown_rule_config_key.yml` | nieznany klucz w `config` (`strict: x`) | `unknown_field` (`$.rules[0].config.<field>`) | – | `required_layers.py:47` |
| CTR-27 | `x27_bad_contract_id.yml` | `UAT_BAD` (wielkie litery, podkreślnik) | `invalid_contract_id` | – | `_schema.py:107-117` |
| CTR-28 | `x28_missing_suggested_action.yml` | brak `suggested_action` | `missing_required_field` (`$.rules[0].suggested_action`) | `invalid_suggested_action` | `_schema.py:72-80` |
| CTR-29 | `x30_boolean_scalar.yml` | skalar logiczny `strict: true` | `forbidden_yaml_tag` – **uwaga użytkowa**: *dowolna* wartość logiczna (`true/false/yes/no`) lub data/czas w kontrakcie jest odrzucana jako zabroniony tag; dozwolone są tylko mapa, sekwencja, tekst, int, float, null | – | `_untrusted_yaml.py:34-40,330-335` |
| CTR-30 | `x29_empty_file.yml` (0 B) | pusty plik | **inny rodzaj**: `kind":"contract_access_failure"`, `code":"contract_access_failed"`, `message":"Validation Contract is empty."` (tryb tekstowy), kod 3 | – | `_inputs.py:41-42`, `_outcomes.py:89-96` |
| CTR-31 | `nie_istnieje.yml` | brak pliku | `contract_access_failure` / `contract_access_failed`, `message":"Validation Contract could not be read."`, kod 3 | – | `_inputs.py:36-40` |
| CTR-32 | `unsupported.bin` + `x10_bad_severity.yml` | niepoprawny kontrakt **i** nieobsługiwane dane | kod **3** (kontrakt wygrywa z danymi; nie 4) | – | `cases.json:680-704`, `main.py:94-95` |

Dodatkowo (kontrakt poprawny składniowo, ale zakazane konstrukcje): plik z kluczem `<<` (zwykłym) → `forbidden_yaml_tag` + `invalid_mapping_key`; z kluczem `'<<'` w cudzysłowie → `forbidden_yaml_alias`
(oba odrzucane, kody różne – znana niespójność **D13**, `docs/core-phase1-acceptance.md:360-364`) (**obs.**).
Limity bezpieczeństwa kontraktu (źródło 1 MiB, 20 000 węzłów, głębokość 32, skalar 512 KiB, klucz 256 B, tekst 4096 B, identyfikator 128 B, ≤256 reguł, WKT ≤10 000 pozycji współrzędnych)
mają testy generowane (`tests/test_generated_contract_safeguards.py`); UAT ich nie powtarza (`_untrusted_yaml.py:25-29`, `_schema.py:166,180,205-212`).

**KG-01 [R] – znane odstępstwo, rejestrować bez „naprawiania” oceny.** Kontrakt z tagiem rdzenia na złym typie węzła, np. `expected_crs: !!int abc`:
`"$GL" validate "$UAT/data/baseline.gpkg" -c <plik> --error-format json` → **obs.** `exit=2`, `kind":"technical_failure"`, `category":"engine_failure"`, `code":"engine_internal_error"`
(a nie kod 3). Udokumentowane jako **D2** (`docs/core-phase1-acceptance.md:316-320`). Oczekiwanie UAT = faktyczne zachowanie; scenariusz kończy się „ZALICZONY z uwagą” i wpisem w ryzykach.

### 6.9 DAT – dane wejściowe nieczytelne lub nieobsługiwane [A]

Cel: błąd danych to **Technical Failure**, nie FAIL; brak wyniku, brak plików wyjściowych; kod `4` dla nieobsługiwanego formatu, `2` dla pozostałych
(`CONTEXT.md:65-67`, `_technical_failure.py:22-55`, `_outcomes.py:60-76`). Kontrakt: `c00_reference.yml`; `--error-format json`.

| ID | Dane | Oczekiwany wynik (**obs.**) | Źródło |
|---|---|---|---|
| DAT-01 | `plain_sqlite.db` (SQLite bez Application ID GPKG) | `exit=4`, `kind":"technical_failure"`, `category":"unsupported_format"`, `code":"unsupported_dataset_artifact_format"`, `suggested_action":"Provide one GeoPackage or a ZIP archive containing Shapefiles."`, `details":{}` | `geopackage.py:45-52`, `_outcomes.py:69-74` |
| DAT-02 | `not_a_dataset.txt` | jw. | `_dataset_artifact/__init__.py:45-50` |
| DAT-03 | `unsupported.bin` | jw.; wzorzec: `tests/conformance/v1/expected-errors/unsupported.json` | `cases.json:706-730` |
| DAT-04 | `malformed.gpkg` (obcięty) | `exit=2`, `category":"unreadable_input"`, `code":"dataset_artifact_unreadable"`, `message":"Dataset Artifact could not be read completely."`, `details":{"format":"geopackage"}` | `expected-errors/malformed.json`, `cases.json:732` |
| DAT-05 | `truncated.zip` (obcięty ZIP, sygnatura `PK` poprawna) | `exit=2`, `details":{"format":"shapefile_zip"}` | `shapefile_zip.py:35,83-92` |
| DAT-06 | `incomplete.zip` | `exit=2`, `details":{"format":"shapefile_zip","reason":"incomplete_shapefile"}` | `shapefile_zip.py:188-191` |
| DAT-07 | `unsafe.zip` (`..` w ścieżce) | `exit=2`, `details.reason":"unsafe_archive_member"` | `shapefile_zip.py:274-289` |
| DAT-08 | `zip_extra_member.zip` (dodatkowy `README.txt`) | `exit=2`, `details.reason":"unsupported_archive_member"` – **uwaga użytkowa**: archiwum może zawierać wyłącznie składniki `.shp .shx .dbf .prj .cpg`; inny plik odrzuca całość. Tryb tekstowy: `Dataset Artifact could not be read completely. [format=shapefile_zip, reason=unsupported_archive_member]` | `shapefile_zip.py:46,174-175`, `_presentation.py:94-101` |
| DAT-09 | `empty_file.gpkg` (0 B) | `exit=2`, `kind":"dataset_artifact_access_failure"`, `code":"dataset_artifact_access_failed"`, `message":"Dataset Artifact is empty."` (nie jest to Technical Failure rdzenia, tylko błąd dostępu CLI) | `_inputs.py:58-59`, `_outcomes.py:106-113` |
| DAT-10 | plik nie istnieje (a także katalog zamiast pliku – **obs.** to samo) | `exit=2`, `code":"dataset_artifact_access_failed"`, `message":"Dataset Artifact could not be read."` | `_inputs.py:56-57` |

Reguły rozpoznania formatu (do świadomego testu): GeoPackage = nagłówek SQLite `SQLite format 3\0` i Application ID `GP10|GP11|GPKG`; ZIP = sygnatura `PK\x03\x04|\x05\x06|\x07\x08`
(`geopackage.py:32-35,45-52`, `shapefile_zip.py:35,83-84`). Surowy plik `.shp` i plik `.geojson` → `exit=4` (**obs.**, Dodatek – krok ręczny: `unzip -p "$UAT/data/baseline.zip" lines.shp > "$WORK/lines_only.shp"`).
Nazwy warstw/pól różniące się tylko wielkością liter są odrzucane jako niejednoznaczne (`_dataset_artifact/__init__.py:109-111`; test `test_public_validation_rejects_ambiguous_layer_names`).

### 6.10 PRE – kolejność rozstrzygania błędów [R]

Cel: zgodnie z implementacją najpierw rozstrzygane są: **profil wykonania/opcje** → **miejsce wyjścia (preflight)** → **kontrakt** → **dane**
(`main.py:84-105`, `docs/adr/0001-click-cli-adapter.md:22-25`).

| ID | Polecenie (`E=--error-format json`) | Oczekiwany wynik (**obs.**) |
|---|---|---|
| PRE-01 | `"$GL" validate brak.gpkg -c brak.yml --json nieistniejacy_katalog/x.json --limit foo=1 --error-format json` | `exit=64`, `kind":"cli_configuration_error"`, `code":"invalid_execution_profile"` |
| PRE-02 | to samo bez `--limit foo=1` | `exit=5`, `kind":"artifact_generation_failure"`, `code":"invalid_artifact_destination"` |
| PRE-03 | `"$GL" validate brak.gpkg -c brak.yml --error-format json` | `exit=3`, `kind":"contract_access_failure"` (brak pliku kontraktu przed brakiem pliku danych) |
| PRE-04 | = CTR-32 | `exit=3` |

### 6.11 OUT – artefakty wyjściowe

**OUT-01 [R/A] – walidacja kształtu kanonicznego JSON (`result_schema_version` 2).**
W repozytorium **nie ma** pliku JSON Schema wyniku (eksport JSON Schema jest poza zakresem, `docs/core-phase1-acceptance.md:377`); dlatego `check_result.py` (Dodatek C) odtwarza
kształt z kodu `src/geolint_core/_result_schema.py:92-99,138-231` i niezmienniki z `src/geolint_core/_validation_result.py` (`README.md:108-119`).
```bash
for j in "$WORK"/*.json; do g="${j%.json}.gpkg"; [ -f "$g" ] && { echo "$j: $(python3 check_result.py "$j" "$g" | tail -1)"; }; done
# kontrola negatywna: sfałszowany werdykt musi zostać wykryty
python3 - <<'PY'
import json, os
w = os.environ["WORK"]; d = json.load(open(f"{w}/RT-04f.json")); d["verdict"] = "pass"
open(f"{w}/neg.json", "w").write(json.dumps(d, separators=(",", ":")))
PY
python3 check_result.py "$WORK/neg.json" "$WORK/RT-04f.gpkg"; echo "exit=$?"
```
Oczekiwane: każdy plik `WYNIK: ZALICZONO` (**obs.**: 53 z 53 po przebiegu sterownika); kontrola negatywna → `exit=1` i 3 linie `FAIL` (werdykt, werdykt GPKG, `result_sha256`).
Sprawdzane: brak BOM i brak końcowego `\n` (`README.md:42,108-110`, `tests/corpus/json_v1/README.md:17`), klucze każdego poziomu, `result_schema_version==2`, słowniki (`target.kind`, `severity`, `dataset_artifact_format`),
formaty `sha256:<64 hex>`, sekwencyjne `finding_id`, spójność `summary` z `findings`, `verdict==FAIL ⇔ istnieje finding blokujący`, `rules_completed+rules_not_evaluated==rules_declared`,
`status:not_evaluated ⇔ niepuste root_blocking_finding_ids`, oraz (przy GPKG) integralność SQLite, `application_id=GPKG`, 1 wiersz `validation_result`, `result_sha256==sha256(plik JSON)`, zgodność liczby i kolejności wierszy `findings`.

**OUT-02 [R] – Findings GeoPackage otwarty narzędziami GIS.** Na wyniku RT-04f (2 Findings):
```bash
ogrinfo -so "$WORK/RT-04f.gpkg"
sqlite3 -header "$WORK/RT-04f.gpkg" \
 "select table_name,data_type,srs_id from gpkg_contents;
  select * from gpkg_geometry_columns;
  select fid,finding_id,rule_id,severity,target_kind,layer_name,field_name,feature_index from findings;
  select id,artifact_schema_version,result_schema_version,verdict,validation_contract_id,validation_contract_version from validation_result;"
ogrinfo -al -geom=WKT "$WORK/RT-04f.gpkg" findings | grep -E "finding_id|POINT"
test "$(sqlite3 "$WORK/RT-04f.gpkg" 'select result_sha256 from validation_result')" = "sha256:$(sha256sum "$WORK/RT-04f.json" | cut -d' ' -f1)" && echo "HASH ZGODNY"
```
Oczekiwane (**obs.**): `ogrinfo -so` wymienia `1: findings (Point)` i `2: validation_result (None)`; `gpkg_contents`: `validation_result|attributes|` (puste `srs_id`) i `findings|features|2180`;
`gpkg_geometry_columns`: `findings|geom|POINT|2180|0|0`; dwa wiersze `findings` (`F000001`,`F000002`, `line_ids_unique`, `error`, `feature`, `lines`, puste `field_name`, `feature_index` 0 i 1);
`validation_result`: `1|2|2|fail|uat-r04|1.0.0`; geometrie `POINT (0 0)` i `POINT (0 10)`; `HASH ZGODNY`. Układ DDL: `_result_schema.py:32-60`; rejestracja tabel: `_findings_geopackage.py:79-100`;
`application_id`=`GPKG`, `user_version`=10300: `_findings_geopackage.py:56-57`. (Opcjonalnie otworzyć plik w QGIS: warstwa punktowa `findings` w EPSG:2180 – nie wykonano w przebiegu przygotowawczym.)

**OUT-03 [R]** – patrz HP-04 (PASS → pusta tabela `findings`). Dodatkowo dla FAIL z `diagnostic_geometry:null` (np. RT-06f, finding warstwy): `select count(*) from findings where geom is null` → 1 (`check_result.py` sprawdza równoważność `geom NOT NULL ⇔ diagnostic_geometry != null`).

**OUT-04 [R] – miejsca docelowe plików.** Zasady: katalog nadrzędny musi istnieć, cel musi być zwykłym plikiem, ISTNIEJĄCY plik chroni `--replace`, JSON i GPKG muszą być różne i nie mogą być aliasem wejścia,
publikacja przez plik tymczasowy + `fsync` + weryfikacja + dowiązanie/zamiana (`README.md:62-69`, `_publication.py:60-114,194-224`).
```bash
O="$WORK/out04"; mkdir -p "$O"; B="$UAT/data/baseline.gpkg"; K="$UAT/contracts/c00_reference.yml"
"$GL" validate "$B" -c "$K" --json "$O/r.json" --findings "$O/f.gpkg"; echo "a) exit=$?"            # 0, stdout puste
sha256sum "$O/r.json" > "$O/r.sha"
"$GL" validate "$B" -c "$K" --json "$O/r.json" --findings "$O/f.gpkg" --error-format json; echo "b) exit=$?"   # 5
sha256sum -c "$O/r.sha"                                                                              # OK: plik nienaruszony
"$GL" validate "$B" -c "$K" --json "$O/r.json" --findings "$O/f.gpkg" --replace; echo "c) exit=$?"   # 0
"$GL" validate "$B" -c "$K" --json "$O/brak/r.json" --error-format json; echo "d) exit=$?"            # 5
"$GL" validate "$B" -c "$K" --json "$O/same" --findings "$O/same" --error-format json; echo "e) exit=$?"  # 5
cp "$B" "$O/in.gpkg"; "$GL" validate "$O/in.gpkg" -c "$K" --json "$O/in.gpkg" --replace --error-format json; echo "f) exit=$?"  # 5
cmp "$O/in.gpkg" "$B" && echo "wejście nienaruszone"
"$GL" validate "$B" -c "$K" --json /dev/null --replace --error-format json; echo "g) exit=$?"           # 5 (nie zwykły plik)
stat -c '%a %n' "$O/r.json" "$O/f.gpkg"; ls -A "$O"
```
Oczekiwane (**obs.**): a) 0; b) 5 z dokumentem `{"cli_error_schema_version":2,"exit_code":5,"kind":"artifact_generation_failure","code":"invalid_artifact_destination","message":"An output destination is unsafe or could not be published.","suggested_action":"Choose a safe output destination.","details":{}}` i `r.json: OK`;
c) 0; d), e), f), g) → 5 z tym samym kodem; w f) wejście nienaruszone; po wszystkich krokach w katalogu tylko `f.gpkg r.json r.sha in.gpkg` (brak śladów `.r.json.*.tmp`).
**Obserwacja:** pliki powstają z uprawnieniami `600` (`-rw-------`) – nie opisane w dokumentacji ani testach (rozdz. 9, **O-4**).
Przypadki niemożliwe do wywołania bez wstrzykiwania awarii (nie wykonywane w UAT): błąd zapisu Findings po opublikowaniu JSON (kod 5 + „Completed Verdict” na stderr), przerwany pipe stdout:
`tests/test_cli_outcomes.py:225-277`, `tests/test_cli_artifact_publication.py:148-216`.

**OUT-05 [R] – stdout/stderr.** `"$GL" validate "$B" -c "$K" --status always 2>"$WORK/e.txt" >"$WORK/o.json"; tail -c1 "$WORK/o.json" | xxd -p` → `7d` (ostatni bajt `}` – brak `\n`); `e.txt` zawiera blok statusu (6 linii dla PASS); stdout zawiera wyłącznie JSON.
Dla FAIL (`duplicate_id.gpkg`) stdout nadal zawiera JSON, kod 1. Dla błędów stdout jest puste (`README.md:42`, `_outcomes.py:148-157`).

**OUT-06 [R] – format błędów.** Ten sam błąd w dwóch trybach:
`"$GL" validate "$UAT/data/zip_extra_member.zip" -c "$K"` →  `Dataset Artifact could not be read completely. [format=shapefile_zip, reason=unsupported_archive_member]`;
z `--error-format json` → jedna linia JSON zakończona `\n` z kluczami `cli_error_schema_version`(2), `exit_code`, `kind`, `category`, `code`, `message`, `suggested_action`, `details` (`_presentation.py:72-93`).
**Obserwacja:** w trybie tekstowym kontrakt niepoprawny pokazuje tylko ogólny komunikat „Validation Contract is structurally or semantically invalid.”; kody i ścieżki diagnostyk są widoczne tylko w trybie `json` (`_presentation.py:94-101`; rozdz. 9, **O-3**).

**OUT-07 [R] – status.**
| Wariant | Polecenie | Oczekiwane (**obs.**) |
|---|---|---|
| `never` | `… --status never` | stderr puste przy sukcesie |
| `always` | `… --status always` (stderr przekierowany) | `Validating Dataset Artifact…`, `Verdict: PASS`, `Findings: 0 total, 0 blocking, 0 non-blocking (critical 0, error 0, warning 0, info 0)`, `Validation Contract: geolint-phase01-reference@1.0.0`, `Canonical JSON: <ścieżka lub stdout>`, [`Findings GeoPackage: …`], `Complete Findings: …` |
| `auto`, stderr nie jest terminalem | (domyślne) | nic poza błędami |
| `auto`, terminal | `script -qec "$GL validate … --json $WORK/tty.json --replace" /dev/null` | pełny blok jak w `always`, w tym podgląd Findings |
| FAIL | `v` na `duplicate_id.gpkg` z `--status always` | `Verdict: FAIL`, `Findings: 2 total, 2 blocking …`, linie `F000001 [error] line_ids_unique (kind=feature, layer=lines, feature_ref={'index': 0}): Field 'line_id' in layer 'lines' contains a duplicate value. Action: Give each line a unique ID.` |
| FAIL, >10 Findings | STR-03 | dokładnie 10 linii Findings + `Preview truncated: N more Findings.` (dla FAIL podgląd zawiera tylko blokujące) |
Źródło: `_presentation.py:104-169`, `README.md:78-83`. Pełny stan `auto`+terminal nie jest zdefiniowany testem przez nazwę (wniosek z przeszukania `tests/`), więc kontrola ręczna ma wartość.

### 6.12 DET – powtarzalność wyniku [R]

Zasada: te same bajty Dataset Artifact + te same bajty kontraktu + zgodny silnik ⇒ bajtowo te same JSON (ADR 0002: `docs/adr/0002-backend-invariant-validation-result.md:5-10`);
wynik nie zawiera czasu, hosta ani ścieżek (`CONTEXT.md:87-89`).
```bash
D="$UAT/data/duplicate_id.gpkg"; K="$UAT/contracts/c00_reference.yml"; T="$WORK/det"; mkdir -p "$T/other"
for i in 1 2; do "$GL" validate "$D" -c "$K" --json "$T/run$i.json" --findings "$T/run$i.gpkg" --replace --status never; done
cmp "$T/run1.json" "$T/run2.json" && echo "DET-01 JSON identyczny"
sha256sum "$T/run1.json"        # 6b566c1af32bc7ee143df43d0a18e0a38f2faeb4bba89e5189a474687276f137 (cases.json:148)
cp "$D" "$T/other/renamed_copy.gpkg"; cp "$K" "$T/other/contract_renamed.yaml"
( cd "$T/other" && PYTHONHASHSEED=123 LC_ALL=C "$GL" validate renamed_copy.gpkg -c contract_renamed.yaml --json ../run3.json --status never )
cmp "$T/run1.json" "$T/run3.json" && echo "DET-02 JSON identyczny (inna nazwa, katalog, locale, hash seed, nazwa kontraktu)"
cat "$D" | "$GL" validate - -c "$K" --status never | cmp - "$T/run1.json" && echo "DET-03 stdin == ścieżka"
cmp "$T/run1.gpkg" "$T/run2.gpkg" && echo "DET-06 GPKG bajtowo identyczny (to samo środowisko)"
( cat "$K"; echo "# komentarz" ) > "$T/other/contract_comment.yml"
"$GL" validate "$D" -c "$T/other/contract_comment.yml" --json "$T/run5.json" --status never
python3 - <<'PY'
import json, os
t = os.environ["WORK"] + "/det"
a, b = (json.load(open(f"{t}/run{i}.json")) for i in (1, 5))
print("różnią się klucze provenance:", [k for k in a["provenance"] if a["provenance"][k] != b["provenance"][k]],
      "| findings równe:", a["findings"] == b["findings"], "| verdict równy:", a["verdict"] == b["verdict"])
PY
```
Oczekiwane (**obs.**): trzy wiadomości „identyczny/== ”; `sha256` JSON = `6b566c1a…f137` zgodnie z korpusem; po zmianie bajtów kontraktu różni się **wyłącznie** `validation_contract_sha256`
(`['validation_contract_sha256'] | findings równe: True | verdict równy: True`). Plik GPKG był bajtowo identyczny w tym samym środowisku, ale dokumentacja tego **nie gwarantuje**
(`tests/conformance/v1/README.md:53-55` – porównuje się wartości logiczne, nie skróty plików); traktować jako obserwację, nie kryterium obowiązkowe.
`gpkg_contents.last_change` jest stałe `2000-01-01T00:00:00.000Z` (`_findings_geopackage.py:91`).

**DET-04 [R] – wzorce korpusu (tylko na certyfikowanym stosie, ENV-02).**
```bash
"$REPO/.venv/bin/python" - <<'PY'
import json, os, filecmp, subprocess
repo, uat, work = os.environ["REPO"], os.environ["UAT"], os.environ["WORK"]
F = f"{repo}/tests/conformance/v1"
for c in json.load(open(f"{F}/cases.json"))["cases"]:
    e = c["expected"]
    if e["family"] != "result": continue
    out = f"{work}/det/{c['id']}.json"
    extra = ["--limit", "max_source_bytes=77824"] if c["id"] == "source_exact" else []
    subprocess.run([os.environ["GL"], "validate", f"{F}/{c['package']['path']}", "-c", f"{F}/{c['contract']['path']}",
                    "--json", out, "--replace", "--status", "never", *extra])
    print(c["id"], "BAJTY ZGODNE" if filecmp.cmp(out, f"{F}/{e['json']}", shallow=False) else "RÓŻNICA")
PY
```
Oczekiwane (**obs.**): 16 przypadków wynikowych, wszystkie `BAJTY ZGODNE` (po jednym dla każdej pozycji `family: result` w `cases.json`). Na stosie innym niż certyfikowany różnica bajtowa jest dopuszczalna;
wtedy kryterium = zgodność werdyktu, Findings i Rule Outcomes (`tests/conformance/v1/README.md:50-52`).

### 6.13 LIM – limity zasobów, profil wykonania, termin, przerwanie

Cel: przekroczenie limitu lub terminu to Technical Failure (kod 2, bez wyniku) z nazwą pola i wartością; błędna konfiguracja to kod 64 **przed** odczytem kontraktu i danych (`README.md:201-204`, `_execution_profile.py` CLI `:91-137`).
Domyślny profil `phase01-local-v1` i 600 s: `src/geolint_core/_execution_profile.py:66-85,124-128`.

| ID | Dane / kontrakt | Opcje | Oczekiwany wynik (**obs.**) | Źródło |
|---|---|---|---|---|
| LIM-01 [A] | `duplicate_id.gpkg` / `c00_reference.yml` | `--limit max_findings=1` | `exit=2`, `category":"limit_exceeded"`, `code":"validation_work_limit_exceeded"`, `details":{"limit":"max_findings","configured_value":1}`. Tryb tekstowy: `Validation exceeds a configured resource limit. [limit=max_findings, configured_value=1]` | README `:196-204` |
| LIM-02 [A] | j.w. | `--limit max_findings=2` | `exit=1`, 2 Findings (równość limitu jest dopuszczalna) | `docs/stress-calibration.md:14-20` |
| LIM-03 [A] | `baseline.gpkg` / ref. | `--limit max_layers=1` | `exit=2`, `details.limit":"max_layers"` | `_execution_profile.py:31` |
| LIM-04 [A] | `baseline.gpkg` (77 824 B) | `--limit max_source_bytes=77823` | `exit=2`, `details.limit":"max_source_bytes"` | `cases.json:810`, `_inputs.py:49` |
| LIM-05 [A] | j.w. | `--limit max_source_bytes=77824` | `exit=0`, pass (równość admitowana) | `cases.json:839` |
| LIM-06 [A] | `baseline.gpkg` | `--max-elapsed-seconds 0.000001` | `exit=2`, `code":"validation_deadline_exceeded"`, `category":"limit_exceeded"`, `details":{"limit":"max_elapsed_seconds","configured_value":1e-06}` | `_technical_failure.py:35-38` |
| LIM-07 [A] | `baseline.gpkg` | `--limit foo=1` | `exit=64`, `kind":"cli_configuration_error"`, `code":"invalid_execution_profile"`, `message":"Resource Budget override is invalid."` | CLI `_execution_profile.py:104-120` |
| LIM-08 [A] | j.w. | `--limit max_findings=0` | `exit=64` (ten sam komunikat; wartość musi być dodatnią liczbą całkowitą ASCII) | j.w. |
| LIM-09 [A] | j.w. | `--max-elapsed-seconds 0` | `exit=64`, `message":"Execution Profile or override is invalid."` | CLI `:121-126` |
| LIM-10 [A] | j.w. | `--limit max_features_per_layer=10 --limit max_total_features=5` | `exit=64`, `message":"Execution Profile has inconsistent resource limits."` | core `:52-64`, CLI `:129-136` |
| LIM-11 [A] | j.w. | `--execution-profile <nieistniejący>` | `exit=64`, `message":"Execution Profile could not be read."` | CLI `:49-54` |
| LIM-13 [R] | `baseline.gpkg` / ref. | pełny profil JSON (poniżej) | `exit=0`, pass; z dodanym `--limit max_findings=1` na `duplicate_id.gpkg` → `exit=2` (nadpisanie profilu opcją) | CLI `:49-88,103-120` |
| LIM-14 [R] | j.w. | profil bez pola `max_findings` | `exit=64`, `message":"Execution Profile is invalid."` | CLI `:65-86` |

Profil do LIM-13 (wartości `phase01-local-v1`, `_execution_profile.py:70-85`):
```bash
python3 - <<'PY' > "$WORK/profile_ok.json"
import json
b = {"max_source_bytes":157286400,"max_archive_entries":256,"max_archive_uncompressed_bytes":629145600,"max_layers":32,
     "max_fields_per_layer":128,"max_features_per_layer":500000,"max_total_features":1000000,"max_coordinates_per_feature":250000,
     "max_total_coordinates":10000000,"max_variable_width_value_bytes":1048576,"max_total_variable_width_bytes":268435456,
     "max_findings":100000,"max_spatial_candidate_pairs_per_rule":2000000,"max_total_spatial_candidate_pairs":5000000}
print(json.dumps({"execution_profile_schema_version":1,"resource_budget":b,"execution_control":{"max_elapsed_seconds":600}}, indent=2))
PY
v LIM-13 baseline.gpkg c00_reference.yml --execution-profile "$WORK/profile_ok.json"
```
(Uwaga: profil w `$WORK` nie może mieć rozszerzenia `.json` tak jak wyniki, jeśli pętla z OUT-01 ma pozostać czysta – pętla pomija pliki bez siostrzanego `.gpkg`, więc `profile_ok.json` jest bezpieczny.)

**LIM-12 [R] – przerwanie (Ctrl+C) → 130.**
```bash
timeout --preserve-status -s INT 4 "$GL" validate "$UAT/data/large.gpkg" -c "$UAT/contracts/c_endpoint_strict.yml" \
   --json "$WORK/sig.json" --error-format json 2>"$WORK/sig.err"; echo "exit=$?"; cat "$WORK/sig.err"; ls "$WORK/sig.json" 2>&1
```
Oczekiwane (**obs.**): `exit=130`; stderr: `{"cli_error_schema_version":2,"exit_code":130,"kind":"interrupted","category":"cancelled","code":"validation_cancelled","message":"Validation was cancelled.","suggested_action":"Inspect the Dataset Artifact and execution limits.","details":{}}`;
`ls: cannot access … sig.json` (brak wyniku i brak pozostałości `.tmp`). Scenariusz zależy od czasu (walidacja musi trwać >4 s; w przebiegu ok. 19 s). Wariant interaktywny: uruchomić to samo polecenie w terminalu i nacisnąć Ctrl+C.
Interrupt obserwowany *po* ostatnim sprawdzeniu i zatwierdzeniu wyniku nie zmienia wyniku (`README.md:208-209`). Źródło: `_interrupts.py:15-30`, `tests/test_execution_control.py::test_cli_interrupt_exits_without_json`.

### 6.14 STR – sanity dużego zbioru [R]

Cel: potwierdzić, że program kończy się poprawnie i przewidywalnie na zbiorze o kilkukrotnie większym rzędzie wielkości niż fixture’y (50 000 linii + 50 000 punktów, 7,4 MB).
Czasy i RSS są **informacyjne, bez SLA** (`docs/stress-calibration.md:54`); nie stanowią kryterium zaliczenia. Pełne sufity limitów są sprawdzane w CI (`docs/stress-calibration.md:20-36`).

| ID | Polecenie | Oczekiwany wynik (**obs.**) |
|---|---|---|
| STR-01 | `/usr/bin/time -v "$GL" validate "$UAT/data/large.gpkg" -c "$UAT/contracts/stress_light.yml" --json "$WORK/large.json" --findings "$WORK/large_f.gpkg" --replace --status always` | `exit=0`, pass, 0 Findings; ok. 2,4 s; RSS ok. 174 MB; `contract uat-stress@1.0.0` |
| STR-02 | to samo z `c00_reference.yml` (w tym `endpoint_near_feature` dla 100 000 końców) | `exit=0`, pass; ok. 7 s; RSS ok. 184 MB |
| STR-03 (opcjonalny, ciężki) | `/usr/bin/time -v "$GL" validate "$UAT/data/large.gpkg" -c "$UAT/contracts/c_endpoint_strict.yml" --json "$WORK/big_fail.json" --findings "$WORK/big_fail.gpkg" --replace --status always` | `exit=1`, fail; ok. 99 999 Findings (liczba zależy od danych losowych z Dodatku A; **kryterium**: `<100000` i `fail`); ok. 19 s; RSS ok. 506 MB; JSON ok. 56 MB, GPKG ok. 47 MB; stderr: 10 linii Findings + `Preview truncated: 99989 more Findings.` |
| STR-04 (po STR-03) | to samo z `--limit max_findings=<N>` i `<N-1>`, gdzie N = liczba Findings z STR-03 | N → `exit=1`; N−1 → `exit=2`, `details.limit":"max_findings"`, brak plików wyjściowych (obs.: 99 999 → 1; 99 998 → 2) |

Po STR-03 usuń wielkie pliki wyjściowe (`rm -f "$WORK"/big_fail.*`).

### 6.15 EXC – macierz kodów wyjścia [R]

Kryterium: każdy z 8 kodów udokumentowanych w README został **zaobserwowany** i przypisany do scenariusza; stdout dla kodów ≠0,1 jest pusty.

| Kod | Znaczenie | Scenariusz wyzwalający (**obs.**) |
|---|---|---|
| 0 | PASS | HP-01 |
| 1 | FAIL | RT-04f |
| 2 | Technical Failure | DAT-04, LIM-01, LIM-06, DAT-09 |
| 3 | Contract Validation Failure / brak kontraktu | CTR-10, CTR-30, CTR-31 |
| 4 | Nieobsługiwany format | DAT-02 |
| 5 | Błąd artefaktów (publikacja) | OUT-04b |
| 64 | Błąd użycia / konfiguracji | USE-02, LIM-07 |
| 130 | Przerwanie | LIM-12 |

Źródło: `README.md:93-101`, `_outcomes.py:23-31`.

---

## 7. Szablon arkusza wyników UAT

Jeden wiersz na scenariusz; scenariusze **[A]** można uzupełnić automatycznie wynikiem `run_uat.py` (kolumny ID/Status/Obserwacja).

| ID scenariusza | Wykonawca | Data | Wersja (`git rev-parse --short HEAD`) / stos | Status (ZALICZONY / ZALICZONY Z UWAGĄ / NIEZALICZONY / ZABLOKOWANY / POMINIĘTY) | Wynik faktyczny (kod wyjścia, werdykt, Findings) | Uwagi / numer defektu |
|---|---|---|---|---|---|---|
| ENV-01 | | | | | | |
| … | | | | | | |

Legenda statusów: **ZALICZONY** – spełnione kryterium scenariusza; **ZALICZONY Z UWAGĄ** – spełnione, ale zaobserwowano zachowanie wymagające decyzji (np. GEO-01, KG-01, OUT-06);
**NIEZALICZONY** – kryterium niespełnione; **ZABLOKOWANY** – nie da się wykonać (np. brak narzędzia); **POMINIĘTY** – świadomie nie wykonywany (np. STR-03 na słabym sprzęcie).
Każdy NIEZALICZONY wymaga: polecenia, pełnego wyjścia, plików wejściowych (sha256) i wersji silnika.

Podsumowanie przebiegu (do wypełnienia): liczba scenariuszy zaplanowanych / wykonanych / zaliczonych / niezaliczonych / zablokowanych; lista defektów z severity (krytyczny – fałszywy PASS lub utrata danych; wysoki – zły kod wyjścia lub brak diagnostyki; średni – komunikat/UX; niski – kosmetyka).

### 7.1 Kryteria wejścia, wyjścia i akceptacji

**Kryteria wejścia** (wszystkie muszą być spełnione):
1. Zainstalowane środowisko wg 2.2; `geolint --version` zwraca `0.2.0` (lub inną wersję zapisaną w arkuszu).
2. Zbudowana paczka UAT (2.3) bez błędów; `ls "$UAT/data" | wc -l` = 28 i `ls "$UAT/contracts" | wc -l` = 57.
3. Smoke 2.6 kończy się kodem 0.
4. Zapisany SHA wersji i `compatibility_fingerprint` (ENV-02).
5. Katalog `$WORK` pusty i poza repozytorium.

**Kryteria wyjścia** (przebieg uznaje się za zakończony, gdy):
1. Wykonano 100% scenariuszy z priorytetem obowiązkowym (wszystkie oprócz STR-03, STR-04 i QGIS z OUT-02, które są opcjonalne) lub każdy pominięty ma uzasadnienie.
2. Każdy NIEZALICZONY ma zarejestrowany defekt.
3. Arkusz wyników jest kompletny i zawiera wersję oraz stos.

**Kryteria akceptacji** (wniosek o „działa jak powinno”):
1. 100% scenariuszy **HP**, **RT**, **SEV**, **DEP**, **CTR** (z wyjątkiem KG-01), **DAT**, **PRE**, **EXC** – ZALICZONE.
2. Brak defektów krytycznych i wysokich otwartych; w szczególności **żaden fałszywy PASS** (RT-*f, DEP-*, SEV-02 muszą dawać FAIL/kod 1) i **żaden FAIL/PASS tam, gdzie powinien być kod 2/3/4** (DAT-*, CTR-*).
3. OUT-01 (kształt JSON + GPKG) – ZALICZONE dla wszystkich plików wynikowych przebiegu.
4. DET-01..03 ZALICZONE; DET-04 ZALICZONE na certyfikowanym stosie lub wykonane kryterium semantyczne na innym.
5. LIM-01..11 i LIM-12 ZALICZONE.
6. „Zaliczone z uwagą” (GEO-01, OUT-04 uprawnienia, OUT-06 tekst, KG-01) mają decyzję właściciela produktu (rozdz. 9) – nie blokują akceptacji, ale muszą być wpisane do raportu.

---

## 8. Ryzyka i luki

| # | Ryzyko / luka | Wpływ | Źródło |
|---|---|---|---|
| R1 | **Pusty zbiór danych (0 obiektów) przechodzi PASS** także wzorcowy kontrakt z `required_*`, bo wymagane warstwy i pola istnieją | Użytkownik może uznać pustą dostawę za zgodną | GEO-01 (**obs.**); brak testu/dokumentu |
| R2 | W trybie tekstowym nie widać diagnostyki kontraktu (kody, ścieżki); tylko `--error-format json` | Użytkownik CLI bez JSON nie wie, *co* poprawić | OUT-06, `_presentation.py:94-101` |
| R3 | Wartości logiczne i daty w kontrakcie YAML są odrzucane jako `forbidden_yaml_tag` (komunikat „uses a forbidden tag”) | Zaskoczenie przy typowych polach logicznych (obecnie żaden typ reguły ich nie wymaga) | CTR-29, `_untrusted_yaml.py:34-40` |
| R4 | Archiwum ZIP z jakimkolwiek plikiem poza `.shp .shx .dbf .prj .cpg` (np. README, `.qix`, `.sbn`) jest odrzucane w całości (kod 2) | Typowe dostawy Shapefile bywają z dodatkowymi plikami | DAT-08, `shapefile_zip.py:46,174-175` |
| R5 | KG-01 / D2: tag rdzenia na złym typie węzła → `engine_internal_error` (kod 2) zamiast kodu 3 | Mylący komunikat dla autora kontraktu | `docs/core-phase1-acceptance.md:316-320` |
| R6 | D1: odrzucenie bardzo głęboko zagnieżdżonego YAML może trwać bardzo długo (brak terminu przy ładowaniu kontraktu; ok. 8 s dla 8 000 poziomów) | Zawieszenie CLI na złośliwym kontrakcie | `docs/core-phase1-acceptance.md:310-315` |
| R7 | D10: brak `fsync` katalogu nadrzędnego po publikacji | Teoretyczna utrata wpisu katalogu po awarii zasilania | `docs/core-phase1-acceptance.md:350-353` |
| R8 | Limity i terminy są kooperatywne; natywne wywołania (GDAL/GEOS/system plików) nie są przerywalne | Zbiór „patologiczny” może przekroczyć termin | `README.md:204-210` |
| R9 | Pliki wynikowe mają uprawnienia 600 | Współdzielenie wyników wymaga `chmod` | OUT-04 (**obs.**) |
| R10 | Brak oficjalnego JSON Schema wyniku/kontraktu; `check_result.py` jest *moim* odtworzeniem z kodu, nie normą | Zmiana kształtu wyniku bez zmiany wersji nie zostanie wykryta przez UAT, jeśli skrypt nie zostanie zaktualizowany | `docs/core-phase1-acceptance.md:377` |
| R11 | Fixture’y i paczka UAT mają współrzędne „zabawkowe” (0–10 m w EPSG:2180), nie dane rzeczywiste | UAT nie sprawdza zachowania na realnych danych (topologia, duże CRS, kodowania DBF, wielowarstwowe GPKG z indeksami) | `tests/conformance/v1/generators/build_packages.py:25-35` |
| R12 | Bajtowa zgodność z korpusem tylko na jednym certyfikowanym stosie | Na innym stosie porównanie bajtowe nie ma sensu (kryterium semantyczne) | `docs/linux-certification.md:24-30` |
| R13 | UAT nie obejmuje macOS/Windows, awarii zapisu (kod 5 po publikacji JSON), awarii silnika (kod 2 `engine_failure`) – wymagają wstrzykiwania błędów | Pokryte tylko testami automatycznymi | `tests/test_cli_outcomes.py:131,225-277` |
| R14 | Uwaga środowiskowa: w trakcie przygotowania planu w katalogu repo pojawiły się nieśledzone pozycje niepochodzące z tego badania (`.ua/`, `docs/architecture/`, atrapy plików dotfiles z sandboxa) | Należy je odfiltrować przed ewentualnym commitem | `git status` |

---

## 9. Pytania otwarte (nie rozstrzygnięte na podstawie kodu/dokumentów)

| # | Pytanie | Dlaczego otwarte |
|---|---|---|
| **O-1** | Czy „paczka danych” z prośby to dane własne użytkownika (realna dostawa + jego kontrakt), czy syntetyczna paczka z tego planu? Jeśli własna, scenariusze RT/DEP trzeba odtworzyć na jej warstwach/polach. | Prośba nie wskazuje danych; plan zakłada fixture’y repo + dane wygenerowane |
| **O-2** | Czy pusty zbiór (warstwy bez obiektów) ma dawać PASS? (GEO-01) | Brak specyfikacji i brak testu `public API` dla pustych warstw (jedyny ślad: `tests/test_dataset_evaluation.py:343`, wariant w pamięci) |
| **O-3** | Czy brak szczegółów diagnostyk kontraktu w trybie `--error-format text` jest zamierzony? | `_presentation.py:94-101` nie dokłada diagnostyk; README nie mówi nic o tekstowej postaci diagnostyk kontraktu |
| **O-4** | Czy uprawnienia plików wynikowych `600` są zamierzone? | Brak wzmianki w README, ADR i testach (przeszukano `tests/test_artifact_publication.py`, `test_cli_artifact_publication.py`) |
| **O-5** | Treść GitHub Issues (zakres, kryteria akceptacji, otwarte defekty) nie została odczytana: `gh issue list` zwraca `HTTP 401: Requires authentication` (token `gh` nieważny w środowisku badania). Czy istnieją otwarte zgłoszenia, które zmieniają oczekiwania scenariuszy? | Brak dostępu; numery issue przywołane wyłącznie za dokumentami repo (#6, #17, #45, #49, #67, #83, #89, #90, #91) |
| **O-6** | `docs/roadmap.md` jest usunięty w drzewie roboczym (`D docs/roadmap.md`); odczytano wersję z `HEAD`. Czy usunięcie jest zamierzone i czy nowy plan prac istnieje gdzie indziej? | `git status`; README i `docs/core-phase1-acceptance.md` nadal linkują do `roadmap.md` (`docs/core-phase1-acceptance.md:300,371`) |
| **O-7** | Czy `GeoPackage` z wieloma typami geometrii w jednej warstwie, przestrzennym indeksem RTree, widokami lub warstwami atrybutowymi jest w zakresie akceptacji? | Kod czyta warstwy wykrywane przez `pyogrio.list_layers` (`geopackage.py:72-75`); brak testów UAT/korpusu dla tabel bez geometrii poza `validation_result` tworzonym przez narzędzie |
| **O-8** | Jak traktować CRS niebędące EPSG w danych (np. CRS własny z `.prj`) względem `expected_crs: EPSG:n`? | Kod porównuje semantycznie (`crs_matches.py:44-67`, identyfikator `custom:sha256:…`), ale nie ma scenariusza ani wiążącego oczekiwania; wymagałoby decyzji i dodatkowych danych |
| **O-9** | Czy status `--status auto` na TTY ma być pokrywany osobnym testem automatycznym? | Brak testu o takiej nazwie w `tests/` (wniosek z przeszukania) |
| **O-10** | Docelowa platforma UAT: tylko Linux x86-64 (certyfikowany) czy także macOS/Windows? | Dokumentacja deklaruje tylko semantyczną zgodność poza Linuxem (`tests/conformance/v1/README.md:94-129`) |

---

## 10. Źródła (pliki przeczytane)

**Dokumenty:** `AGENTS.md`, `CONTEXT.md`, `README.md`, `standards.md` (nagłówek), `docs/adr/0001…0007`, `docs/agents/{domain,issue-tracker,triage-labels}.md` (domain.md w całości),
`docs/core-phase1-acceptance.md` (sekcje „Recorded discrepancies” i „Out of scope”), `docs/phase01-acceptance.md` (fragmenty), `docs/determinism-evidence.md`, `docs/linux-certification.md` (początek),
`docs/stress-calibration.md`, `HEAD:docs/roadmap.md` (`git show`), `docs/reading-guide.md` i `docs/onboarding-research.md` (tylko nagłówki; wtórne, nieużyte jako źródło).
**Konfiguracja:** `pyproject.toml`, `.pre-commit-config.yaml` (fragment).
**CLI:** `src/geolint_cli/{main,_outcomes,_inputs,_execution_profile,_presentation,_interrupts}.py`.
**Rdzeń:** `src/geolint_core/{__init__,_validation,_dataset,_facts,_findings,_findings_geopackage,_provenance,_publication,_result_schema,_errors,_technical_failure,_execution_profile,_severity,_verdict,_rule_outcome,_untrusted_yaml,_contract_validation_failure}.py`,
`_validation_contract/{_loading,_schema,_plan,_needs,_boundary}.py`, `_rule_types/{__init__,_rule_type,_run,required_layers,required_columns,field_types,unique_values,crs_present,crs_matches,geometry_not_empty,geometry_valid,coordinate_range,within_boundary,endpoint_near_feature}.py`,
`_dataset_artifact/{__init__,geopackage,shapefile_zip,_ogr,_canonical}.py`.
**Testy i korpus:** `tests/conformance/v1/{README.md,cases.json,adapter_matrix.json,contracts/*,expected-errors/*,expected-json/*,generators/{build_contracts,build_packages}.py,packages/*}`,
lista i nagłówki `tests/test_*.py` (wybrane: `test_cli_outcomes.py`, `test_cli_artifact_publication.py`, `test_console_script.py`, `test_conformance_corpus.py`), `tests/corpus/json_v1/README.md`.
**Uruchomienia (obs.):** `geolint --help/--version/validate --help`, pełny przebieg korpusu (22 przypadki, kody i bajty JSON zgodne), sterownik UAT (104/104), scenariusze ręczne z rozdz. 6, `pytest` (52 passed), `ogrinfo`, `sqlite3`, `script`.
**Niedostępne:** GitHub Issues (HTTP 401), macOS/Windows, QGIS.

---

## Dodatek A. `build_uat_package.py` – budowa paczki danych i kontraktów

Zapisz jako `build_uat_package.py`. Uruchomienie: `"$REPO/.venv/bin/python" build_uat_package.py "$UAT" --repo "$REPO"` (ok. 12 s). Czyta z `tests/conformance/v1/{packages,contracts}`, nic w repozytorium nie zapisuje.

```python
#!/usr/bin/env python
"""Buduje pakiet danych UAT geolint: dane (GeoPackage/ZIP) i kontrakty YAML.

Uzycie: build_uat_package.py KATALOG_DOCELOWY [--repo SCIEZKA_DO_REPO]
Wymaga interpretera ze srodowiska projektu (pyogrio, shapely, numpy).
"""

from __future__ import annotations

import argparse
import shutil
import sqlite3
import zipfile
from pathlib import Path

import numpy as np
import pyogrio.raw
from shapely import to_wkb
from shapely.geometry import LineString, Point, Polygon

BOUNDARY_WKT = "POLYGON ((0 0, 10 0, 10 10, 0 10, 0 6, 2 5, 0 4, 0 0))"

# --------------------------------------------------------------------------- dane


def _wkb(geometries):
    return np.asarray([to_wkb(g) if g is not None else None for g in geometries], dtype=object)


def _write(path: Path, layer: str, geometries, fields: dict, *, crs="EPSG:2180",
           geometry_type="Unknown", driver="GPKG") -> None:
    pyogrio.raw.write(
        path,
        _wkb(geometries),
        [np.asarray(v, dtype=object) for v in fields.values()],
        list(fields),
        layer=layer if driver == "GPKG" else None,
        driver=driver,
        geometry_type=geometry_type,
        crs=crs,
        append=driver == "GPKG" and path.exists(),
        layer_options={"SPATIAL_INDEX": "NO"} if driver == "GPKG" else None,
    )


LINES_OK = [LineString([(0, 0), (10, 0)]), LineString([(0, 10), (10, 10)])]
POINTS_OK = [Point(0, 1), Point(10, 1), Point(0, 9), Point(10, 9)]


def gpkg(path: Path, *, lines=LINES_OK, line_ids=("A", "B"), points=POINTS_OK,
         lines_crs="EPSG:2180", points_crs="EPSG:2180", line_geom_type="Unknown",
         line_id_values=None) -> None:
    path.unlink(missing_ok=True)
    ids = list(line_id_values) if line_id_values is not None else list(line_ids)
    _write(path, "lines", lines, {"line_id": ids}, crs=lines_crs, geometry_type=line_geom_type)
    _write(path, "points", points, {"point_id": [f"P{i + 1}" for i in range(len(points))]},
           crs=points_crs, geometry_type="Point")


def shapefile_zip(path: Path, work: Path, *, extra_members=(), bad_prj=False) -> None:
    work.mkdir(parents=True, exist_ok=True)
    members: list[Path] = []
    for layer, geoms, field, values in (
        ("lines", LINES_OK, "line_id", ["A", "B"]),
        ("points", POINTS_OK, "point_id", ["P1", "P2", "P3", "P4"]),
    ):
        shp = work / f"{layer}.shp"
        _write(shp, layer, geoms, {field: values}, geometry_type="LineString" if layer == "lines" else "Point",
               driver="ESRI Shapefile")
        members += sorted(work.glob(f"{layer}.*"))
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for member in members:
            if bad_prj and member.name == "lines.prj":
                archive.writestr("lines.prj", "NOT A WKT")
            else:
                archive.write(member, member.name)
        for name, payload in extra_members:
            archive.writestr(name, payload)


def build_data(out: Path, repo: Path) -> None:
    data = out / "data"
    data.mkdir(parents=True, exist_ok=True)
    fixtures = repo / "tests/conformance/v1/packages"
    for name in ("baseline.gpkg", "baseline.zip", "duplicate_id.gpkg", "null_line.gpkg",
                 "invalid_line.gpkg", "mismatched_crs.gpkg", "missing_line_crs.zip",
                 "malformed.gpkg", "incomplete.zip", "unsafe.zip", "unsupported.bin"):
        shutil.copyfile(fixtures / name, data / name)

    gpkg(data / "empty_geometry.gpkg",
         lines=[LineString([(0, 0), (10, 0)]), LineString()])
    gpkg(data / "null_line_id.gpkg", line_id_values=["A", None])
    gpkg(data / "closed_and_polygon_lines.gpkg",
         lines=[LineString([(1, 1), (5, 1), (5, 5), (1, 1)]),
                Polygon([(1, 1), (4, 1), (4, 4), (1, 1)])])
    gpkg(data / "z_geometry.gpkg",
         lines=[LineString([(0, 0, 5), (10, 0, 5)]), LineString([(0, 10, 5), (10, 10, 5)])])
    gpkg(data / "outside_boundary.gpkg",
         lines=[LineString([(0, 0), (10, 0)]), LineString([(0, 10), (12, 10)])])
    gpkg(data / "far_endpoints.gpkg",
         points=[Point(0, 1), Point(10, 1), Point(0, 9), Point(10, 5)])
    gpkg(data / "wgs84_lines.gpkg", lines_crs="EPSG:4326",
         lines=[LineString([(19, 52), (19.1, 52)]), LineString([(19, 52.1), (19.1, 52.1)])])
    path = data / "int_line_id.gpkg"  # line_id jako integer
    path.unlink(missing_ok=True)
    pyogrio.raw.write(path, _wkb(LINES_OK), [np.asarray([1, 2], dtype=np.int64)], ["line_id"],
                      layer="lines", driver="GPKG", geometry_type="LineString", crs="EPSG:2180",
                      layer_options={"SPATIAL_INDEX": "NO"})
    _write(path, "points", POINTS_OK, {"point_id": ["P1", "P2", "P3", "P4"]}, geometry_type="Point")

    # warstwa 'points' nieobecna
    only_lines = data / "only_lines.gpkg"
    only_lines.unlink(missing_ok=True)
    _write(only_lines, "lines", LINES_OK, {"line_id": ["A", "B"]}, geometry_type="LineString")

    # puste warstwy (0 obiektow)
    empty = data / "empty_features.gpkg"
    empty.unlink(missing_ok=True)
    _write(empty, "lines", [], {"line_id": []}, geometry_type="LineString")
    _write(empty, "points", [], {"point_id": []}, geometry_type="Point")

    work = out / "_work"
    shapefile_zip(data / "zip_extra_member.zip", work / "a", extra_members=[("README.txt", b"hi")])
    shapefile_zip(data / "zip_bad_prj.zip", work / "b", bad_prj=True)
    shutil.rmtree(work, ignore_errors=True)

    # SQLite, ale nie GeoPackage (Application ID != GPKG) -> nieobslugiwany format
    plain = data / "plain_sqlite.db"
    plain.unlink(missing_ok=True)
    with sqlite3.connect(plain) as db:
        db.execute("CREATE TABLE t(x)")
    (data / "not_a_dataset.txt").write_text("to nie jest zbior danych\n", encoding="utf-8")
    (data / "empty_file.gpkg").write_bytes(b"")
    (data / "truncated.zip").write_bytes((fixtures / "baseline.zip").read_bytes()[:900])

    # duzy zbior do testu "sanity" wydajnosci/limitow
    n = 50_000
    rng = np.random.default_rng(20260101)
    xs = rng.uniform(0, 9.0, n)
    big = data / "large.gpkg"
    big.unlink(missing_ok=True)
    _write(big, "lines", [LineString([(float(x), 0.0), (float(x) + 0.5, 0.5)]) for x in xs],
           {"line_id": [f"L{i:06d}" for i in range(n)]}, geometry_type="LineString")
    _write(big, "points", [Point(float(x), 1.0) for x in xs],
           {"point_id": [f"P{i:06d}" for i in range(n)]}, geometry_type="Point")


# ----------------------------------------------------------------------- kontrakty

HEADER = """schema_version: 1
contract_id: uat-{cid}
contract_version: 1.0.0
expected_crs: {crs}
"""


def rule(rule_id, rtype, config, severity="error", action="Napraw dane."):
    return (f"  - rule_id: {rule_id}\n    type: {rtype}\n    severity: {severity}\n"
            f"    suggested_action: {action}\n    config: {config}\n")


def contract(cid, rules, *, crs="EPSG:2180", boundary=None):
    text = HEADER.format(cid=cid, crs=crs)
    if boundary:
        text += f"boundary: {boundary}\n"
    return text + "rules:\n" + "".join(rules)


LAYERS = rule("required_layers", "required_layers", "{layers: [lines, points]}")
COLS = rule("line_id_required", "required_columns", "{layer: lines, columns: [line_id]}")
CRS_P = rule("lines_crs_present", "crs_present", "{layer: lines}")
CRS_M = rule("lines_crs_matches", "crs_matches", "{layer: lines}")
NOT_EMPTY = rule("lines_geometry_not_empty", "geometry_not_empty", "{layer: lines}")
VALID = rule("lines_geometry_valid", "geometry_valid", "{layer: lines}")
BBOX = "{bbox: [0, 0, 10, 10]}"
WKT = "{wkt: '%s'}" % BOUNDARY_WKT

# kontrakt jednoregulowy musi zawierac dostawcow faktow, ktorych regula wymaga
VALID_CONTRACTS: dict[str, str] = {
    "r01_required_layers.yml": contract("r01", [LAYERS]),
    "r02_required_columns.yml": contract("r02", [LAYERS, COLS]),
    "r03_field_types_string.yml": contract("r03", [LAYERS, COLS,
        rule("line_id_type", "field_types", "{layer: lines, field: line_id, expected_type: string}")]),
    "r03b_field_types_integer.yml": contract("r03b", [LAYERS, COLS,
        rule("line_id_type", "field_types", "{layer: lines, field: line_id, expected_type: integer}")]),
    "r04_unique_reject.yml": contract("r04", [LAYERS, COLS,
        rule("line_ids_unique", "unique_values", "{layer: lines, field: line_id, null_policy: reject}")]),
    "r04b_unique_ignore.yml": contract("r04b", [LAYERS, COLS,
        rule("line_ids_unique", "unique_values", "{layer: lines, field: line_id, null_policy: ignore}")]),
    "r05_crs_present.yml": contract("r05", [LAYERS, CRS_P]),
    "r06_crs_matches.yml": contract("r06", [LAYERS, CRS_P, CRS_M]),
    "r07_geometry_not_empty.yml": contract("r07", [LAYERS, NOT_EMPTY]),
    "r08_geometry_valid.yml": contract("r08", [LAYERS, NOT_EMPTY, VALID]),
    "r09_coordinate_range.yml": contract("r09", [LAYERS, CRS_P, CRS_M, NOT_EMPTY, VALID,
        rule("lines_coordinate_range", "coordinate_range", "{layer: lines}")], boundary=BBOX),
    "r10_within_boundary.yml": contract("r10", [LAYERS, CRS_P, CRS_M, NOT_EMPTY, VALID,
        rule("lines_within_boundary", "within_boundary", "{layer: lines}")], boundary=WKT),
    "r11_endpoint_near_feature.yml": contract("r11", [LAYERS, CRS_P, CRS_M, NOT_EMPTY, VALID,
        rule("points_crs_present", "crs_present", "{layer: points}"),
        rule("points_crs_matches", "crs_matches", "{layer: points}"),
        rule("points_geometry_not_empty", "geometry_not_empty", "{layer: points}"),
        rule("points_geometry_valid", "geometry_valid", "{layer: points}"),
        rule("endpoints_near_points", "endpoint_near_feature",
             "{line_layer: lines, target_layer: points, max_distance_m: 1}")]),
    "r11b_endpoint_loose.yml": contract("r11b", [LAYERS, CRS_P, CRS_M, NOT_EMPTY, VALID,
        rule("points_crs_present", "crs_present", "{layer: points}"),
        rule("points_crs_matches", "crs_matches", "{layer: points}"),
        rule("points_geometry_not_empty", "geometry_not_empty", "{layer: points}"),
        rule("points_geometry_valid", "geometry_valid", "{layer: points}"),
        rule("endpoints_near_points", "endpoint_near_feature",
             "{line_layer: lines, target_layer: points, max_distance_m: 5}")]),
    "r12_severity_warning_only.yml": contract("r12", [
        rule("required_layers", "required_layers", "{layers: [lines]}"),
        rule("optional_extra_layer", "required_layers", "{layers: [extra]}", severity="warning")]),
    "r12b_severity_critical.yml": contract("r12b", [
        rule("required_layers", "required_layers", "{layers: [lines]}"),
        rule("optional_extra_layer", "required_layers", "{layers: [extra]}", severity="critical")]),
    "r13_wgs84_crs.yml": contract("r13", [LAYERS, CRS_P, CRS_M], crs="EPSG:4326"),
    "stress_light.yml": contract("stress", [LAYERS, COLS,
        rule("line_ids_unique", "unique_values", "{layer: lines, field: line_id, null_policy: reject}"),
        rule("points_geometry_not_empty", "geometry_not_empty", "{layer: points}"),
        rule("points_geometry_valid", "geometry_valid", "{layer: points}"),
        NOT_EMPTY, VALID]),
}

# kazdy niepoprawny kontrakt: nazwa -> (tresc, oczekiwany kod diagnostyczny)
_MIN_RULE = rule("required_layers", "required_layers", "{layers: [lines]}")
_OK = contract("bad", [_MIN_RULE])
INVALID_CONTRACTS: dict[str, tuple[bytes, str]] = {
    "x01_malformed_yaml.yml": (b"schema_version: 1\nrules: [unclosed\n", "malformed_yaml"),
    "x02_alias.yml": (_OK.replace("schema_version: 1", "schema_version: &a 1").replace(
        "contract_version: 1.0.0", "contract_version: 1.0.0\nx: *a").encode(), "forbidden_yaml_alias"),
    "x03_forbidden_tag.yml": (_OK.replace("expected_crs: EPSG:2180",
        "expected_crs: !!python/object/apply:os.getcwd []").encode(), "forbidden_yaml_tag"),
    "x04_unknown_field.yml": (_OK.replace("rules:", "extra: 1\nrules:").encode(), "unknown_field"),
    "x05_schema_version_2.yml": (_OK.replace("schema_version: 1", "schema_version: 2").encode(),
                                 "unsupported_schema_version"),
    "x06_missing_expected_crs.yml": (_OK.replace("expected_crs: EPSG:2180\n", "").encode(),
                                     "missing_required_field"),
    "x07_lowercase_epsg.yml": (_OK.replace("EPSG:2180", "epsg:2180").encode(), "invalid_expected_crs"),
    "x08_version_not_semver.yml": (_OK.replace("1.0.0", "1.0").encode(), "invalid_contract_version"),
    "x09_unknown_rule_type.yml": (_OK.replace("type: required_layers", "type: no_such_rule").encode(),
                                  "unknown_rule_type"),
    "x10_bad_severity.yml": (_OK.replace("severity: error", "severity: fatal").encode(),
                             "invalid_rule_severity"),
    "x11_duplicate_rule_id.yml": (contract("bad", [_MIN_RULE, rule("required_layers", "required_columns",
        "{layer: lines, columns: [line_id]}")]).encode(), "duplicate_rule_id"),
    "x12_empty_rules.yml": ((HEADER.format(cid="bad", crs="EPSG:2180") + "rules: []\n").encode(),
                            "missing_rules"),
    "x13_missing_boundary.yml": (contract("bad", [LAYERS, CRS_P, CRS_M, NOT_EMPTY, VALID,
        rule("lines_within_boundary", "within_boundary", "{layer: lines}")]).encode(), "missing_boundary"),
    "x14_bad_bbox.yml": (contract("bad", [_MIN_RULE], boundary="{bbox: [10, 0, 0, 10]}").encode(),
                         "invalid_boundary"),
    "x15_wkt_not_polygon.yml": (contract("bad", [_MIN_RULE], boundary="{wkt: 'POINT (1 1)'}").encode(),
                                "invalid_boundary"),
    "x16_endpoint_geographic_crs.yml": (contract("bad", [LAYERS, CRS_P, CRS_M, NOT_EMPTY, VALID,
        rule("points_crs_present", "crs_present", "{layer: points}"),
        rule("points_crs_matches", "crs_matches", "{layer: points}"),
        rule("points_geometry_not_empty", "geometry_not_empty", "{layer: points}"),
        rule("points_geometry_valid", "geometry_valid", "{layer: points}"),
        rule("e", "endpoint_near_feature", "{line_layer: lines, target_layer: points, max_distance_m: 1}")],
        crs="EPSG:4326").encode(), "invalid_endpoint_crs"),
    "x17_non_blocking_provider.yml": (contract("bad", [
        rule("required_layers", "required_layers", "{layers: [lines]}", severity="warning"),
        rule("line_id_required", "required_columns", "{layer: lines, columns: [line_id]}")]).encode(),
        "non_blocking_prerequisite_provider"),
    "x18_missing_provider.yml": (contract("bad", [LAYERS,
        rule("line_id_type", "field_types", "{layer: lines, field: line_id, expected_type: string}")]
        ).encode(), "missing_prerequisite_provider"),
    "x19_repeated_selector.yml": (contract("bad", [LAYERS, COLS, CRS_P,
        rule("lines_crs_present_2", "crs_present", "{layer: lines}")]).encode(), "repeated_rule_selector"),
    "x20_max_distance_zero.yml": (contract("bad", [LAYERS, CRS_P, CRS_M, NOT_EMPTY, VALID,
        rule("points_crs_present", "crs_present", "{layer: points}"),
        rule("points_crs_matches", "crs_matches", "{layer: points}"),
        rule("points_geometry_not_empty", "geometry_not_empty", "{layer: points}"),
        rule("points_geometry_valid", "geometry_valid", "{layer: points}"),
        rule("e", "endpoint_near_feature", "{line_layer: lines, target_layer: points, max_distance_m: 0}")]
        ).encode(), "invalid_max_distance"),
    "x21_bad_expected_type.yml": (contract("bad", [LAYERS, COLS,
        rule("t", "field_types", "{layer: lines, field: line_id, expected_type: number}")]).encode(),
        "invalid_expected_type"),
    "x22_bad_null_policy.yml": (contract("bad", [LAYERS, COLS,
        rule("u", "unique_values", "{layer: lines, field: line_id, null_policy: maybe}")]).encode(),
        "invalid_null_policy"),
    "x23_duplicate_key.yml": (_OK.replace("contract_id: uat-bad",
                                          "contract_id: uat-bad\ncontract_id: uat-bad2").encode(),
                              "duplicate_key"),
    "x24_two_documents.yml": ((_OK + "---\nfoo: bar\n").encode(), "multiple_documents"),
    "x25_invalid_utf8.yml": (_OK.encode() + b"# \xff\xfe\n", "invalid_utf8"),
    "x26_unknown_rule_config_key.yml": (contract("bad", [rule("required_layers", "required_layers",
        "{layers: [lines], strict: x}")]).encode(), "unknown_field"),
    "x30_boolean_scalar.yml": (contract("bad", [rule("required_layers", "required_layers",
        "{layers: [lines], strict: true}")]).encode(), "forbidden_yaml_tag"),
    "x27_bad_contract_id.yml": (_OK.replace("uat-bad", "UAT_BAD").encode(), "invalid_contract_id"),
    "x28_missing_suggested_action.yml": (_OK.replace("    suggested_action: Napraw dane.\n", "").encode(),
                                         "missing_required_field"),
}


def build_contracts(out: Path, repo: Path) -> None:
    contracts = out / "contracts"
    contracts.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(repo / "tests/conformance/v1/contracts/reference.yml", contracts / "c00_reference.yml")
    for name in ("endpoint_strict", "boundary_narrow", "boundary_wkt", "field_type_mismatch",
                 "missing_column", "missing_layer_info", "missing_layer_warning", "missing_layer_critical"):
        shutil.copyfile(repo / f"tests/conformance/v1/contracts/{name}.yml", contracts / f"c_{name}.yml")
    for name, text in VALID_CONTRACTS.items():
        (contracts / name).write_text(text, encoding="utf-8")
    for name, (payload, _code) in INVALID_CONTRACTS.items():
        (contracts / name).write_bytes(payload)
    (contracts / "x29_empty_file.yml").write_bytes(b"")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    build_data(args.out, args.repo)
    build_contracts(args.out, args.repo)
    print(f"UAT package written to {args.out}")


if __name__ == "__main__":
    main()
```

## Dodatek B. `run_uat.py` – sterownik scenariuszy automatycznych [A]

Uruchomienie: patrz 2.5. Tabela `S` na początku skryptu jest jednocześnie zwięzłą specyfikacją oczekiwań z rozdz. 6.4–6.9, 6.13 (kolumny: ID, dane, kontrakt, opcje, oczekiwany wynik).

```python
#!/usr/bin/env python3
"""Automatyczny sterownik scenariuszy UAT geolint (czesc deterministyczna).

Uzycie:
  run_uat.py KATALOG_PAKIETU KATALOG_WYNIKOW [--geolint "uv run geolint"] [--repo SCIEZKA]
Dla kazdego scenariusza uruchamia CLI, porownuje kod wyjscia i kluczowe pola wyniku,
zapisuje JSON/GPKG do KATALOG_WYNIKOW i drukuje tabele w formacie Markdown
(gotowa do wklejenia w arkusz wynikow). Kod wyjscia sterownika: 0 gdy wszystko zgodne.
"""
from __future__ import annotations

import argparse
import filecmp
import json
import shlex
import subprocess
import sys
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("pkg", type=Path)
ap.add_argument("out", type=Path)
ap.add_argument("--geolint", default="uv run geolint")
ap.add_argument("--repo", type=Path, default=Path.cwd())
args = ap.parse_args()
D, C, OUT = args.pkg / "data", args.pkg / "contracts", args.out
OUT.mkdir(parents=True, exist_ok=True)
GOLD = args.repo / "tests/conformance/v1/expected-json"
GL = shlex.split(args.geolint)

# wynik: (exit, verdict, [(rule_id, severity, target.kind, details.reason|None)], not_evaluated[, golden])
R = lambda e, v, f=(), ne=0, g=None: ("result", e, v, list(f), ne, g)  # noqa: E731
# blad: (exit, kind, code, category|None, {klucz: wartosc w details})
E = lambda e, k, c, cat=None, d=None: ("error", e, k, c, cat, d or {})  # noqa: E731
F = lambda rule, sev, kind, reason=None: (rule, sev, kind, reason)  # noqa: E731

# id, dane, kontrakt, dodatkowe argumenty, oczekiwanie
S = [
    # --- happy path
    ("HP-01", "baseline.gpkg", "c00_reference.yml", [], R(0, "pass", g="baseline_gpkg.json")),
    ("HP-02", "baseline.zip", "c00_reference.yml", [], R(0, "pass", g="baseline_zip.json")),
    ("HP-05a", "baseline.gpkg", "c_missing_layer_info.yml", [], R(0, "pass", [F("absent_layer", "info", "layer")], g="missing_layer_info.json")),
    ("HP-05b", "baseline.gpkg", "c_missing_layer_warning.yml", [], R(0, "pass", [F("absent_layer", "warning", "layer")], g="missing_layer_warning.json")),
    # --- typy regul: pass / fail
    ("RT-01p", "baseline.gpkg", "r01_required_layers.yml", [], R(0, "pass")),
    ("RT-01f", "only_lines.gpkg", "r01_required_layers.yml", [], R(1, "fail", [F("required_layers", "error", "layer")])),
    ("RT-02p", "baseline.gpkg", "r02_required_columns.yml", [], R(0, "pass")),
    ("RT-02f", "baseline.gpkg", "c_missing_column.yml", [], R(1, "fail", [F("absent_column", "error", "field")], g="missing_column.json")),
    ("RT-03p", "baseline.gpkg", "r03_field_types_string.yml", [], R(0, "pass")),
    ("RT-03f", "baseline.gpkg", "r03b_field_types_integer.yml", [], R(1, "fail", [F("line_id_type", "error", "field")])),
    ("RT-03g", "int_line_id.gpkg", "r03_field_types_string.yml", [], R(1, "fail", [F("line_id_type", "error", "field")])),
    ("RT-03i", "int_line_id.gpkg", "r03b_field_types_integer.yml", [], R(0, "pass")),
    ("RT-04p", "baseline.gpkg", "r04_unique_reject.yml", [], R(0, "pass")),
    ("RT-04f", "duplicate_id.gpkg", "r04_unique_reject.yml", [], R(1, "fail", [F("line_ids_unique", "error", "feature")] * 2)),
    ("RT-04n", "null_line_id.gpkg", "r04_unique_reject.yml", [], R(1, "fail", [F("line_ids_unique", "error", "feature")])),
    ("RT-04i", "null_line_id.gpkg", "r04b_unique_ignore.yml", [], R(0, "pass")),
    ("RT-05p", "baseline.gpkg", "r05_crs_present.yml", [], R(0, "pass")),
    ("RT-05f", "missing_line_crs.zip", "r05_crs_present.yml", [], R(1, "fail", [F("lines_crs_present", "error", "layer", "missing")])),
    ("RT-05u", "zip_bad_prj.zip", "r05_crs_present.yml", [], R(1, "fail", [F("lines_crs_present", "error", "layer", "unusable")])),
    ("RT-06p", "baseline.gpkg", "r06_crs_matches.yml", [], R(0, "pass")),
    ("RT-06f", "mismatched_crs.gpkg", "r06_crs_matches.yml", [], R(1, "fail", [F("lines_crs_matches", "error", "layer")])),
    ("RT-06w", "wgs84_lines.gpkg", "r13_wgs84_crs.yml", [], R(0, "pass")),
    ("RT-07p", "baseline.gpkg", "r07_geometry_not_empty.yml", [], R(0, "pass")),
    ("RT-07n", "null_line.gpkg", "r07_geometry_not_empty.yml", [], R(1, "fail", [F("lines_geometry_not_empty", "error", "feature", "null")])),
    ("RT-07e", "empty_geometry.gpkg", "r07_geometry_not_empty.yml", [], R(1, "fail", [F("lines_geometry_not_empty", "error", "feature", "empty")])),
    ("RT-08p", "baseline.gpkg", "r08_geometry_valid.yml", [], R(0, "pass")),
    ("RT-08f", "invalid_line.gpkg", "r08_geometry_valid.yml", [], R(1, "fail", [F("lines_geometry_valid", "error", "feature", "invalid")])),
    ("RT-08z", "z_geometry.gpkg", "r08_geometry_valid.yml", [], R(0, "pass")),
    ("RT-09p", "baseline.gpkg", "r09_coordinate_range.yml", [], R(0, "pass")),
    ("RT-09f", "outside_boundary.gpkg", "r09_coordinate_range.yml", [], R(1, "fail", [F("lines_coordinate_range", "error", "feature", "out_of_range")])),
    ("RT-09g", "baseline.gpkg", "c_boundary_narrow.yml", [], R(1, "fail", [F("lines_coordinate_range", "error", "feature", "out_of_range")] * 2, g="boundary_narrow.json")),
    ("RT-10p", "baseline.gpkg", "r10_within_boundary.yml", [], R(0, "pass")),
    ("RT-10f", "outside_boundary.gpkg", "r10_within_boundary.yml", [], R(1, "fail", [F("lines_within_boundary", "error", "feature", "outside_boundary")])),
    ("RT-10g", "baseline.gpkg", "c_boundary_wkt.yml", [], R(1, "fail", [F("lines_within_boundary", "error", "feature", "outside_boundary")], g="boundary_wkt.json")),
    ("RT-11p", "baseline.gpkg", "r11_endpoint_near_feature.yml", [], R(0, "pass")),
    ("RT-11f", "far_endpoints.gpkg", "r11_endpoint_near_feature.yml", [], R(1, "fail", [F("endpoints_near_points", "error", "feature")])),
    ("RT-11e", "far_endpoints.gpkg", "r11b_endpoint_loose.yml", [], R(0, "pass")),
    ("RT-11s", "baseline.gpkg", "c_endpoint_strict.yml", [], R(1, "fail", [F("endpoints_near_points", "error", "feature")] * 4, g="endpoint_strict.json")),
    ("RT-11c", "closed_and_polygon_lines.gpkg", "r11_endpoint_near_feature.yml", [], R(1, "fail", [F("endpoints_near_points", "error", "feature", "closed_line"), F("endpoints_near_points", "error", "feature", "nonlinear_geometry")])),
    # --- severity
    ("SEV-01", "baseline.gpkg", "r12_severity_warning_only.yml", [], R(0, "pass", [F("optional_extra_layer", "warning", "layer")])),
    ("SEV-02", "baseline.gpkg", "r12b_severity_critical.yml", [], R(1, "fail", [F("optional_extra_layer", "critical", "layer")])),
    ("SEV-03", "baseline.gpkg", "c_missing_layer_critical.yml", [], R(1, "fail", [F("absent_layer", "critical", "layer")], g="missing_layer_critical.json")),
    # --- zaleznosci / not_evaluated
    ("DEP-01", "mismatched_crs.gpkg", "c00_reference.yml", [], R(1, "fail", [F("lines_crs_matches", "error", "layer")], 3, "mismatched_crs.json")),
    ("DEP-02", "missing_line_crs.zip", "c00_reference.yml", [], R(1, "fail", [F("lines_crs_present", "error", "layer", "missing")], 4, "missing_line_crs.json")),
    ("DEP-03", "only_lines.gpkg", "c00_reference.yml", [], R(1, "fail", [F("required_layers", "error", "layer")], 5)),
    ("DEP-04", "null_line.gpkg", "c00_reference.yml", [], R(1, "fail", [F("lines_geometry_not_empty", "error", "feature", "null")], 0, "null_line.json")),
    ("DEP-05", "invalid_line.gpkg", "c00_reference.yml", [], R(1, "fail", [F("lines_geometry_valid", "error", "feature", "invalid")], 0, "invalid_line.json")),
    ("DEP-06", "duplicate_id.gpkg", "c00_reference.yml", [], R(1, "fail", [F("line_ids_unique", "error", "feature")] * 2, 0, "duplicate_id.json")),
    # --- dane: specyficzne zbiory
    ("GEO-01", "empty_features.gpkg", "c00_reference.yml", [], R(0, "pass")),
    ("GEO-02", "z_geometry.gpkg", "c00_reference.yml", [], R(0, "pass")),
    ("GEO-03", "empty_geometry.gpkg", "c00_reference.yml", [], R(1, "fail", [F("lines_geometry_not_empty", "error", "feature", "empty")])),
    # --- bledy techniczne danych
    ("DAT-01", "plain_sqlite.db", "c00_reference.yml", [], E(4, "technical_failure", "unsupported_dataset_artifact_format", "unsupported_format")),
    ("DAT-02", "not_a_dataset.txt", "c00_reference.yml", [], E(4, "technical_failure", "unsupported_dataset_artifact_format", "unsupported_format")),
    ("DAT-03", "unsupported.bin", "c00_reference.yml", [], E(4, "technical_failure", "unsupported_dataset_artifact_format", "unsupported_format")),
    ("DAT-04", "malformed.gpkg", "c00_reference.yml", [], E(2, "technical_failure", "dataset_artifact_unreadable", "unreadable_input", {"format": "geopackage"})),
    ("DAT-05", "truncated.zip", "c00_reference.yml", [], E(2, "technical_failure", "dataset_artifact_unreadable", "unreadable_input", {"format": "shapefile_zip"})),
    ("DAT-06", "incomplete.zip", "c00_reference.yml", [], E(2, "technical_failure", "dataset_artifact_unreadable", "unreadable_input", {"reason": "incomplete_shapefile"})),
    ("DAT-07", "unsafe.zip", "c00_reference.yml", [], E(2, "technical_failure", "dataset_artifact_unreadable", "unreadable_input", {"reason": "unsafe_archive_member"})),
    ("DAT-08", "zip_extra_member.zip", "c00_reference.yml", [], E(2, "technical_failure", "dataset_artifact_unreadable", "unreadable_input", {"reason": "unsupported_archive_member"})),
    ("DAT-09", "empty_file.gpkg", "c00_reference.yml", [], E(2, "dataset_artifact_access_failure", "dataset_artifact_access_failed")),
    ("DAT-10", "nie_istnieje.gpkg", "c00_reference.yml", [], E(2, "dataset_artifact_access_failure", "dataset_artifact_access_failed")),
    # --- limity
    ("LIM-01", "duplicate_id.gpkg", "c00_reference.yml", ["--limit", "max_findings=1"], E(2, "technical_failure", "validation_work_limit_exceeded", "limit_exceeded", {"limit": "max_findings", "configured_value": 1})),
    ("LIM-02", "duplicate_id.gpkg", "c00_reference.yml", ["--limit", "max_findings=2"], R(1, "fail", [F("line_ids_unique", "error", "feature")] * 2)),
    ("LIM-03", "baseline.gpkg", "c00_reference.yml", ["--limit", "max_layers=1"], E(2, "technical_failure", "validation_work_limit_exceeded", "limit_exceeded", {"limit": "max_layers"})),
    ("LIM-04", "baseline.gpkg", "c00_reference.yml", ["--limit", "max_source_bytes=77823"], E(2, "technical_failure", "validation_work_limit_exceeded", "limit_exceeded", {"limit": "max_source_bytes"})),
    ("LIM-05", "baseline.gpkg", "c00_reference.yml", ["--limit", "max_source_bytes=77824"], R(0, "pass")),
    ("LIM-06", "baseline.gpkg", "c00_reference.yml", ["--max-elapsed-seconds", "0.000001"], E(2, "technical_failure", "validation_deadline_exceeded", "limit_exceeded", {"limit": "max_elapsed_seconds"})),
    ("LIM-07", "baseline.gpkg", "c00_reference.yml", ["--limit", "foo=1"], E(64, "cli_configuration_error", "invalid_execution_profile")),
    ("LIM-08", "baseline.gpkg", "c00_reference.yml", ["--limit", "max_findings=0"], E(64, "cli_configuration_error", "invalid_execution_profile")),
    ("LIM-09", "baseline.gpkg", "c00_reference.yml", ["--max-elapsed-seconds", "0"], E(64, "cli_configuration_error", "invalid_execution_profile")),
    ("LIM-10", "baseline.gpkg", "c00_reference.yml", ["--limit", "max_features_per_layer=10", "--limit", "max_total_features=5"], E(64, "cli_configuration_error", "invalid_execution_profile")),
    ("LIM-11", "baseline.gpkg", "c00_reference.yml", ["--execution-profile", str(OUT / "nie_istnieje.json")], E(64, "cli_configuration_error", "invalid_execution_profile")),
]

# niepoprawne kontrakty: plik -> kody diagnostyczne, ktore MUSZA wystapic (reszta dozwolona)
CONTRACT_CODES = {
    "x01_malformed_yaml.yml": ["malformed_yaml"],
    "x02_alias.yml": ["forbidden_yaml_alias"],
    "x03_forbidden_tag.yml": ["forbidden_yaml_tag"],
    "x04_unknown_field.yml": ["unknown_field"],
    "x05_schema_version_2.yml": ["unsupported_schema_version"],
    "x06_missing_expected_crs.yml": ["missing_required_field"],
    "x07_lowercase_epsg.yml": ["invalid_expected_crs"],
    "x08_version_not_semver.yml": ["invalid_contract_version"],
    "x09_unknown_rule_type.yml": ["unknown_rule_type"],
    "x10_bad_severity.yml": ["invalid_rule_severity"],
    "x11_duplicate_rule_id.yml": ["duplicate_rule_id"],
    "x12_empty_rules.yml": ["missing_rules"],
    "x13_missing_boundary.yml": ["missing_boundary"],
    "x14_bad_bbox.yml": ["invalid_boundary"],
    "x15_wkt_not_polygon.yml": ["invalid_boundary"],
    "x16_endpoint_geographic_crs.yml": ["invalid_endpoint_crs"],
    "x17_non_blocking_provider.yml": ["non_blocking_prerequisite_provider"],
    "x18_missing_provider.yml": ["missing_prerequisite_provider"],
    "x19_repeated_selector.yml": ["repeated_rule_selector"],
    "x20_max_distance_zero.yml": ["invalid_max_distance"],
    "x21_bad_expected_type.yml": ["invalid_expected_type"],
    "x22_bad_null_policy.yml": ["invalid_null_policy"],
    "x23_duplicate_key.yml": ["duplicate_key"],
    "x24_two_documents.yml": ["multiple_documents"],
    "x25_invalid_utf8.yml": ["invalid_utf8"],
    "x26_unknown_rule_config_key.yml": ["unknown_field"],
    "x27_bad_contract_id.yml": ["invalid_contract_id"],
    "x28_missing_suggested_action.yml": ["missing_required_field"],
    "x30_boolean_scalar.yml": ["forbidden_yaml_tag"],
}
for i, (name, codes) in enumerate(CONTRACT_CODES.items(), 1):
    S.append((f"CTR-{i:02d}", "baseline.gpkg", name, [], ("contract", codes)))
S.append(("CTR-30", "baseline.gpkg", "x29_empty_file.yml", [], E(3, "contract_access_failure", "contract_access_failed")))
S.append(("CTR-31", "baseline.gpkg", "nie_istnieje.yml", [], E(3, "contract_access_failure", "contract_access_failed")))
S.append(("CTR-32", "unsupported.bin", "x10_bad_severity.yml", [], ("contract", ["invalid_rule_severity"])))


def run(sid, data, contract, extra, expect):
    json_path, gpkg_path = OUT / f"{sid}.json", OUT / f"{sid}.gpkg"
    for p in (json_path, gpkg_path):
        p.unlink(missing_ok=True)
    cmd = [*GL, "validate", str(D / data), "-c", str(C / contract), "--json", str(json_path),
           "--findings", str(gpkg_path), "--status", "never", "--error-format", "json", *extra]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    family = expect[0]
    problems: list[str] = []
    note = ""
    if family == "result":
        _, exit_code, verdict, findings, ne, golden = expect
        if proc.returncode != exit_code:
            problems.append(f"exit {proc.returncode} != {exit_code}: {proc.stderr[:120]}")
        else:
            doc = json.loads(json_path.read_bytes())
            got = [(f["rule_id"], f["severity"], f["target"]["kind"], f["details"].get("reason"))
                   for f in doc["findings"]]
            if doc["verdict"] != verdict:
                problems.append(f"verdict {doc['verdict']}")
            if got != findings:
                problems.append(f"findings {got}")
            if doc["summary"]["rules_not_evaluated"] != ne:
                problems.append(f"not_evaluated {doc['summary']['rules_not_evaluated']} != {ne}")
            if golden and not filecmp.cmp(json_path, GOLD / golden, shallow=False):
                problems.append(f"JSON rozni sie od {golden} (poza certyfikowanym stosem to dozwolone)")
            if not gpkg_path.exists():
                problems.append("brak findings.gpkg")
            note = f"{doc['summary']['findings_total']} findings, NE={ne}"
    else:
        diag = json.loads(proc.stderr.strip().splitlines()[-1]) if proc.stderr.strip() else {}
        if json_path.exists() or gpkg_path.exists():
            problems.append("powstal artefakt mimo bledu")
        if family == "contract":
            codes = {d["code"] for d in diag.get("details", {}).get("diagnostics", [])}
            if proc.returncode != 3 or diag.get("kind") != "contract_validation_failure":
                problems.append(f"exit {proc.returncode}, kind {diag.get('kind')}")
            missing = [c for c in expect[1] if c not in codes]
            if missing:
                problems.append(f"brak kodow {missing}, sa {sorted(codes)}")
            note = ",".join(sorted(codes))
        else:
            _, exit_code, kind, code, category, details = expect
            if proc.returncode != exit_code:
                problems.append(f"exit {proc.returncode} != {exit_code}: {proc.stderr[:120]}")
            if diag.get("kind") != kind or diag.get("code") != code:
                problems.append(f"kind/code {diag.get('kind')}/{diag.get('code')}")
            if category and diag.get("category") != category:
                problems.append(f"category {diag.get('category')}")
            for key, value in details.items():
                if diag.get("details", {}).get(key) != value:
                    problems.append(f"details.{key}={diag.get('details', {}).get(key)}")
            note = f"{kind}/{code}" + (f"/{diag.get('details')}" if diag.get("details") else "")
    return not problems, note, "; ".join(problems)


print("| ID | Dane | Kontrakt | Status | Obserwacja |\n|---|---|---|---|---|")
bad = 0
for sid, data, contract, extra, expect in S:
    ok, note, problem = run(sid, data, contract, extra, expect)
    bad += not ok
    print(f"| {sid} | `{data}` | `{contract}` | {'PASS' if ok else 'FAIL'} | {problem or note} |")
print(f"\nRAZEM: {len(S)} scenariuszy, niezgodnych: {bad}", file=sys.stderr)
sys.exit(1 if bad else 0)
```

## Dodatek C. `check_result.py` – kontrola kształtu JSON wyniku v2 i Findings GeoPackage

Użycie: `python3 check_result.py wynik.json [findings.gpkg]`; kod wyjścia 0 = zaliczono. Odtwarza kształt z `src/geolint_core/_result_schema.py` (to nie jest norma – patrz R10).

```python
#!/usr/bin/env python3
"""Sprawdza JSON wyniku (result_schema_version 2) i opcjonalnie Findings GeoPackage.

Uzycie: check_result.py wynik.json [findings.gpkg]
Kod wyjscia 0 = wszystkie kontrole OK, 1 = co najmniej jedna kontrola niezaliczona.
Kontrole wynikaja z src/geolint_core/_result_schema.py (kształt dokumentu) oraz
z niezmienników w src/geolint_core/_validation_result.py (spójność wyniku).
"""
import hashlib
import json
import sqlite3
import sys

TOP = ["findings", "provenance", "result_schema_version", "rule_outcomes", "summary", "verdict"]
PROV = ["compatibility_fingerprint", "compatibility_manifest", "dataset_artifact_sha256", "details",
        "engine_build_sha256", "engine_name", "engine_version", "validation_contract_sha256"]
DETAILS = ["dataset_artifact_format", "geometry_crs", "validation_contract_id",
           "validation_contract_schema_version", "validation_contract_version"]
OUTCOME = ["finding_count", "root_blocking_finding_ids", "rule_id", "status"]
FINDING = ["details", "diagnostic_geometry", "finding_id", "message", "rule_id", "severity",
           "suggested_action", "target"]
SUMMARY = ["findings_blocking", "findings_critical", "findings_error", "findings_info",
           "findings_total", "findings_warning", "rules_completed", "rules_declared",
           "rules_not_evaluated"]
BLOCKING = {"error", "critical"}
failures: list[str] = []


def check(condition: bool, message: str) -> None:
    print(("OK    " if condition else "FAIL  ") + message)
    if not condition:
        failures.append(message)


raw = open(sys.argv[1], "rb").read()
check(not raw.startswith(b"\xef\xbb\xbf"), "brak BOM")
check(not raw.endswith(b"\n"), "brak konczacego znaku nowej linii")
doc = json.loads(raw)
check(sorted(doc) == TOP, "klucze najwyzszego poziomu")
check(doc["result_schema_version"] == 2, "result_schema_version == 2")
check(doc["verdict"] in ("pass", "fail"), "verdict in {pass, fail}")
check(sorted(doc["provenance"]) == PROV, "klucze provenance")
check(sorted(doc["provenance"]["details"]) == DETAILS, "klucze provenance.details")
check(doc["provenance"]["details"]["dataset_artifact_format"] in ("geopackage", "shapefile_zip"),
      "dataset_artifact_format in {geopackage, shapefile_zip}")
for key in ("dataset_artifact_sha256", "validation_contract_sha256", "engine_build_sha256"):
    value = doc["provenance"][key]
    check(value.startswith("sha256:") and len(value) == 71, f"provenance.{key} ma postac sha256:<64 hex>")
check(all(sorted(o) == OUTCOME for o in doc["rule_outcomes"]), "klucze rule_outcomes[]")
check(all(sorted(f) == FINDING for f in doc["findings"]), "klucze findings[]")
check(sorted(doc["summary"]) == SUMMARY, "klucze summary")

findings, summary = doc["findings"], doc["summary"]
check([f["finding_id"] for f in findings] == [f"F{i:06d}" for i in range(1, len(findings) + 1)],
      "finding_id sekwencyjne F000001...")
check(all(f["target"]["kind"] in ("dataset", "layer", "field", "feature") for f in findings),
      "target.kind w slowniku")
check(all(f["severity"] in ("info", "warning", "error", "critical") for f in findings),
      "severity w slowniku")
blocking = sum(f["severity"] in BLOCKING for f in findings)
check(summary["findings_total"] == len(findings), "summary.findings_total == liczba findings")
check(summary["findings_blocking"] == blocking, "summary.findings_blocking == liczba blokujacych")
for sev in ("info", "warning", "error", "critical"):
    check(summary[f"findings_{sev}"] == sum(f["severity"] == sev for f in findings),
          f"summary.findings_{sev}")
check(doc["verdict"] == ("fail" if blocking else "pass"), "verdict == FAIL <=> istnieje finding blokujacy")
outcomes = doc["rule_outcomes"]
check(summary["rules_declared"] == len(outcomes), "summary.rules_declared == liczba rule_outcomes")
check(summary["rules_completed"] + summary["rules_not_evaluated"] == len(outcomes),
      "completed + not_evaluated == declared")
check(all(o["finding_count"] == sum(f["rule_id"] == o["rule_id"] for f in findings) for o in outcomes),
      "rule_outcomes[].finding_count zgodne z findings")
ids = {f["finding_id"] for f in findings if f["severity"] in BLOCKING}
check(all(set(o["root_blocking_finding_ids"]) <= ids for o in outcomes),
      "root_blocking_finding_ids wskazuja findings blokujace")
check(all((o["status"] == "not_evaluated") == bool(o["root_blocking_finding_ids"]) for o in outcomes),
      "status not_evaluated <=> niepuste root_blocking_finding_ids")

if len(sys.argv) > 2:
    db = sqlite3.connect(f"file:{sys.argv[2]}?mode=ro", uri=True)
    check(db.execute("PRAGMA integrity_check").fetchone() == ("ok",), "GPKG: PRAGMA integrity_check")
    check(db.execute("PRAGMA application_id").fetchone() == (1196437808,), "GPKG: application_id == GPKG")
    row = db.execute("SELECT artifact_schema_version, result_schema_version, verdict, result_sha256, "
                     "dataset_artifact_sha256, validation_contract_sha256 FROM validation_result").fetchall()
    check(len(row) == 1, "GPKG: validation_result ma dokladnie 1 wiersz")
    art, res, verdict, rsha, dsha, csha = row[0]
    check((art, res) == (2, 2), "GPKG: artifact_schema_version == 2 i result_schema_version == 2")
    check(verdict == doc["verdict"], "GPKG: verdict zgodny z JSON")
    check(rsha == "sha256:" + hashlib.sha256(raw).hexdigest(), "GPKG: result_sha256 == sha256 pliku JSON")
    check(dsha == doc["provenance"]["dataset_artifact_sha256"], "GPKG: dataset_artifact_sha256 zgodny z JSON")
    check(csha == doc["provenance"]["validation_contract_sha256"], "GPKG: validation_contract_sha256 zgodny")
    rows = db.execute("SELECT finding_id, rule_id, severity, target_kind, layer_name, field_name, "
                      "feature_index, geom IS NOT NULL FROM findings ORDER BY fid").fetchall()
    check(len(rows) == len(findings), "GPKG: liczba wierszy findings == liczba findings w JSON")
    check([r[0] for r in rows] == [f["finding_id"] for f in findings], "GPKG: kolejnosc finding_id jak w JSON")
    check([r[3] for r in rows] == [f["target"]["kind"] for f in findings], "GPKG: target_kind jak w JSON")
    check([bool(r[7]) for r in rows] == [f["diagnostic_geometry"] is not None for f in findings],
          "GPKG: geom NOT NULL <=> diagnostic_geometry != null")

print("\nWYNIK:", "ZALICZONO" if not failures else f"NIEZALICZONO ({len(failures)} kontroli)")
sys.exit(1 if failures else 0)
```

## Dodatek D. Wynik referencyjny przebiegu przygotowawczego (2026-10-07)

Środowisko: Linux x86-64, CPython 3.14.5, stos jak w nagłówku; paczka zbudowana od zera (Dodatek A), sterownik z Dodatku B. **104 scenariusze automatyczne, 0 niezgodności.**
Wyniki scenariuszy ręcznych (ENV, USE, HP-03/04, PRE, OUT, DET, LIM-12..14, STR, KG-01) są podane w rozdz. 6 jako (**obs.**). To jest wynik *referencyjny planu*, a nie wykonanie UAT – arkusz z rozdz. 7 pozostaje do wypełnienia przez testera.

<details><summary>Tabela wyjściowa sterownika (104 wiersze)</summary>

| ID | Dane | Kontrakt | Status | Obserwacja |
|---|---|---|---|---|
| HP-01 | `baseline.gpkg` | `c00_reference.yml` | PASS | 0 findings, NE=0 |
| HP-02 | `baseline.zip` | `c00_reference.yml` | PASS | 0 findings, NE=0 |
| HP-05a | `baseline.gpkg` | `c_missing_layer_info.yml` | PASS | 1 findings, NE=0 |
| HP-05b | `baseline.gpkg` | `c_missing_layer_warning.yml` | PASS | 1 findings, NE=0 |
| RT-01p | `baseline.gpkg` | `r01_required_layers.yml` | PASS | 0 findings, NE=0 |
| RT-01f | `only_lines.gpkg` | `r01_required_layers.yml` | PASS | 1 findings, NE=0 |
| RT-02p | `baseline.gpkg` | `r02_required_columns.yml` | PASS | 0 findings, NE=0 |
| RT-02f | `baseline.gpkg` | `c_missing_column.yml` | PASS | 1 findings, NE=0 |
| RT-03p | `baseline.gpkg` | `r03_field_types_string.yml` | PASS | 0 findings, NE=0 |
| RT-03f | `baseline.gpkg` | `r03b_field_types_integer.yml` | PASS | 1 findings, NE=0 |
| RT-03g | `int_line_id.gpkg` | `r03_field_types_string.yml` | PASS | 1 findings, NE=0 |
| RT-03i | `int_line_id.gpkg` | `r03b_field_types_integer.yml` | PASS | 0 findings, NE=0 |
| RT-04p | `baseline.gpkg` | `r04_unique_reject.yml` | PASS | 0 findings, NE=0 |
| RT-04f | `duplicate_id.gpkg` | `r04_unique_reject.yml` | PASS | 2 findings, NE=0 |
| RT-04n | `null_line_id.gpkg` | `r04_unique_reject.yml` | PASS | 1 findings, NE=0 |
| RT-04i | `null_line_id.gpkg` | `r04b_unique_ignore.yml` | PASS | 0 findings, NE=0 |
| RT-05p | `baseline.gpkg` | `r05_crs_present.yml` | PASS | 0 findings, NE=0 |
| RT-05f | `missing_line_crs.zip` | `r05_crs_present.yml` | PASS | 1 findings, NE=0 |
| RT-05u | `zip_bad_prj.zip` | `r05_crs_present.yml` | PASS | 1 findings, NE=0 |
| RT-06p | `baseline.gpkg` | `r06_crs_matches.yml` | PASS | 0 findings, NE=0 |
| RT-06f | `mismatched_crs.gpkg` | `r06_crs_matches.yml` | PASS | 1 findings, NE=0 |
| RT-06w | `wgs84_lines.gpkg` | `r13_wgs84_crs.yml` | PASS | 0 findings, NE=0 |
| RT-07p | `baseline.gpkg` | `r07_geometry_not_empty.yml` | PASS | 0 findings, NE=0 |
| RT-07n | `null_line.gpkg` | `r07_geometry_not_empty.yml` | PASS | 1 findings, NE=0 |
| RT-07e | `empty_geometry.gpkg` | `r07_geometry_not_empty.yml` | PASS | 1 findings, NE=0 |
| RT-08p | `baseline.gpkg` | `r08_geometry_valid.yml` | PASS | 0 findings, NE=0 |
| RT-08f | `invalid_line.gpkg` | `r08_geometry_valid.yml` | PASS | 1 findings, NE=0 |
| RT-08z | `z_geometry.gpkg` | `r08_geometry_valid.yml` | PASS | 0 findings, NE=0 |
| RT-09p | `baseline.gpkg` | `r09_coordinate_range.yml` | PASS | 0 findings, NE=0 |
| RT-09f | `outside_boundary.gpkg` | `r09_coordinate_range.yml` | PASS | 1 findings, NE=0 |
| RT-09g | `baseline.gpkg` | `c_boundary_narrow.yml` | PASS | 2 findings, NE=0 |
| RT-10p | `baseline.gpkg` | `r10_within_boundary.yml` | PASS | 0 findings, NE=0 |
| RT-10f | `outside_boundary.gpkg` | `r10_within_boundary.yml` | PASS | 1 findings, NE=0 |
| RT-10g | `baseline.gpkg` | `c_boundary_wkt.yml` | PASS | 1 findings, NE=0 |
| RT-11p | `baseline.gpkg` | `r11_endpoint_near_feature.yml` | PASS | 0 findings, NE=0 |
| RT-11f | `far_endpoints.gpkg` | `r11_endpoint_near_feature.yml` | PASS | 1 findings, NE=0 |
| RT-11e | `far_endpoints.gpkg` | `r11b_endpoint_loose.yml` | PASS | 0 findings, NE=0 |
| RT-11s | `baseline.gpkg` | `c_endpoint_strict.yml` | PASS | 4 findings, NE=0 |
| RT-11c | `closed_and_polygon_lines.gpkg` | `r11_endpoint_near_feature.yml` | PASS | 2 findings, NE=0 |
| SEV-01 | `baseline.gpkg` | `r12_severity_warning_only.yml` | PASS | 1 findings, NE=0 |
| SEV-02 | `baseline.gpkg` | `r12b_severity_critical.yml` | PASS | 1 findings, NE=0 |
| SEV-03 | `baseline.gpkg` | `c_missing_layer_critical.yml` | PASS | 1 findings, NE=0 |
| DEP-01 | `mismatched_crs.gpkg` | `c00_reference.yml` | PASS | 1 findings, NE=3 |
| DEP-02 | `missing_line_crs.zip` | `c00_reference.yml` | PASS | 1 findings, NE=4 |
| DEP-03 | `only_lines.gpkg` | `c00_reference.yml` | PASS | 1 findings, NE=5 |
| DEP-04 | `null_line.gpkg` | `c00_reference.yml` | PASS | 1 findings, NE=0 |
| DEP-05 | `invalid_line.gpkg` | `c00_reference.yml` | PASS | 1 findings, NE=0 |
| DEP-06 | `duplicate_id.gpkg` | `c00_reference.yml` | PASS | 2 findings, NE=0 |
| GEO-01 | `empty_features.gpkg` | `c00_reference.yml` | PASS | 0 findings, NE=0 |
| GEO-02 | `z_geometry.gpkg` | `c00_reference.yml` | PASS | 0 findings, NE=0 |
| GEO-03 | `empty_geometry.gpkg` | `c00_reference.yml` | PASS | 1 findings, NE=0 |
| DAT-01 | `plain_sqlite.db` | `c00_reference.yml` | PASS | technical_failure/unsupported_dataset_artifact_format |
| DAT-02 | `not_a_dataset.txt` | `c00_reference.yml` | PASS | technical_failure/unsupported_dataset_artifact_format |
| DAT-03 | `unsupported.bin` | `c00_reference.yml` | PASS | technical_failure/unsupported_dataset_artifact_format |
| DAT-04 | `malformed.gpkg` | `c00_reference.yml` | PASS | technical_failure/dataset_artifact_unreadable/{'format': 'geopackage'} |
| DAT-05 | `truncated.zip` | `c00_reference.yml` | PASS | technical_failure/dataset_artifact_unreadable/{'format': 'shapefile_zip'} |
| DAT-06 | `incomplete.zip` | `c00_reference.yml` | PASS | technical_failure/dataset_artifact_unreadable/{'format': 'shapefile_zip', 'reason': 'incomplete_shapefile'} |
| DAT-07 | `unsafe.zip` | `c00_reference.yml` | PASS | technical_failure/dataset_artifact_unreadable/{'format': 'shapefile_zip', 'reason': 'unsafe_archive_member'} |
| DAT-08 | `zip_extra_member.zip` | `c00_reference.yml` | PASS | technical_failure/dataset_artifact_unreadable/{'format': 'shapefile_zip', 'reason': 'unsupported_archive_member'} |
| DAT-09 | `empty_file.gpkg` | `c00_reference.yml` | PASS | dataset_artifact_access_failure/dataset_artifact_access_failed |
| DAT-10 | `nie_istnieje.gpkg` | `c00_reference.yml` | PASS | dataset_artifact_access_failure/dataset_artifact_access_failed |
| LIM-01 | `duplicate_id.gpkg` | `c00_reference.yml` | PASS | technical_failure/validation_work_limit_exceeded/{'limit': 'max_findings', 'configured_value': 1} |
| LIM-02 | `duplicate_id.gpkg` | `c00_reference.yml` | PASS | 2 findings, NE=0 |
| LIM-03 | `baseline.gpkg` | `c00_reference.yml` | PASS | technical_failure/validation_work_limit_exceeded/{'limit': 'max_layers', 'configured_value': 1} |
| LIM-04 | `baseline.gpkg` | `c00_reference.yml` | PASS | technical_failure/validation_work_limit_exceeded/{'limit': 'max_source_bytes', 'configured_value': 77823} |
| LIM-05 | `baseline.gpkg` | `c00_reference.yml` | PASS | 0 findings, NE=0 |
| LIM-06 | `baseline.gpkg` | `c00_reference.yml` | PASS | technical_failure/validation_deadline_exceeded/{'limit': 'max_elapsed_seconds', 'configured_value': 1e-06} |
| LIM-07 | `baseline.gpkg` | `c00_reference.yml` | PASS | cli_configuration_error/invalid_execution_profile |
| LIM-08 | `baseline.gpkg` | `c00_reference.yml` | PASS | cli_configuration_error/invalid_execution_profile |
| LIM-09 | `baseline.gpkg` | `c00_reference.yml` | PASS | cli_configuration_error/invalid_execution_profile |
| LIM-10 | `baseline.gpkg` | `c00_reference.yml` | PASS | cli_configuration_error/invalid_execution_profile |
| LIM-11 | `baseline.gpkg` | `c00_reference.yml` | PASS | cli_configuration_error/invalid_execution_profile |
| CTR-01 | `baseline.gpkg` | `x01_malformed_yaml.yml` | PASS | malformed_yaml |
| CTR-02 | `baseline.gpkg` | `x02_alias.yml` | PASS | forbidden_yaml_alias |
| CTR-03 | `baseline.gpkg` | `x03_forbidden_tag.yml` | PASS | forbidden_yaml_tag |
| CTR-04 | `baseline.gpkg` | `x04_unknown_field.yml` | PASS | unknown_field |
| CTR-05 | `baseline.gpkg` | `x05_schema_version_2.yml` | PASS | unsupported_schema_version |
| CTR-06 | `baseline.gpkg` | `x06_missing_expected_crs.yml` | PASS | invalid_expected_crs,missing_required_field |
| CTR-07 | `baseline.gpkg` | `x07_lowercase_epsg.yml` | PASS | invalid_expected_crs |
| CTR-08 | `baseline.gpkg` | `x08_version_not_semver.yml` | PASS | invalid_contract_version |
| CTR-09 | `baseline.gpkg` | `x09_unknown_rule_type.yml` | PASS | unknown_rule_type |
| CTR-10 | `baseline.gpkg` | `x10_bad_severity.yml` | PASS | invalid_rule_severity |
| CTR-11 | `baseline.gpkg` | `x11_duplicate_rule_id.yml` | PASS | duplicate_rule_id |
| CTR-12 | `baseline.gpkg` | `x12_empty_rules.yml` | PASS | missing_rules |
| CTR-13 | `baseline.gpkg` | `x13_missing_boundary.yml` | PASS | missing_boundary |
| CTR-14 | `baseline.gpkg` | `x14_bad_bbox.yml` | PASS | invalid_boundary |
| CTR-15 | `baseline.gpkg` | `x15_wkt_not_polygon.yml` | PASS | invalid_boundary |
| CTR-16 | `baseline.gpkg` | `x16_endpoint_geographic_crs.yml` | PASS | invalid_endpoint_crs |
| CTR-17 | `baseline.gpkg` | `x17_non_blocking_provider.yml` | PASS | non_blocking_prerequisite_provider |
| CTR-18 | `baseline.gpkg` | `x18_missing_provider.yml` | PASS | missing_prerequisite_provider |
| CTR-19 | `baseline.gpkg` | `x19_repeated_selector.yml` | PASS | duplicate_prerequisite_provider,repeated_rule_selector |
| CTR-20 | `baseline.gpkg` | `x20_max_distance_zero.yml` | PASS | invalid_max_distance |
| CTR-21 | `baseline.gpkg` | `x21_bad_expected_type.yml` | PASS | invalid_expected_type |
| CTR-22 | `baseline.gpkg` | `x22_bad_null_policy.yml` | PASS | invalid_null_policy |
| CTR-23 | `baseline.gpkg` | `x23_duplicate_key.yml` | PASS | duplicate_key |
| CTR-24 | `baseline.gpkg` | `x24_two_documents.yml` | PASS | multiple_documents |
| CTR-25 | `baseline.gpkg` | `x25_invalid_utf8.yml` | PASS | invalid_utf8 |
| CTR-26 | `baseline.gpkg` | `x26_unknown_rule_config_key.yml` | PASS | unknown_field |
| CTR-27 | `baseline.gpkg` | `x27_bad_contract_id.yml` | PASS | invalid_contract_id |
| CTR-28 | `baseline.gpkg` | `x28_missing_suggested_action.yml` | PASS | invalid_suggested_action,missing_required_field |
| CTR-29 | `baseline.gpkg` | `x30_boolean_scalar.yml` | PASS | forbidden_yaml_tag |
| CTR-30 | `baseline.gpkg` | `x29_empty_file.yml` | PASS | contract_access_failure/contract_access_failed |
| CTR-31 | `baseline.gpkg` | `nie_istnieje.yml` | PASS | contract_access_failure/contract_access_failed |
| CTR-32 | `unsupported.bin` | `x10_bad_severity.yml` | PASS | invalid_rule_severity |

</details>
