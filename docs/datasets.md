# Datasets: combine, upload, prepare for ML

Connected databases are never written to. A **dataset** is built in a database that SynapseIQ manages (`SYNAPSEIQ_DERIVED_URL`; `make app` uses `synapseiq_derived` on the local Postgres). Each dataset lives in its own schema `ds_<name>` and is registered as a new workspace owned by its creator. The 2nd Brain Labs Synapse CLI builds its MCP server, so the dataset can be queried in the chat and from Claude or Cursor straight away.

## How it works

1. **Ask** in the chat (or on the Datasets page), for example: *“Combine customer from Chinook with the total invoice amount per customer and the 2024 population from World Bank by country, called Customer 360”*. See `agent/dataset_planner.py`.
2. **Plan.** The free-tier model fills in a JSON spec. Without keys, a keyword fallback joins tables on a shared `*_id` or same-named column. A spec names:
   - the inputs: workspace, table, columns, filters, aggregates;
   - how they combine: joins on keys, or a union with a column mapping;
   - the primary key: a new surrogate key, or a natural key that is checked for uniqueness.
3. **Validate.** `backend/datasets.py` `validate` checks:
   - the caller owns every input workspace;
   - every table and column exists;
   - no column is personal (the workspace's withheld list plus name rules: email, phone, fax, names, addresses, postal codes, birth dates…);
   - filters and aggregates use a fixed vocabulary.

   Nobody, model or person, writes SQL: the server composes it with quoted identifiers and bound values.
4. **Preview.** Inputs are staged into temp tables (first 50,000 rows each), the result is counted, and join match rates are reported (for example *44 of 59 customers matched a country*). Then everything is rolled back.
5. **Create** (after a click):
   - each input is read in a READ ONLY transaction with a timeout, and streamed into staging with COPY;
   - the dataset is built with `CREATE TABLE … AS`, then given its primary key;
   - staging is dropped, read access is granted to a read-only login, and the lineage (spec, row counts, join stats) is stored;
   - the dataset is registered as a workspace, and Synapse builds its server.
6. **Prepare for ML.** The tool profiles every column, then proposes a recipe, one reason per column:
   - drop: keys, near-unique IDs, constant columns, columns over 60% empty, free text;
   - numbers: fill with the median, flag missing values, cap at the 1st–99th percentile, z-score;
   - yes/no columns become 1/0;
   - dates become year, month and day of week;
   - categories become one-hot columns for the top 15, plus "other" and "unknown".

   It also de-duplicates rows, drops rows with no target, and adds a hash-based train/test split. Applying it writes `<table>_ml` and stores the fitted recipe. Synapse rebuilds the server with `--discover`, and the recipe downloads as pandas code (`python_recipe`).
7. **CSV.** Upload a CSV (types inferred, columns renamed to plain names, primary key added). Download any table you own as CSV, without personal columns and with spreadsheet-formula cells neutralised.

API (signed-in person, owner of the inputs):

| Endpoint | What it does |
|---|---|
| `GET /v1/datasets` | Your datasets, plus the tables you can combine |
| `POST /v1/datasets/preview` with `{spec}` | Check a spec and preview the result |
| `POST /v1/datasets` with `{spec}` | Create the dataset |
| `POST /v1/datasets/csv` with `{name, csv, key?}` | Create a dataset from a CSV |
| `DELETE /v1/datasets/{ws}` | Delete a dataset |
| `GET /v1/workspaces/{ws}/csv?table=` | Download a table as CSV |
| `GET` and `POST /v1/workspaces/{ws}/prepare` | Profile and recipe; apply the recipe |
| `GET /v1/workspaces/{ws}/recipe?table=` | The fitted recipe as pandas code |

Tests:
- `tests/backend/test_datasets.py`: validation, the recipe, and a combine, prepare and CSV run against real Postgres.
- `tests/experience/test_dataset_planner.py` and `commands.test.mjs`.
- Real-world checks rw-15 to rw-17 in `automation/real_world_demo.cjs`.
- `make datasets-check` (`tests/experience/datasets_journey.cjs`): 32 browser checks on Chinook, World Bank and the Palmer Penguins CSV. Every number is compared with SQL on the source or with pandas, and the downloaded pandas recipe is re-run to reproduce the ML table. Set `PANDAS_PYTHON` to an interpreter that has pandas.

## Limits, on purpose

- Up to 5 inputs and 200 columns per dataset, and 200,000 rows per input (`SYNAPSEIQ_DATASET_MAX_ROWS`). Aggregate or filter larger tables first.
- Only owners of every input can combine them, so copied rows never exceed what the creator could already read. An analyst with row scope can't copy data out.
- ML preparation runs on datasets, never on connected databases. To prepare a table, copy it into a dataset first (a one-input "combine").
- Fuzzy keys (for example "USA" against "United States") are reported, not guessed.

## Ideas, by audience

**Analysts**
- Matching help for keys that don't line up: suggest mappings ("USA" to "United States") and save them as a small reviewed lookup table.
- Scheduled refresh: re-run a dataset's spec nightly, with a diff of row counts and match rates in the digest.
- Derived columns from a fixed formula vocabulary (ratio, difference, date difference, bucket), such as revenue per capita.
- Dataset versions: keep the last N builds, compare them, and roll back.
- A data-quality score per dataset: missing values, duplicates, match rate, freshness.

**Developers and data scientists**
- An MCP tool `create_dataset(spec)` exposed through the Synapse server, approval-gated, so agents can build datasets.
- Parquet export, and a signed download URL for notebooks.
- Recipe export for scikit-learn (`ColumnTransformer`), as well as pandas.
- Webhooks when a dataset is rebuilt or prepared.
- Training (next step): a baseline model per prepared table (linear or logistic regression, then gradient boosting) behind an approval, registered in the existing model registry with drift checks.

**Governance**
- Lineage graph on the Knowledge page: source tables, then the dataset, then `_ml`.
- Share a dataset by invitation, like a database. Its personal-data rules carry over from its sources.
- Retention: datasets older than N days without use are flagged for deletion.
