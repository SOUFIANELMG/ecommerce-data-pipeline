# E-commerce sales pipeline

This project turns five synthetic CSV files into a PostgreSQL sales warehouse and a Power BI report. It answers two related questions. How much did customers buy, and which customer and product attributes were valid when each sale happened?

**Python 3.12 · PostgreSQL 16 · Docker Compose · Apache Airflow 3.1.5 · Power BI**

| Orders | Order lines | Units sold | Gross revenue | Average order value |
|---:|---:|---:|---:|---:|
| 1,000 | 2,500 | 6,293 | 6,954,543.05 | 6,954.54 |

These figures describe the demonstration dataset. The revenue check includes all order statuses and calculates gross line value as quantity × unit price. Regenerating the data may change the totals.

![Power BI report showing monthly revenue, leading products by units sold and revenue by category](Docs/screenshots/ecommerce_dashboard.png)

[Power BI workbook](dashboard/Ecommerce_Sales_Dashboard.pbix) · [Data model](Docs/data_model.md) · [Run locally](#run-locally) · [Airflow setup](#airflow-setup)

## How the data moves

```mermaid
flowchart TD
    CSV["Five CSV files"] --> Load["load_data.py"]
    Load --> Source["PostgreSQL · public"]
    Source --> Full["Initial warehouse load"]
    Source --> Inc["Incremental ETL"]
    Full --> DW["PostgreSQL · analytics"]
    Inc --> DW
    DW --> Views["SQL views"]
    Views --> BI["Power BI"]
    DW -. "One-time database copy" .-> Test["Isolated test database"]
    Worker["Airflow worker"] --> Test
```

The main database contains both schemas. The Airflow integration test runs the incremental script against a separate copy containing both schemas. Changes made in that copy stay there. Point Power BI at the database you intend to report on.

### Warehouse design

One row in `analytics.fact_sales` represents one product within one order. The pair `(order_id, product_id)` identifies the line. Counting distinct orders avoids counting multi-product orders more than once.

```mermaid
erDiagram
    dim_customer ||--o{ fact_sales : customer_key
    dim_product ||--o{ fact_sales : product_key
    dim_date ||--o{ fact_sales : date_key
    fact_sales {
        int order_id PK
        int product_id PK
        int customer_key FK
        int product_key FK
        int date_key FK
        int quantity
        decimal unit_price
        decimal revenue
    }
```

[The incremental job](src/incremental_etl.py) reads the last successful watermark and captures a database timestamp for the batch. It selects changes in `(previous_watermark, batch_end]`. Product changes include category updates. Sales changes include updates to either the order or the order item.

- **History.** Customer name or city changes and product name or category changes create new dimension versions. The old version closes at the new version’s start time. A sale resolves to the version valid on its order date.
- **Replay.** Unchanged tracked attributes create no new version. Sales use an upsert on the order and product IDs. Reprocessing the same line updates the existing fact.
- **Recovery.** Dimension changes, facts and the watermark commit together. An exception inside that transaction rolls back all three. Airflow quality checks run after the commit, so a failed check requires investigation before rerunning it.

For example, when a customer moved from Casablanca to Marrakech, the warehouse retained the Casablanca version for earlier sales. Replaying the same change extracted one customer and created zero additional versions. A dashboard filter on **current city** answers a different question from a breakdown by city at purchase time.

## Run locally

Run PowerShell from the repository root. The initial load below assumes an empty local PostgreSQL 16 database and PostgreSQL command-line tools on PATH. Docker Desktop with Compose v2 is required for the container and Airflow sections. Power BI Desktop is optional.

| Client | Host | Port | Database |
|---|---|---:|---|
| Windows source loader | localhost | 5432 | ecommerce_pipeline_db |
| Windows client accessing Docker | 127.0.0.1 | 5433 | ecommerce_pipeline_db or ecommerce_airflow_test |
| ETL container or Airflow worker | postgres_db | 5432 | Selected by Compose or the Airflow connection |

### 1. Prepare Python and PostgreSQL

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

Set `PG_PASSWORD` privately in the root `.env`. Docker uses it to initialize the application database on the first startup. Changing the file later does not reset a password in an existing volume. Keep both real environment files out of Git.

For a fresh local installation, create the database once. Skip creation if it already exists. Check the target database before running any setup or full-load scripts.

```powershell
createdb -h localhost -p 5432 -U postgres ecommerce_pipeline_db
```

Review the numbered scripts in [Sql](Sql/). The following setup sequence assumes scripts 01–05 define the source, indexes, warehouse, change tracking and watermark. Run it only on a fresh database.

```powershell
function Invoke-ProjectSql([string]$File) {
    psql -h localhost -p 5432 -U postgres -d ecommerce_pipeline_db -v ON_ERROR_STOP=1 -f $File
    if ($LASTEXITCODE -ne 0) { throw "SQL failed in $File" }
}
Get-ChildItem .\Sql\0[1-5]_*.sql | Sort-Object Name | ForEach-Object {
    Invoke-ProjectSql $_.FullName
}
```

### 2. Load the sample and build the warehouse

Keep the five files in [data](data/) together. The loader reads customers, categories, products, orders and order items. It prompts for the **local** PostgreSQL password and explicitly connects to localhost on port 5432. Changing `DB_PORT` in the environment does not redirect this loader.

Verify the connection settings in `src/etl_pipeline.py` point to the same local database before running the initial warehouse load. Stop if any command fails.

```powershell
.\.venv\Scripts\python.exe src/load_data.py
.\.venv\Scripts\python.exe src/etl_pipeline.py
Invoke-ProjectSql .\Sql\10_analytics_views.sql
```

Scripts 06–09 contain analytical queries. For subsequent local batches, configure `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER` and `PG_PASSWORD` for the local target. Shell environment values take precedence over the root dotenv file in the incremental script.

```powershell
.\.venv\Scripts\python.exe src/incremental_etl.py
```

Windows Task Scheduler can also launch [run_incremental_etl.bat](run_incremental_etl.bat). It uses the virtual environment beside the batch file and returns the Python exit code. Avoid overlapping writers to the same database.

### 3. Start Docker and transfer the initialized database

Keep the repository directory name `ecommerce-data-pipeline` so the default Compose network matches the external network in Airflow. If you use a different project name, update the external network name accordingly.

```powershell
docker compose up -d --wait postgres_db
docker compose build python_etl
docker compose ps
```

**Only restore into a new, empty Docker database.** Skip this block if the container already holds the initialized warehouse. Use matching PostgreSQL 16 tools for this example. The archive stays in the ignored backups directory.

```powershell
New-Item -ItemType Directory -Force backups | Out-Null
$archive = "ecommerce-$([guid]::NewGuid()).dump"
pg_dump -h localhost -p 5432 -U postgres -Fc -f "backups/$archive" ecommerce_pipeline_db
if ($LASTEXITCODE -ne 0) { throw "Local backup failed" }
docker compose cp "backups/$archive" "postgres_db:/tmp/$archive"
if ($LASTEXITCODE -ne 0) { throw "Archive transfer failed" }
docker compose exec postgres_db pg_restore -U postgres -d ecommerce_pipeline_db --no-owner --no-acl --exit-on-error --single-transaction "/tmp/$archive"
if ($LASTEXITCODE -ne 0) { throw "Restore failed" }
docker compose exec postgres_db rm "/tmp/$archive"
```

Run the incremental container and inspect the resulting watermark.

```powershell
docker compose run --rm python_etl
docker compose exec postgres_db psql -U postgres -d ecommerce_pipeline_db -c "SELECT last_successful_at FROM analytics.etl_watermark WHERE pipeline_name = 'ecommerce_incremental'"
```

The root Compose project persists PostgreSQL data in `pgdata` and writes ETL logs to `logs/incremental_etl.log`.

## Airflow setup

### 1. Create the test database once

Disconnect other clients from the template database and stop concurrent jobs before cloning. Run from the project root. If the test database already exists, inspect it and reuse it when appropriate.

```powershell
docker compose exec postgres_db psql -U postgres -d postgres -c "CREATE DATABASE ecommerce_airflow_test WITH TEMPLATE ecommerce_pipeline_db"
docker compose exec postgres_db psql -U postgres -d ecommerce_airflow_test -c "SELECT COUNT(*) FROM public.orders"
```

The copy is a snapshot. Later changes to the main database do not automatically appear in the test database.

### 2. Build and start Airflow

This Compose stack is for local development. Before first use, bind the API service to `127.0.0.1:8080:8080` in [Airflow Compose](airflow/docker-compose.yaml). Set a unique `_AIRFLOW_WWW_USER_PASSWORD` in `airflow/.env` before initialization. The supplied Compose configuration leaves the Fernet key empty. Configure a persistent private Fernet key before storing sensitive connections. Keep the key outside Git and follow the Airflow migration procedure for existing installations.

```powershell
Set-Location airflow
if (!(Test-Path .env)) { Copy-Item .env.example .env }
# Edit airflow/.env before continuing. On Docker Desktop use AIRFLOW_UID=50000.
docker compose build airflow-worker
docker compose up airflow-init
# Continue after initialization exits successfully.
docker compose up -d
docker compose ps
docker compose exec airflow-worker python -c "import psycopg, dotenv"
docker compose exec airflow-worker ls /opt/ecommerce/src
```

The custom Airflow image adds Psycopg 3 and python-dotenv. The Celery worker joins both the internal Airflow network and `ecommerce-data-pipeline_default`. It reads the mounted project scripts at `/opt/ecommerce/src`. Airflow's own metadata database is separate from the sales databases.

### 3. Configure connections and run the checks

Open [Airflow](http://localhost:8080) and use **Admin → Connections**. Both entries use type **Postgres**, host `postgres_db`, port `5432`, login `postgres` and the application database password configured for Docker.

| Connection ID | Database | Purpose |
|---|---|---|
| `ecommerce_postgres` | `ecommerce_pipeline_db` | Read source counts |
| `ecommerce_postgres_test` | `ecommerce_airflow_test` | Run and validate incremental ETL on the copy |

Trigger [ecommerce_second_dag](airflow/dags/ecommerce_second_dag.py) manually. It verifies the host, port, test database and credentials before launching the script. Keep source tables stable during reconciliation.

```mermaid
flowchart TD
    A["check_source"] --> B["run_incremental_etl"]
    B --> C["check_fact_sales"]
    B --> D["check_scd2"]
    B --> E["check_revenue"]
```

| Task | Acceptance condition |
|---|---|
| check_source | The test database contains orders, order items and a non-null watermark. |
| run_incremental_etl | The Python subprocess exits successfully. |
| check_fact_sales | Facts are nonempty and have no duplicate, missing or extra order-product keys. |
| check_scd2 | Every source customer and product has exactly one current version. |
| check_revenue | Source and warehouse revenue totals match exactly. |

### Other DAGs

| DAG | Demonstration |
|---|---|
| [ecommerce_first_dag](airflow/dags/ecommerce_first_dag.py) | Two parallel counts pass small results through XCom to a validation task. |
| [ecommerce_third_dag](airflow/dags/ecommerce_third_dag.py) | A file sensor waits for a CSV. Branching selects the data or empty path. A failure callback records local alerts. |
| [ecommerce_fourth_dag](airflow/dags/ecommerce_fourth_dag.py) | Daily UTC intervals and historical backfills. It prints the selected dates without changing sales data. |

For the sensor demo, create `airflow/dags/orders.csv` with the following sample. Use the header alone to exercise the empty branch. This file is separate from the source dataset in `data/orders.csv`.

```csv
order_id,amount
1,150
2,300
```

For a backfill, select **Trigger → Backfill** on the fourth DAG. Choose three missing daily intervals after the DAG start date and inspect the task logs. The interval start identifies the day being processed. The incremental ETL uses a live database watermark, so backfilling the demo does not reconstruct past database states.

### Verify and stop

Run this query in the target database after a load. A second run with unchanged inputs should preserve fact counts and revenue even as the watermark advances.

```sql
SELECT current_database() AS database_name,
       COUNT(DISTINCT order_id) AS orders,
       COUNT(*) AS order_lines,
       SUM(quantity) AS units,
       SUM(revenue) AS revenue
FROM analytics.fact_sales;
```

To stop both stacks from the Airflow directory while retaining the volumes, run the following commands.

```powershell
docker compose stop
Set-Location ..
docker compose stop
```

## Scope and next steps

The timestamp-based extractor reads current source rows. Hard deletes and intermediate changes between polls require additional capture logic. Future work includes a clean-database integration test, configurable connection settings for the initial loader and a dedicated replay mode that accepts explicit historical bounds.
