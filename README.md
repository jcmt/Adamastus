# Adamastus

**Azores Fisheries Data & Analysis**

Adamastus is an independent Python project for collecting, storing and exploring fisheries landings data published by [LOTAÇOR](https://www.lotacor.pt/). It currently retrieves the monthly aggregated reports `Descargas nos Açores` (`DNA`) and `Descargas por Ilha` (`DPI`), and provides a multi-page Streamlit dashboard.

The application and dashboard interface are in **Portuguese (Portugal)**. Project documentation and code comments are in English.

> **Data-use notice:** The software is released under the BSD 3-Clause licence. This licence does not cover LOTAÇOR data. Permission and applicable reuse conditions for redistribution of downloaded data have not yet been confirmed. The repository therefore excludes the local database and CSV exports by default. See [DATA_SOURCES.md](DATA_SOURCES.md).

## Features

- Retrieve LOTAÇOR data by calendar month for `DNA` and `DPI` reports.
- Store observations and download history in a local SQLite database.
- Skip successfully downloaded months on subsequent runs, or refresh a selected period.
- Export stored observations to CSV.
- Explore long-term patterns, species, seasonality, island-level landings and data coverage in a Streamlit dashboard.

The API responses examined so far contain species-level aggregates for the requested date interval. The monthly records are therefore **monthly aggregates, not daily observations**.

## Requirements

- Python 3.11 or later
- [uv](https://docs.astral.sh/uv/)

## Installation

Clone the repository and enter the project directory:

```bash
git clone <repository-url>
cd Adamastus
uv sync
```

`uv sync` creates the project environment and installs the dependencies declared in `pyproject.toml`.

## Download data

Download both report types from January 2020 to the current date (the defaults in `config.py`):

```bash
uv run python main.py
```

The start date must be the first day of a month. The end date must be the last day of a month,
or today when downloading the current partial month. This keeps monthly aggregates consistent.
The current month is refreshed as the end date advances, rather than being treated as complete
after its first successful download.

For a smaller initial test:

```bash
uv run python main.py --start-date 2020-01-01 --end-date 2020-03-31 --workers 2
```

Useful options:

```bash
# Download only one report type
uv run python main.py --query-types DNA
uv run python main.py --query-types DPI

# Re-download and replace data for the selected months
uv run python main.py --start-date 2020-01-01 --end-date 2020-03-31 --refresh

# Export the existing database without contacting the API
uv run python main.py --export-only
```

The command exits with a non-zero status if any monthly request fails, which is useful for
scheduled runs and GitHub Actions.

The downloader writes the SQLite database to `data/lotacor.db` and the CSV export to `data/exports/lotacor_monthly.csv`. These generated files are ignored by Git. Run the downloader locally before launching the dashboard if you do not already have a database.

## Run the dashboard

```bash
uv run streamlit run dashboard/Visao_geral.py
```

The dashboard contains five pages:

1. **Visão geral** — long-term averages, annual trends, latest-year-to-date metrics and species composition.
2. **Análise por espécie** — annual species comparisons, trends and exploratory composition indicators.
3. **Sazonalidade** — monthly patterns overall and by species.
4. **Desembarques por ilha** — island-level landed quantity, economic value, weighted average price and leading species.
5. **Cobertura dos dados** — monthly API request coverage for both regional (`DNA`) and island (`DPI`) reports.
6. **Quotas** — single-species comparison of LOTAÇOR landings with verified national and regional quota records, with source links and management events.
7. **Atividade AIS** — vessel-level apparent fishing events from Global Fishing Watch, split between activity in the Azores EEZ and the curated Azorean fleet.

The dashboard interface is in Portuguese. The page filenames use ASCII characters to avoid filename-encoding issues across operating systems.

## Data interpretation

- `DNA` represents the regional report, `Descargas nos Açores`.
- `DPI` represents the island report, `Descargas por Ilha`.
- The database retains report type, query filters, island labels and download history.
- A successful response containing no species records is recorded as a successful download with zero observation rows. Failed requests are recorded separately and can be retried on a later run.
- Island-level average prices are weighted, calculated as total economic value divided by total landed weight.
- Landings data alone do not measure stock abundance, fishing mortality or ecological biodiversity. Interpret trends and composition indicators with care.

## Tests

Run the automated unit tests from the project root:

```bash
uv run python -m unittest discover -s tests -v
```

The tests cover analysis calculations, SQLite storage and migration, monthly date handling,
and command-line failure reporting. The Streamlit pages should also be checked visually with
representative local data after installation.

## Project layout

```text
Adamastus/
├── analysis/             # Analysis and derived indicators
├── dashboard/            # Portuguese Streamlit dashboard
│   └── pages/            # Additional dashboard pages
├── lotacor/              # API client, downloader, database and exports
│   └── ais/              # Global Fishing Watch AIS collector and storage
├── tests/                # Automated unit tests
├── data/                 # Local SQLite database, fleet register and CSV exports
├── figures/              # Locally generated figures (not committed)
├── config.py             # Paths and download settings
├── main.py               # Downloader command-line entry point
├── pyproject.toml        # Project metadata and dependencies
├── requirements.txt      # Dependencies for hosts that use pip
└── DATA_SOURCES.md       # Data provenance and reuse notes
```

## Configuration and network notes

Settings such as the date range, worker count, API URL and TLS verification are in `config.py`.

TLS certificate verification is enabled by default. If certificate verification fails, first update the local certificate bundle and check the network configuration:

```bash
uv pip install --upgrade certifi
```

`VERIFY_TLS = False` is available only as a temporary diagnostic workaround. Do not use it as a permanent setting.

## Licence

The Adamastus source code is distributed under the [BSD 3-Clause licence](LICENSE). Third-party packages retain their own licences. LOTAÇOR data are not covered by the software licence; see [DATA_SOURCES.md](DATA_SOURCES.md).

## AI-assisted development

Development of Adamastus involved assistance from ChatGPT (OpenAI). See [AI_ASSISTANCE.md](AI_ASSISTANCE.md) for details of how AI was used and the maintainer's responsibilities.


## AIS-derived fishing activity

Adamastus includes an optional Global Fishing Watch (GFW) collector. It stores vessel-level
apparent fishing events in the same local SQLite database as the LOTAÇOR observations. The dashboard currently analyses one cohort: `azores_eez`, comprising apparent fishing
events matched to the Azores EEZ, regardless of vessel flag or home fleet. The database schema
retains the optional `azorean_fleet` cohort for possible future use, but it is not presented
in the dashboard because a sufficiently complete authoritative regional fleet register has
not yet been established. Portuguese flag state is not evidence of Azorean fleet membership.
The collector does not download raw AIS position streams. GFW apparent fishing events are
model-derived indicators, not direct observations of fishing gear deployment or catch.

### 1. Obtain and set a GFW API token

Create an API token at <https://globalfishingwatch.org/our-apis/> and accept the applicable
terms. In macOS Terminal, set it for the current shell:

```bash
export GFW_API_ACCESS_TOKEN='paste-your-token-here'
```

To make it available in new zsh terminals, add the export command to `~/.zshrc`, then open a
new terminal. Never commit the token or put it in dashboard code.

### 2. Initialise the AIS tables

First ensure that the normal Adamastus SQLite database exists. If you already use Adamastus,
keep your existing `data/lotacor.db`; do not delete it. Back it up before schema changes:

```bash
cp data/lotacor.db data/lotacor-backup-before-ais.db
```

Then initialise the additional AIS tables:

```bash
uv run python -m lotacor.ais.gfw_collector --init-db
```

This adds `ais_vessels`, `ais_fishing_events`, `ais_event_cohorts`,
`ais_fleet_membership` and `ais_collection_log`. It does not delete or rebuild the existing
LOTAÇOR tables. If you are creating a database from scratch, run the normal LOTAÇOR downloader
first so its observation and download-history tables are also created.

### 3. Optional: prepare a verified Azorean fleet register

This step is not required for the current dashboard or the standard EEZ collection. Do not
populate the file using Portuguese flag state alone. Only add vessels when an authoritative
source confirms their membership in the regional fleet. Each row must have an authoritative
source and at least one identifier (`gfw_vessel_id`, `mmsi` or `imo`). Example:

```csv
gfw_vessel_id,vessel_name,mmsi,imo,source,source_url,notes,active
,EXAMPLE VESSEL,263000000,,Official fleet register,https://example.org/register,Replace with verified vessel record,1
```

The example is illustrative only; do not leave it in the file or use it as a real vessel. The
collector resolves MMSI/IMO values through GFW and only accepts a unique exact match against
AIS self-reported identifiers. Ambiguous or unmatched vessels are skipped and reported in the
log. A Portuguese flag alone is not sufficient evidence that a vessel belongs to the Azorean
fleet. Retain the official source and the reason for regional fleet membership.

### 4. Run a small initial collection

The API end date is exclusive. The following example requests events starting 1 November 2026
up to (but not including) 22 November 2026:

```bash
uv run python -m lotacor.ais.gfw_collector \
    --start-date 2026-11-01 \
    --end-date 2026-11-22 \
    --cohort azores_eez
```

The default collection is `azores_eez`. The optional `azorean_fleet` and `both` modes are
retained for future use, but should only be used after a verified regional fleet register
has been assembled. The current dashboard intentionally excludes that unverified cohort.

Without explicit dates, the script requests a rolling 14-day interval ending five days before
the current date. This allows for the several-day publication delay in GFW's AIS-derived data.
Repeated runs are safe: event IDs and cohort memberships are upserted rather than duplicated.

### 5. Inspect the new database

Open `data/lotacor.db` with DB Browser for SQLite or query it with Python. For example:

```sql
SELECT cohort, COUNT(*) AS event_count,
       COUNT(DISTINCT e.gfw_vessel_id) AS vessel_count
FROM ais_event_cohorts AS c
JOIN ais_fishing_events AS e USING (event_id)
GROUP BY cohort;
```

```sql
SELECT v.vessel_name, v.flag, v.gear_type,
       COUNT(*) AS fishing_events,
       MIN(e.event_start) AS first_event,
       MAX(e.event_end) AS last_event
FROM ais_fishing_events AS e
LEFT JOIN ais_vessels AS v USING (gfw_vessel_id)
GROUP BY e.gfw_vessel_id
ORDER BY fishing_events DESC;
```

### 6. Schedule regular collection

Once the initial run has been checked, schedule the same command daily (for example with
`cron` or macOS `launchd`). The rolling window re-queries recent dates so that late-arriving
records can be added. Keep the token available to the scheduled process. The collector records
successes and failures in `ais_collection_log`.

### AIS dashboard interpretation

The dashboard page `Atividade AIS` currently displays only **Embarcações a operar na ZEE
dos Açores**: all GFW apparent fishing events detected within the Azores EEZ, irrespective
of vessel flag or home fleet. It does not attempt to distinguish the regional fleet because
a complete authoritative vessel register is not yet available. The annual comparison chart
shows the number of distinct vessels with AIS fishing events and the total LOTAÇOR DNA
landings volume on separate vertical axes. Only complete LOTAÇOR calendar years are used.

The map aggregates event positions into 0.1-degree cells (approximately 11 km in latitude)
and displays only cells containing at least two distinct events. The fixed Plotly density-map
smoothing radius is 5. Cell intensity is the sum of estimated fishing hours only when hours are
available for every event in the selected period; otherwise it is the number of events. This is
a gridded representation of GFW apparent fishing events, not a direct measurement of fishing
effort or a continuous AIS track.

Three optional polygon layers are retrieved from the Blue Azores ArcGIS FeatureServer:
`Areas restricao pesca` (layer 231), `Regulamentos pesca areas protegidas zona maritima santa
maria` (layer 224), and `Parque marinho` (layer 234). These are displayed as mapped planning
areas. Their presence on the map is not a legal determination that all fishing is prohibited.
The applicable regime depends on the protected-area category, fishing gear, activity, exceptions
and current legislation. In particular, Decreto Legislativo Regional n.º 6/2026/A permits
commercial tuna pole-and-line fishing in high-protection areas. The map therefore keeps mapped
areas visually distinct and provides a legal caveat rather than labelling every polygon as a
no-fishing zone.

### AIS interpretation and limitations

- GFW apparent fishing events are model-derived from AIS and are not equivalent to observed
  catch, landings, fishing mortality or confirmed gear deployment.
- Vessels that do not transmit AIS, have poor reception or are misclassified may be absent or
  incorrectly represented.
- GFW vessel IDs identify records in GFW's identity system; changes in MMSI, IMO, flag or name
  require care when interpreting a vessel's history.
- Azorean fleet membership must be supported by an explicit official or otherwise documented
  source. It is not inferred from Portuguese flag or presence in the Azores EEZ.
- GFW API access is for non-commercial use under its terms. Review the current licence, rate
  limits, attribution requirements and dataset caveats before publishing or redistributing data.
- The initial implementation collects fishing events and vessel identity. It does not yet
  collect continuous AIS positions, port visits, encounters or SAR detections.

## Shared data folder (Google Drive)

Adamastus synchronises its six shared data files automatically from the public
Google Drive folder configured by `ADAMASTUS_DRIVE_FOLDER_ID`. No Google Cloud
project, API key, OAuth credentials or Streamlit secrets are required. The
folder must be shared as **Anyone with the link – Viewer**.

The synchronisation runs synchronously during the first execution of any
Streamlit dashboard page in a Python process, before the page reads the
 database. The shared initialisation function is in `dashboard/common.py`;
individual pages call `initialise_app_data()`, which is cached with
`st.cache_resource`. The Streamlit status message identifies when
`lotacor.db` is being downloaded and displays its exact destination path. The
same synchronisation function is used by `main.py`, where progress and the
database destination are printed to the terminal.

The complete public folder is downloaded with `gdown` to a temporary staging
directory. Adamastus checks that all six expected files are present, validates
the CSV headers and SQLite database, then compares the downloaded files with
the local copies. Only changed files replace the local versions. The local
cache is stored in `data/` by default. Set `ADAMASTUS_DATA_DIR` to use another
directory, for example `~/Adamastus_data`.

The folder download is synchronous. The dashboard reports when the folder is
being downloaded, then shows file-by-file validation progress. Streamlit
Community Cloud has ephemeral storage and may therefore download the files
again after a restart. Anyone with the folder link can access these files; do
not store private information in this folder.
