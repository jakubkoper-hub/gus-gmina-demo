#!/usr/bin/env python3
"""Pobiera publiczne dane GUS BDL dla gminy i rysuje wykres.

Narzędzie demonstracyjne: tylko odczyt i wizualizacja otwartych danych
statystycznych. Nie zawiera prognoz ani danych niestatystycznych.

Źródło API: https://bdl.stat.gov.pl/api/v1
Dokumentacja: https://api.stat.gov.pl/Home/BdlApi
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

API_BASE = "https://bdl.stat.gov.pl/api/v1"
USER_AGENT = "gus-gmina-demo/1.0 (IBP; ibp.edu.pl)"
DEFAULT_PAGE_SIZE = 100
MAX_RETRIES = 4

# Zweryfikowane w API BDL (GET /variables?subject-id=...), grudzień 2026.
# Ludność ogółem — temat P1336, miejsce zamieszkania, stan na 31 grudnia.
VAR_POPULATION_TOTAL = 60641

# Urodzenia żywe ogółem — temat P1873 (ruch naturalny wg płci).
VAR_LIVE_BIRTHS = 59

# Ludność wg pojedynczych roczników wieku, ogółem — temat P1341.
# W BDL nie ma gotowych grup „0–6” ani „7–14”; grupy funkcyjne to m.in.
# 0–2 i 3–6 oraz 7–12 i 13–15. Suma roczników daje dokładnie 0–6 i 7–14.
VAR_AGE_0_6 = (71, 72, 73, 74, 75, 76, 77)  # lata 0, 1, 2, 3, 4, 5, 6
VAR_AGE_7_14 = (78, 79, 80, 81, 82, 83, 84, 85)  # lata 7–14

ALL_VARIABLE_IDS = (
    (VAR_POPULATION_TOTAL, VAR_LIVE_BIRTHS) + VAR_AGE_0_6 + VAR_AGE_7_14
)

KIND_LABELS = {
    "1": "gmina miejska",
    "2": "gmina wiejska",
    "3": "gmina miejsko-wiejska",
    "4": "miasto w gminie miejsko-wiejskiej",
    "5": "obszar wiejski w gminie miejsko-wiejskiej",
    "8": "dzielnica",
    "9": "dzielnica",
}

# Rodzaje oznaczające całą gminę (bez podziału na miasto / obszar wiejski).
WHOLE_GMINA_KINDS = {"1", "2", "3"}

# Atrybuty BDL oznaczające brak wartości do prezentacji.
MISSING_ATTR_IDS = {4, 14, 15, 50, 91}


@dataclass(frozen=True)
class Unit:
    id: str
    name: str
    level: int
    kind: str | None = None
    parent_id: str | None = None

    @property
    def teryt(self) -> str | None:
        """Siedmiocyfrowy kod TERYT (WWPPGGK) zakodowany w 12-znakowym id BDL."""
        if len(self.id) == 12 and self.id.isdigit() and self.level == 6:
            return self.id[2:4] + self.id[7:12]
        return None

    @property
    def kind_label(self) -> str:
        if not self.kind:
            return "nieznany rodzaj"
        return KIND_LABELS.get(str(self.kind), f"rodzaj {self.kind}")


@dataclass
class Series:
    variable_id: int
    values: dict[int, float | None] = field(default_factory=dict)


class BdlError(RuntimeError):
    """Błąd komunikacji z API BDL lub niejednoznacznego wyboru gminy."""


class BdlClient:
    def __init__(self, api_key: str | None = None, timeout: float = 30.0) -> None:
        self.api_key = api_key or os.environ.get("BDL_API_KEY") or None
        self.timeout = timeout

    def get(self, path: str, params: list[tuple[str, str]] | None = None) -> dict[str, Any]:
        query = list(params or [])
        if not any(k == "format" for k, _ in query):
            query.append(("format", "json"))
        if not any(k == "lang" for k, _ in query):
            query.append(("lang", "pl"))
        url = f"{API_BASE}{path}"
        if query:
            url = f"{url}?{urllib.parse.urlencode(query, doseq=True, encoding='utf-8')}"

        headers = {
            "Accept": "application/json",
            "Accept-Language": "pl",
            "User-Agent": USER_AGENT,
        }
        if self.api_key:
            headers["X-ClientId"] = self.api_key

        last_error: Exception | None = None
        for attempt in range(1, MAX_RETRIES + 1):
            request = urllib.request.Request(url, headers=headers)
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    return json.load(response)
            except urllib.error.HTTPError as exc:
                body = exc.read().decode("utf-8", "replace")
                if exc.code in {429, 500, 502, 503, 504} and attempt < MAX_RETRIES:
                    time.sleep(min(8.0, 0.5 * 2 ** attempt))
                    last_error = exc
                    continue
                raise BdlError(
                    f"API BDL zwróciło błąd HTTP {exc.code} dla {path}: {body[:400]}"
                ) from exc
            except urllib.error.URLError as exc:
                if attempt < MAX_RETRIES:
                    time.sleep(min(8.0, 0.5 * 2 ** attempt))
                    last_error = exc
                    continue
                raise BdlError(f"Nie udało się połączyć z API BDL: {exc}") from exc
        raise BdlError(f"Nie udało się pobrać danych z API BDL: {last_error}")

    def paginate(self, path: str, params: list[tuple[str, str]] | None = None) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        page = 0
        while True:
            page_params = list(params or [])
            page_params.append(("page", str(page)))
            if not any(k == "page-size" for k, _ in page_params):
                page_params.append(("page-size", str(DEFAULT_PAGE_SIZE)))
            payload = self.get(path, page_params)
            batch = payload.get("results") or []
            results.extend(batch)
            total = payload.get("totalRecords")
            if not batch or (total is not None and len(results) >= total):
                break
            if not (payload.get("links") or {}).get("next"):
                break
            page += 1
            time.sleep(0.21)  # limit anonimowy: 5 żądań na sekundę
        return results


def unit_from_api(raw: dict[str, Any]) -> Unit:
    return Unit(
        id=str(raw["id"]),
        name=str(raw["name"]),
        level=int(raw.get("level", 6)),
        kind=str(raw["kind"]) if raw.get("kind") is not None else None,
        parent_id=str(raw["parentId"]) if raw.get("parentId") else None,
    )


def normalize_name(value: str) -> str:
    text = value.strip()
    text = re.sub(r"^gmina\s+", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+", " ", text)
    return text.casefold()


def looks_like_bdl_id(value: str) -> bool:
    return bool(re.fullmatch(r"\d{12}", value.strip()))


def looks_like_teryt(value: str) -> bool:
    return bool(re.fullmatch(r"\d{7}", value.strip()))


def format_unit(unit: Unit) -> str:
    teryt = unit.teryt or "—"
    return f"{unit.name}  |  BDL {unit.id}  |  TERYT {teryt}  |  {unit.kind_label}"


def resolve_unit(client: BdlClient, query: str) -> Unit:
    query = query.strip()
    if not query:
        raise BdlError("Podaj nazwę gminy, kod TERYT (7 cyfr) lub identyfikator BDL (12 cyfr).")

    if looks_like_bdl_id(query):
        payload = client.get(f"/units/{query}")
        unit = unit_from_api(payload)
        if unit.level != 6:
            raise BdlError(
                f"Identyfikator {query} wskazuje jednostkę poziomu {unit.level} "
                f"({unit.name}), a nie gminę (poziom 6)."
            )
        return unit

    if looks_like_teryt(query):
        return resolve_by_teryt(client, query)

    return resolve_by_name(client, query)


def resolve_by_name(client: BdlClient, name: str) -> Unit:
    raw_units = client.paginate(
        "/units/search",
        [("name", name), ("level", "6"), ("page-size", str(DEFAULT_PAGE_SIZE))],
    )
    units = [unit_from_api(item) for item in raw_units]
    if not units:
        raise BdlError(f"Nie znaleziono gminy o nazwie „{name}”.")

    exact = [u for u in units if normalize_name(u.name) == normalize_name(name)]
    candidates = exact or units

    whole = [u for u in candidates if (u.kind or "") in WHOLE_GMINA_KINDS]
    if len(whole) == 1:
        return whole[0]
    if len(candidates) == 1:
        return candidates[0]

    listing = "\n".join(f"  {format_unit(u)}" for u in candidates)
    raise BdlError(
        "Znaleziono więcej niż jedną jednostkę. Podaj dokładniejszą nazwę, "
        "kod TERYT albo 12-cyfrowy identyfikator BDL:\n" + listing
    )


def resolve_by_teryt(client: BdlClient, teryt: str) -> Unit:
    woj = teryt[:2]
    voivodeships = [
        unit_from_api(item)
        for item in client.paginate("/units", [("level", "2"), ("page-size", "50")])
    ]
    matches = [v for v in voivodeships if v.id[2:4] == woj]
    if len(matches) != 1:
        raise BdlError(f"Nie udało się dopasować województwa do kodu TERYT {teryt}.")

    gminas = [
        unit_from_api(item)
        for item in client.paginate(
            "/units",
            [
                ("parent-id", matches[0].id),
                ("level", "6"),
                ("page-size", str(DEFAULT_PAGE_SIZE)),
            ],
        )
    ]
    found = [u for u in gminas if u.teryt == teryt]
    if not found:
        raise BdlError(f"Nie znaleziono gminy o kodzie TERYT {teryt}.")
    whole = [u for u in found if (u.kind or "") in WHOLE_GMINA_KINDS]
    if len(whole) == 1:
        return whole[0]
    if len(found) == 1:
        return found[0]
    listing = "\n".join(f"  {format_unit(u)}" for u in found)
    raise BdlError("Kod TERYT wskazuje więcej niż jedną jednostkę:\n" + listing)


def parse_values(raw_values: list[dict[str, Any]]) -> dict[int, float | None]:
    parsed: dict[int, float | None] = {}
    for item in raw_values:
        try:
            year = int(item["year"])
        except (KeyError, TypeError, ValueError):
            continue
        attr_id = item.get("attrId")
        value = item.get("val")
        if attr_id in MISSING_ATTR_IDS or value is None:
            parsed[year] = None
        else:
            parsed[year] = float(value)
    return parsed


def fetch_series(client: BdlClient, unit_id: str) -> dict[int, Series]:
    params: list[tuple[str, str]] = [("page-size", "50")]
    for variable_id in ALL_VARIABLE_IDS:
        params.append(("var-id", str(variable_id)))
    payload = client.get(f"/data/by-unit/{unit_id}", params)
    series_map: dict[int, Series] = {}
    for item in payload.get("results") or []:
        variable_id = int(item["id"])
        series_map[variable_id] = Series(
            variable_id=variable_id,
            values=parse_values(item.get("values") or []),
        )
    missing = [vid for vid in ALL_VARIABLE_IDS if vid not in series_map]
    if missing:
        raise BdlError(
            "API BDL nie zwróciło wszystkich oczekiwanych zmiennych: "
            + ", ".join(str(v) for v in missing)
        )
    return series_map


def sum_years(parts: list[dict[int, float | None]], years: list[int]) -> dict[int, float | None]:
    """Sum component series for each year; missing if any part is absent."""
    totals: dict[int, float | None] = {}
    for year in years:
        values = [series.get(year) for series in parts]
        if any(value is None for value in values):
            totals[year] = None
        else:
            totals[year] = float(sum(values))  # type: ignore[arg-type]
    return totals


def collect_years(series_map: dict[int, Series]) -> list[int]:
    years: set[int] = set()
    for series in series_map.values():
        years.update(series.values.keys())
    return sorted(years)


def build_table(series_map: dict[int, Series]) -> list[dict[str, Any]]:
    years = collect_years(series_map)
    age_0_6 = sum_years([series_map[vid].values for vid in VAR_AGE_0_6], years)
    age_7_14 = sum_years([series_map[vid].values for vid in VAR_AGE_7_14], years)
    rows = []
    for year in years:
        rows.append(
            {
                "rok": year,
                "ludnosc_ogolem": series_map[VAR_POPULATION_TOTAL].values.get(year),
                "wiek_0_6": age_0_6.get(year),
                "wiek_7_14": age_7_14.get(year),
                "urodzenia_zywe": series_map[VAR_LIVE_BIRTHS].values.get(year),
            }
        )
    return rows


def write_csv(path: Path, unit: Unit, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    comments = [
        "# Źródło: Główny Urząd Statystyczny, Bank Danych Lokalnych",
        "# API: https://bdl.stat.gov.pl/api/v1",
        f"# Gmina: {unit.name}",
        f"# Identyfikator BDL: {unit.id}",
        f"# TERYT (WWPPGGK): {unit.teryt or '—'}",
        f"# Rodzaj jednostki: {unit.kind_label}",
        "# Zmienne:",
        "#   ludnosc_ogolem — temat P1336, zmienna 60641 "
        "(ogółem, miejsce zamieszkania, stan na 31 grudnia, ogółem)",
        "#   wiek_0_6 — suma roczników 0–6, temat P1341, zmienne 71–77 (ogółem)",
        "#   wiek_7_14 — suma roczników 7–14, temat P1341, zmienne 78–85 (ogółem)",
        "#   urodzenia_zywe — temat P1873, zmienna 59 (urodzenia żywe, ogółem)",
        "# Wartości puste oznaczają brak danych w źródle dla danego roku.",
    ]
    fieldnames = ["rok", "ludnosc_ogolem", "wiek_0_6", "wiek_7_14", "urodzenia_zywe"]
    with path.open("w", encoding="utf-8", newline="") as handle:
        for line in comments:
            handle.write(line + "\n")
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    key: "" if row[key] is None else (int(row[key]) if float(row[key]).is_integer() else row[key])
                    for key in fieldnames
                }
            )


def _xy(rows: list[dict[str, Any]], column: str) -> tuple[list[int], list[float]]:
    xs: list[int] = []
    ys: list[float] = []
    for row in rows:
        value = row[column]
        if value is not None:
            xs.append(int(row["rok"]))
            ys.append(float(value))
    return xs, ys


def write_chart(path: Path, unit: Unit, rows: list[dict[str, Any]]) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    path.parent.mkdir(parents=True, exist_ok=True)
    plt.rcParams["font.family"] = "DejaVu Sans"
    plt.rcParams["axes.grid"] = True
    plt.rcParams["grid.alpha"] = 0.25
    plt.rcParams["grid.linestyle"] = "--"

    teryt_label = unit.teryt or "—"
    fig, axes = plt.subplots(3, 1, figsize=(11, 9.2), sharex=True)
    fig.suptitle(
        f"Gmina {unit.name}  ·  TERYT {teryt_label}",
        fontsize=14,
        fontweight="bold",
        y=0.98,
    )

    x, y = _xy(rows, "ludnosc_ogolem")
    axes[0].plot(x, y, color="#1f4e79", linewidth=2.2, marker="o", markersize=3.5)
    axes[0].set_ylabel("osoby")
    axes[0].set_title("Ludność ogółem (miejsce zamieszkania, 31 grudnia)")
    if y:
        axes[0].annotate(
            f"{int(y[-1]):,}".replace(",", " "),
            (x[-1], y[-1]),
            textcoords="offset points",
            xytext=(6, 6),
            fontsize=8,
            color="#1f4e79",
        )

    x1, y1 = _xy(rows, "wiek_0_6")
    x2, y2 = _xy(rows, "wiek_7_14")
    axes[1].plot(x1, y1, color="#2a9d8f", linewidth=2.2, marker="o", markersize=3.5, label="0–6 lat")
    axes[1].plot(x2, y2, color="#e9c46a", linewidth=2.2, marker="o", markersize=3.5, label="7–14 lat")
    axes[1].set_ylabel("osoby")
    axes[1].set_title("Ludność w wieku 0–6 i 7–14 lat (suma pojedynczych roczników)")
    axes[1].legend(frameon=False, loc="upper right")

    x3, y3 = _xy(rows, "urodzenia_zywe")
    axes[2].bar(x3, y3, color="#c1666b", width=0.8, alpha=0.9, label="Urodzenia żywe")
    axes[2].set_ylabel("osoby")
    axes[2].set_xlabel("Rok")
    axes[2].set_title("Urodzenia żywe")
    if x3:
        axes[2].set_xticks(x3[::2] if len(x3) > 16 else x3)
        axes[2].tick_params(axis="x", rotation=45)

    for ax in axes:
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        ax.margins(x=0.02)

    fig.text(
        0.02,
        0.012,
        "Źródło: Główny Urząd Statystyczny, Bank Danych Lokalnych (bdl.stat.gov.pl). "
        "Wykres demonstracyjny — dane publiczne, bez opracowań prognostycznych. "
        f"Identyfikator BDL: {unit.id}.",
        fontsize=7.5,
        color="#444444",
        wrap=True,
        ha="left",
        va="bottom",
    )
    fig.tight_layout(rect=(0, 0.04, 1, 0.96))
    fig.savefig(path, dpi=150)
    plt.close(fig)


def slugify(name: str) -> str:
    translit = str.maketrans(
        {
            "ą": "a",
            "ć": "c",
            "ę": "e",
            "ł": "l",
            "ń": "n",
            "ó": "o",
            "ś": "s",
            "ż": "z",
            "ź": "z",
            "Ą": "A",
            "Ć": "C",
            "Ę": "E",
            "Ł": "L",
            "Ń": "N",
            "Ó": "O",
            "Ś": "S",
            "Ż": "Z",
            "Ź": "Z",
        }
    )
    text = name.translate(translit)
    text = re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-").lower()
    return text or "gmina"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Pobiera z publicznego API GUS BDL ludność, grupy wieku 0–6 i 7–14 "
            "oraz urodzenia żywe dla wybranej gminy, zapisuje CSV i wykres PNG."
        )
    )
    parser.add_argument(
        "--gmina",
        required=True,
        help='Nazwa gminy (np. "Bełżyce"), kod TERYT (7 cyfr) albo identyfikator BDL (12 cyfr)',
    )
    parser.add_argument(
        "--output-dir",
        default="output",
        help="Katalog wynikowy (domyślnie: output)",
    )
    parser.add_argument(
        "--prefix",
        default=None,
        help="Prefiks nazw plików (domyślnie: znormalizowana nazwa gminy)",
    )
    parser.add_argument(
        "--csv",
        default=None,
        help="Ścieżka pliku CSV (nadpisuje --output-dir i --prefix)",
    )
    parser.add_argument(
        "--png",
        default=None,
        help="Ścieżka pliku PNG (nadpisuje --output-dir i --prefix)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    client = BdlClient()
    try:
        unit = resolve_unit(client, args.gmina)
        series_map = fetch_series(client, unit.id)
    except BdlError as exc:
        print(f"Błąd: {exc}", file=sys.stderr)
        return 1

    rows = build_table(series_map)
    if not rows:
        print("Błąd: API nie zwróciło żadnych wartości dla wybranej gminy.", file=sys.stderr)
        return 1

    prefix = args.prefix or slugify(unit.name)
    output_dir = Path(args.output_dir)
    csv_path = Path(args.csv) if args.csv else output_dir / f"{prefix}.csv"
    png_path = Path(args.png) if args.png else output_dir / f"{prefix}.png"

    write_csv(csv_path, unit, rows)
    write_chart(png_path, unit, rows)

    last_pop = next(
        (row["ludnosc_ogolem"] for row in reversed(rows) if row["ludnosc_ogolem"] is not None),
        None,
    )
    last_year = next(
        (row["rok"] for row in reversed(rows) if row["ludnosc_ogolem"] is not None),
        None,
    )
    print(f"Gmina:     {unit.name}")
    print(f"BDL id:    {unit.id}")
    print(f"TERYT:     {unit.teryt or '—'}")
    print(f"Rodzaj:    {unit.kind_label}")
    if last_pop is not None and last_year is not None:
        print(f"Ludność:   {int(last_pop)} (stan na 31.12.{last_year})")
    print(f"CSV:       {csv_path}")
    print(f"Wykres:    {png_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
