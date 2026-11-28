"""Update the published tracker from recurring USDA and NOAA releases."""

import argparse
import csv
import io
import json
import re
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from html import unescape
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urljoin
from urllib.request import Request, urlopen

from openpyxl import load_workbook

ERS = "https://ers.usda.gov/data-products/agricultural-productivity-in-the-united-states"
GE = "https://ers.usda.gov/data-products/adoption-of-genetically-engineered-crops-in-the-united-states"
FAOSTAT_CATALOG = "https://bulks-faostat.fao.org/production/datasets_E.json"
NOAA = "https://oceanservice.noaa.gov/hazards/hypoxia/"
NASS = "https://esmis.nal.usda.gov/publication/crop-production"
NASS_ANNUAL = NASS + "-annual-summary"
NASS_ACREAGE = "https://esmis.nal.usda.gov/publication/acreage"
CROPS = {
    "Corn": ("Corn for grain", 56),
    "Cotton": ("Cotton, all", None),
    "Soy": ("Soybeans for beans", 60),
    "Wheat": ("Wheat, all", 60),
}
PRODUCTIVITY = {
    "output": "Total agricultural output",
    "inputs": "Total agricultural inputs",
    "tfp": "Total factor productivity (TFP)",
    "land": "Capital inputs: Land",
}
GE_SHEETS = {"Corn": "Corn", "Soybeans": "Soybeans", "Upland Cotton": "Cotton"}
CURRENT_YEAR = date.today().year


def fetch(url, encoding="utf-8"):
    request = Request(url, headers={"User-Agent": "BTI-Sustainable-Intensification-Tracker/1.0"})
    for attempt in range(3):
        try:
            with urlopen(request, timeout=25) as response:
                return response.read() if encoding is None else response.read().decode(encoding)
        except (OSError, URLError):
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def download_link(page, pattern):
    links = re.findall(r'href="(' + pattern + r'(?:\?[^"]*)?)"', fetch(page), re.I)
    require(links, f"Expected download link missing from {page}")
    # The current release precedes the archived release on each ERS page.
    return urljoin(page, unescape(links[0]))


def read_csv(source, columns):
    reader = csv.DictReader(io.StringIO(source.lstrip("\ufeff")))
    require(set(columns).issubset(reader.fieldnames or []), f"Unexpected CSV headers: {reader.fieldnames}")
    return reader


def record(years, year, value, first, low, high):
    require(first <= year <= CURRENT_YEAR and low <= value <= high and year not in years,
            f"Unexpected observation or duplicate year: {year}, {value}")
    years[year] = value


def points(years, first, previous=None):
    end = max(years, default=0)
    require(end >= max((p["year"] for p in previous or []), default=first),
            f"Source ends at {end}, earlier than the published series")
    require(sorted(years) == list(range(first, end + 1)), f"Missing years in {first}–{end}")
    return [{"year": year, "value": years[year]} for year in sorted(years)]


def refresh_productivity(data):
    url = download_link(ERS, r'/media/[^"]+/table-1-indices-of-farm-outputs-inputs-and-total-factor-productivity[^"]*\.csv')
    ais = {label: key for key, label in PRODUCTIVITY.items()}
    values = {key: {} for key in PRODUCTIVITY}
    for row in read_csv(fetch(url, "utf-8-sig"), ("Attribute", "Year", "Value")):
        attribute = row["Attribute"].strip()
        if attribute in ais:
            record(values[ais[attribute]], int(row["Year"]), float(row["Value"]), 1948, 0.001, 50)
    ends = {key: max(series, default=0) for key, series in values.items()}
    require(len(set(ends.values())) == 1, f"Different end years in ERS Table 1: {ends}")
    for key, series in values.items():
        points(series, 1948)
        index = {year: round(100 * value / series[1990], 6) for year, value in series.items() if year >= 1990}
        data["overview"][key] = points(index, 1990, data["overview"][key])
    tfp = data["rd"]["productivityComparison"]
    tfp["values"] = points(values["tfp"], 1948, tfp["values"])
    if tfp["source"].split("?")[0] != url.split("?")[0]:
        tfp.pop("release", None)
        tfp.pop("checked", None)
    tfp["source"] = url.split("?")[0]
    output = values["output"]
    water = data["water"]
    base = next(p["value"] for p in water["total"] if p["year"] == 1960) / output[1960]
    water["intensity"] = [
        {"year": p["year"], "value": round(100 * p["value"] / output[p["year"]] / base, 6)}
        for p in water["total"]
    ]
    return {"source": tfp["source"], "through": ends["output"]}


def ge_observations(sheet):
    rows = iter(sheet.values)
    for name, *_ in rows:
        if str(name).startswith("All GE varieties (percent of all "):
            break
    else:
        raise ValueError(f"All GE varieties table missing from {sheet.title}")
    header = next(rows)
    require(header[0] == "State/Year", f"Unexpected GE year header in {sheet.title}")
    columns = {index: int(year) for index, year in enumerate(header) if re.fullmatch(r"20\d\d", str(year))}
    for row in rows:
        if str(row[0]).strip() == "United States":
            values = {}
            for index, year in columns.items():
                record(values, year, float(row[index]), 2000, 0, 100)
            return values
        if not row[0]:
            break
    raise ValueError(f"US total missing from the GE table in {sheet.title}")


def nass_ge_observations(report, year):
    headings = {
        "Corn": "Corn Biotechnology Varieties as a Percent of All Corn Planted",
        "Upland Cotton": "Upland Cotton Biotechnology Varieties as a Percent of Upland Cotton Planted",
        "Soybeans": "Soybean Biotechnology Varieties as a Percent of All Soybeans Planted",
    }
    sections = {}
    for crop, title in headings.items():
        match = re.search(r"(?m)^" + re.escape(title) +
                          r" -\s*States\s+and\s+United States:\s*(\d{4}) and (\d{4}) *$", report)
        require(match is not None and [int(match[1]), int(match[2])] == [year - 1, year],
                f"Acreage biotech years did not match for {crop}")
        sections[crop] = (match.start(), match.end())
    ends = [first for first, _ in sections.values()] + [len(report)]
    values = {}
    for crop, (_, start) in sections.items():
        table = report[start:min(following for following in ends if following > start)]
        match = re.search(
            r"(?m)^ +: +[^:\n]+: +All biotech varieties[^\n]*\n"
            r"[^\n]*\n +: +(\d{4}) +: +(\d{4}) +: +(\d{4}) +: +(\d{4}) *$"
            r".*?^United States \.+: +\d+ +\d+ +(\d+) +(\d+) *$",
            table, re.S | re.M,
        )
        require(match is not None and [int(match[i]) for i in range(1, 5)] == [year - 1, year] * 2,
                f"National biotech estimates did not match the printed columns for {crop}")
        values[crop] = [int(match[5]), int(match[6])]
    return values


def refresh_ge(data):
    url = download_link(GE, r'/media/[^"]+/genetically-engineered-varieties-of-corn-upland-cotton-and-soybeans[^"]*\.xlsx')
    workbook = load_workbook(io.BytesIO(fetch(url, None)), read_only=True, data_only=True, keep_links=False)
    series = data["practices"]["ge"]
    try:
        values = {crop["name"]: ge_observations(workbook[GE_SHEETS[crop["name"]]]) for crop in series}
    finally:
        workbook.close()
    endpoints = {max(rows) for rows in values.values()}
    require(len(endpoints) == 1, "Different end years in national GE crop adoption")
    ers_year = endpoints.pop()
    acreage = dict(
        (2000 + int(year), urljoin(NASS_ACREAGE, link))
        for link, year in re.findall(r'href="(/sites/default/release-files/[^"]+/acrg06(\d\d)\.txt)"',
                                     fetch(NASS_ACREAGE), re.I)
    )
    require(acreage, "No June NASS Acreage text releases found")
    supplemental = {}
    for year in sorted(year for year in acreage if year > ers_year):
        require(year <= CURRENT_YEAR, f"Unexpected NASS survey year {year}")
        supplement = nass_ge_observations(fetch(acreage[year], "latin-1").replace("\r", ""), year)
        for name, (prior, value) in supplement.items():
            require(values[name].get(year - 1) == prior, f"USDA adoption series disagree for {name} in {year - 1}")
            record(values[name], year, value, 2000, 0, 100)
        supplemental[year] = acreage[year]
    for crop in series:
        crop["values"] = points(values[crop["name"]], 2000, crop["values"])
        for point in crop["values"]:
            if point["year"] in supplemental:
                point["exportSource"] = f"USDA NASS, June Acreage ({supplemental[point['year']]})"
    return {"source": url.split("?")[0], "through": max([ers_year, *supplemental]),
            "nassReleases": supplemental}


def refresh_nitrogen(data):
    catalog = json.loads(fetch(FAOSTAT_CATALOG, "utf-8-sig"))["Datasets"]["Dataset"]
    dataset = next(item for item in catalog if item["DatasetCode"] == "ESB")
    url = dataset["FileLocation"]
    require(url.startswith("https://bulks-faostat.fao.org/production/"), "Unexpected FAOSTAT host")
    series = {
        ("Nutrient balance", "Cropland nitrogen per unit area", "kg/ha"): "croplandBalance",
        ("Nutrient balance", "Cropland nitrogen use efficiency", "%"): "croplandEfficiency",
        ("Input", "Cropland nitrogen per unit area", "kg/ha"): "inputs",
        ("Outputs", "Cropland nitrogen per unit area", "kg/ha"): "outputs",
    }
    values = {key: {} for key in series.values()}
    columns = {"Area Code (M49)", "Year", "Item", "Element", "Unit", "Value"}
    with zipfile.ZipFile(io.BytesIO(fetch(url, None))) as archive:
        tables = [name for name in archive.namelist() if name.endswith("_(Normalized).csv")]
        require(len(tables) == 1, "FAOSTAT archive does not contain one normalized data table")
        with archive.open(tables[0]) as table:
            reader = csv.DictReader(io.TextIOWrapper(table, encoding="latin-1"))
            require(columns.issubset(reader.fieldnames or []), "FAOSTAT index headers changed")
            for row in reader:
                if row["Area Code (M49)"].strip(" '") != "840":
                    continue
                key = series.get((row["Item"], row["Element"], row["Unit"]))
                if key:
                    record(values[key], int(row["Year"]), float(row["Value"]), 1961, -500, 500)
    ends = {key: max(rows, default=0) for key, rows in values.items()}
    require(len(set(ends.values())) == 1 and ends["croplandBalance"] >= 2023,
            f"Missing or mismatched FAOSTAT coverage: {ends}")
    for rows in values.values():
        points(rows, 1961)
    balance = values["croplandBalance"]
    efficiency = values["croplandEfficiency"]
    for year in balance:
        inputs, outputs = values["inputs"][year], values["outputs"][year]
        require(inputs > 0 and abs(inputs - outputs - balance[year]) < 0.001
                and abs(100 * outputs / inputs - efficiency[year]) < 0.01,
                f"FAOSTAT inputs and outputs do not reconcile in {year}")
    for key in ("croplandBalance", "croplandEfficiency"):
        data["nitrogen"][key] = points(values[key], 1961, data["nitrogen"].get(key))
    return {"source": url, "through": ends["croplandBalance"]}


def refresh_hypoxia(data):
    page = re.sub(r"\s+", " ", unescape(fetch(NOAA)))
    latest_figure = re.findall(r"hypoxia-fig-(20\d\d)\.", page, re.I)
    require(latest_figure, "NOAA latest Gulf hypoxia figure was not found")
    latest_year = max(map(int, latest_figure))
    matches = re.findall(
        r"At ([\d,]+(?:\.\d+)?) square miles, the (20\d\d) hypoxic zone[^<]*(?:measured|surveyed)",
        page, re.I,
    )
    current = data["nitrogen"]["hypoxia"]
    observations = {p["year"]: p["value"] for p in current}
    for value, year in matches:
        year, value = int(year), float(value.replace(",", ""))
        require(2000 <= year <= CURRENT_YEAR and 0 <= value < 15000, "Unexpected NOAA survey year or area")
        observations[year] = value
    require(str(latest_year) in {year for _, year in matches} and latest_year >= max(p["year"] for p in current),
            "NOAA narrative does not confirm the newest published survey")
    current = [{"year": year, "value": value} for year, value in sorted(observations.items())]
    data["nitrogen"]["hypoxia"] = current
    data["nitrogen"]["hypoxia_average"] = [
        {"year": current[i]["year"], "value": round(sum(p["value"] for p in current[i - 4:i + 1]) / 5, 1)}
        for i in range(4, len(current))
    ]
    return {"source": NOAA, "through": latest_year}


def crop_links(page, annual=False):
    pattern = r'href="(/sites/default/release-files/[^"]+/crop' + (r"an(\d\d)" if annual else r"(\d\d)(\d\d)(_\d+)?") + r'\.txt)"'
    urls = {}
    for match in re.finditer(pattern, fetch(page), re.I):
        if annual:
            release = (2000 + int(match[2]), 1)
        else:
            release = (2000 + int(match[3]), int(match[2]))
        if (2026, 1) <= release <= (CURRENT_YEAR + 1, 12) and 1 <= release[1] <= 12:
            urls[release] = urljoin(page, match[1])
    require(urls, f"No recent USDA Crop Production releases found at {page}")
    return urls


def crop_report(source):
    # The monthly and annual texts wrap the title differently. Match only the
    # national tables that begin on their own line, then validate their headers.
    heading = r"(?m)^Crop Area Planted and Harvested, Yield, and Production in Domestic Units\s+-\s*United States:\s*(\d{4}) and (\d{4})( *\(continued\))? *\n"
    matches = list(re.finditer(heading, source))
    if not matches:
        return {}
    require(len(matches) == 2, "Unexpected number of national crop tables")
    a, b = matches
    years = [int(a[1]), int(a[2])]
    require(years == [int(b[1]), int(b[2])] and years[1] - years[0] == 1 and not a[3] and b[3],
            f"Unexpected national crop table years: {a[0]!r}, {b[0]!r}")
    area = source[a.end():b.start()]
    production = source[b.end():].split("Crop Area Planted and Harvested, Yield, and Production in Metric Units", 1)[0]
    require("1,000 acres" in area and "Yield per acre" in production, "National crop table units changed")
    rows = {}
    for crop, (label, _) in CROPS.items():
        area_row = crop_cells(area, label)
        production_row = crop_cells(production, label)
        for index, year in enumerate(years):
            planted = area_row[index]
            if planted is None:
                continue
            require(0 < planted < 200000, f"Invalid acreage for {crop} in {year}")
            rows[crop, year] = (planted, area_row[index + 2], production_row[index], production_row[index + 2])
    return rows


def crop_cells(table, label):
    # Four fixed-width cells. Read their starts from the published column-year
    # line rather than splitting on whitespace, which collapses missing cells.
    header = re.search(r"(?m)^ +:( +\d{4} +):( +\d{4} +):( +\d{4} +):( +\d{4} *)$", table)
    require(header is not None, f"Crop year columns were not found for {label}")
    line = re.search(r"(?m)^" + re.escape(label) + r" *(?:\d/ *)?\.+[^:\n]*:([^\n]*)$", table)
    if not line:
        return [None] * 4
    # Column boundaries follow the vertical rules in the year header. Printed
    # numbers are right-aligned within those fields.
    starts = [header.start(i) - header.start(1) for i in range(1, 5)]
    ends = [start - 1 for start in starts[1:]] + [None]
    cells = [line[1][start:end].strip() for start, end in zip(starts, ends)]
    return [None if cell in ("", "(NA)", "(D)") else float(cell.replace(",", "")) for cell in cells]


def refreshed_crops(data, root):
    path = root / "land-nass-2026.csv"
    existing = read_csv(path.read_text(), ("crop", "year", "source", "yield_unit"))
    rows = {(r["crop"], int(r["year"])): r for r in existing}
    previous = data.get("sourceUpdates", {}).get("cropProduction", {})
    annual = crop_links(NASS_ANNUAL, annual=True)
    monthly = crop_links(NASS)
    last_annual = max(annual)
    last_monthly = max(monthly)
    require(last_monthly >= tuple(previous.get("latestMonthlyRelease", [2026, 10])),
            "USDA monthly index predates the tracker")
    final_year = last_annual[0] - 1
    require(final_year >= previous.get("intensityThrough", 2025), "USDA annual index predates the tracker")
    annual_rows = crop_report(fetch(annual[last_annual], "latin-1").replace("\r", ""))
    require(all((crop, final_year) in annual_rows for crop in CROPS), "USDA annual summary is incomplete")
    # Apply the latest annual summary and later monthly revisions in publication
    # order. Future harvest estimates update planted area only until the first
    # annual summary for that crop year.
    releases = [(last_annual, annual[last_annual], annual_rows)]
    monthly_releases = sorted((release, url) for release, url in monthly.items() if release >= max(last_annual, (2026, 10)))
    with ThreadPoolExecutor(max_workers=4) as pool:
        for (release, url), report in zip(monthly_releases, pool.map(lambda url: fetch(url, "latin-1"), [url for _, url in monthly_releases])):
            parsed = crop_report(report.replace("\r", ""))
            require(parsed, f"Could not locate crop tables in {url}")
            releases.append((release, url, parsed))
    for release, url, observations in releases:
        for (crop, year), (planted, harvested, yield_, production) in observations.items():
            if (year < 2025 or
                    release == last_annual and year == 2025 and previous.get("intensityThrough", 2025) == 2025):
                continue
            require(year <= min(CURRENT_YEAR, release[0]), f"Unexpected crop year {year}")
            row = dict.fromkeys(existing.fieldnames, "")
            row.update(crop=crop, year=year, planted_1000_acres=planted, source="USDA NASS Crop Production",
                       source_url=url)
            if year <= final_year:
                if None in (harvested, yield_, production):
                    continue
                _, pounds_per_bushel = CROPS[crop]
                calculated_yield = (production * 480 if crop == "Cotton" else production) / harvested
                require(0 < harvested <= planted and production > 0 and yield_ > 0
                        and abs(calculated_yield - yield_) <= (0.6 if crop == "Cotton" else 0.06),
                        f"Crop yield and production disagree for {crop} in {year}")
                pounds_per_acre = calculated_yield * pounds_per_bushel if pounds_per_bushel else yield_
                row.update(harvested_1000_acres=harvested, reported_yield_per_acre=yield_, production=production,
                           production_unit="1000 bushels" if pounds_per_bushel else "1000 480-lb net-weight bales",
                           harvested_hectares_per_metric_tonne=round(0.40468564224 / (pounds_per_acre * 0.00045359237), 6),
                           yield_unit="bushels/acre" if pounds_per_bushel else "lb lint/acre")
            elif (crop, year) in rows and rows[crop, year]["harvested_hectares_per_metric_tonne"]:
                continue
            rows[crop, year] = row

    area_endpoints = set()
    for key, field, scale in (("area", "planted_1000_acres", 1000),
                              ("intensity", "harvested_hectares_per_metric_tonne", 1)):
        for series in data["land"][key]:
            if series["name"] not in CROPS:
                continue
            relevant = [row for (crop, _), row in sorted(rows.items()) if crop == series["name"] and row[field] != ""]
            values = {int(row["year"]): round(float(row[field]) / scale, 6) for row in relevant}
            series["values"] = points(values, 1961, series["values"])
            for point, row in zip(series["values"], relevant):
                if point["year"] > final_year:
                    point["approximate"] = True
                if row.get("source_url"):
                    point["exportSource"] = f"USDA NASS ({row['source_url']})"
            if key == "area":
                area_endpoints.add(max(values))
            else:
                require(max(values) == final_year, f"{series['name']} yield does not reach {final_year}")
    require(len(area_endpoints) == 1, f"Crop acreage ends in different years: {area_endpoints}")
    out = io.StringIO(newline="")
    fields = [*existing.fieldnames]
    if "source_url" not in fields:
        fields.append("source_url")
    writer = csv.DictWriter(out, fields, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows[key] for key in sorted(rows))
    return {"source": NASS, "through": area_endpoints.pop(), "intensityThrough": final_year,
            "latestMonthlyRelease": list(last_monthly)}, out.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("site", type=Path, help="Directory containing the public tracker assets")
    args = parser.parse_args()
    data_path = args.site / "data.json"
    data = json.loads(data_path.read_text())
    # Validate every source before changing any published file. If a feed fails
    # the workflow, the previous Pages deployment and data remain available.
    with ThreadPoolExecutor(max_workers=5) as pool:
        checks = {
            "productivity": pool.submit(refresh_productivity, data),
            "geAdoption": pool.submit(refresh_ge, data),
            "croplandNitrogen": pool.submit(refresh_nitrogen, data),
            "gulfHypoxia": pool.submit(refresh_hypoxia, data),
            "cropProduction": pool.submit(refreshed_crops, data, args.site),
        }
        updates = {name: check.result() for name, check in checks.items()}
    updates["cropProduction"], crop_csv = updates["cropProduction"]
    data["sourceUpdates"] = updates
    data["sourceCheckDate"] = date.today().isoformat()
    data_path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    (args.site / "land-nass-2026.csv").write_bytes(crop_csv.encode())
    for name, value in updates.items():
        print(f"{name}: through {value['through']} • {value['source']}")


if __name__ == "__main__":
    main()
