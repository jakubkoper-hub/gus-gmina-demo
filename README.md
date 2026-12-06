# gus-gmina-demo

Małe narzędzie open-source, które pobiera publiczne dane Głównego Urzędu Statystycznego z Banku Danych Lokalnych i rysuje czytelny wykres dla wybranej gminy.

**Autor:** dr Jakub Koper, Instytut Badań Predykcyjnych im. Jana Zamoyskiego (IBP), [ibp.edu.pl](https://ibp.edu.pl)  
**Licencja:** MIT

Narzędzie wyłącznie odczytuje i wizualizuje otwarte dane statystyczne. Nie zawiera prognoz, danych klientów ani logiki analitycznej IBP.

---

## Po polsku

### Co robi

Dla gminy podanej **po nazwie**, **siedmiocyfrowym kodzie TERYT** albo **dwunastocyfrowym identyfikatorze BDL** pobiera z publicznego API BDL (`https://bdl.stat.gov.pl/api/v1`):

- ludność ogółem w latach (miejsce zamieszkania, stan na 31 grudnia),
- ludność w wieku **0–6** i **7–14** lat,
- urodzenia żywe.

Zapisuje plik CSV i wykres PNG (trzy panele).

Identyfikatory zmiennych zostały sprawdzone w API i nie są zgadywane. W BDL nie ma gotowych grup „0–6” ani „7–14” (najbliższe grupy funkcyjne to m.in. 0–2 i 3–6 oraz 7–12 i 13–15). Dlatego liczby dla 0–6 i 7–14 powstają jako **suma pojedynczych roczników wieku**.

| Seria | Temat BDL | Identyfikatory zmiennych |
| --- | --- | --- |
| Ludność ogółem | P1336 — ludność wg miejsca zamieszkania i płci | **60641** (ogółem, miejsce zamieszkania, 31 grudnia) |
| Wiek 0–6 lat | P1341 — ludność wg pojedynczych roczników wieku i płci | **71–77** (roczniki 0, 1, 2, 3, 4, 5, 6; ogółem) |
| Wiek 7–14 lat | P1341 | **78–85** (roczniki 7–14; ogółem) |
| Urodzenia żywe | P1873 — ruch naturalny wg płci | **59** (urodzenia żywe, ogółem) |

API działa bez klucza, z limitami dla użytkowników anonimowych (m.in. 5 żądań na sekundę, 100 na 15 minut, 10 000 na 7 dni). Opcjonalny klucz — uzyskany po rejestracji na [portalu API GUS](https://api.stat.gov.pl/Home/BdlApi) — należy ustawić w zmiennej środowiskowej `BDL_API_KEY`. Program wyśle go jako nagłówek `X-ClientId`.

### Instalacja

Wymagany Python 3.10 lub nowszy.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### Przykład

```bash
python gus_gmina.py --gmina "Bełżyce"
python gus_gmina.py --gmina 0609013
python gus_gmina.py --gmina 060611109013 --output-dir docs --prefix example
```

Domyślnie pliki trafiają do katalogu `output/`. Przykładowy wykres dla gminy Bełżyce jest w [docs/example.png](docs/example.png).

Jeśli nazwa pasuje do kilku jednostek (np. gmina oraz osobno miasto i obszar wiejski), program wybiera całą gminę. Gdy nadal jest wiele trafień, wypisuje listę z kodami BDL i TERYT i kończy działanie — wtedy podaj dokładniejszą nazwę albo kod.

### Źródło danych

[Bank Danych Lokalnych GUS](https://bdl.stat.gov.pl) · [Dokumentacja API BDL](https://api.stat.gov.pl/Home/BdlApi)

---

## English

A small open-source tool that downloads public municipality-level statistics from Statistics Poland’s Local Data Bank (BDL) and draws a chart.

**Author:** dr Jakub Koper, Jan Zamoyski Institute of Predictive Research (IBP), [ibp.edu.pl](https://ibp.edu.pl)  
**License:** MIT

It only fetches and visualises public statistical data. It does not include forecasts, client data, or IBP analytical logic.

### What it does

Given a municipality **name**, a **7-digit TERYT** code, or a **12-digit BDL unit id**, the tool requests from `https://bdl.stat.gov.pl/api/v1`:

- total population over time (place of residence, as of 31 December),
- population aged **0–6** and **7–14**,
- live births.

It writes a CSV file and a three-panel PNG chart.

Variable IDs were looked up in the API rather than guessed. BDL has no ready-made 0–6 or 7–14 age bands (the closest functional groups are e.g. 0–2 and 3–6, or 7–12 and 13–15). The 0–6 and 7–14 series are therefore **sums of single years of age**.

| Series | BDL subject | Variable IDs |
| --- | --- | --- |
| Total population | P1336 | **60641** (total, place of residence, 31 December) |
| Age 0–6 | P1341 (single years of age) | **71–77** (ages 0–6, total) |
| Age 7–14 | P1341 | **78–85** (ages 7–14, total) |
| Live births | P1873 | **59** (live births, total) |

The API works without a key, with anonymous rate limits. An optional key from the [GUS API portal](https://api.stat.gov.pl/Home/BdlApi) can be provided as `BDL_API_KEY` and is sent in the `X-ClientId` header.

### Install

Python 3.10 or newer:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### Example

```bash
python gus_gmina.py --gmina "Bełżyce"
python gus_gmina.py --gmina 0609013
python gus_gmina.py --gmina 060611109013 --output-dir docs --prefix example
```

Output goes to `output/` by default. A sample chart for Bełżyce is in [docs/example.png](docs/example.png).

### Data source

[Statistics Poland, Local Data Bank](https://bdl.stat.gov.pl) · [BDL API documentation](https://api.stat.gov.pl/Home/BdlApi)
