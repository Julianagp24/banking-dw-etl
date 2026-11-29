<div align="center">

# Banking Data Warehouse & Auditable ETL

**End-to-end Banking Data Warehouse in SQL Server (T-SQL) with Python ETL orchestration, Data Quality incident tracking, and Power BI dashboards.**

![SQL Server](https://img.shields.io/badge/SQL%20Server-T--SQL-CC2927?style=flat&logo=microsoftsqlserver&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.15-3776AB?style=flat&logo=python&logoColor=white)
![Power BI](https://img.shields.io/badge/Power%20BI-Desktop-F2C811?style=flat&logo=powerbi&logoColor=black)
![License](https://img.shields.io/badge/license-MIT-green.svg?style=flat)

</div>

---

## Dashboard Preview

### Banking Overview
![Power BI Banking Overview](assets/powerbi_banking_overview.png)

### ETL & Data Quality Monitor
![Power BI ETL Monitor](assets/powerbi_etl_monitor.png)

---

## Key Features

- **Layered Data Warehouse Architecture (`stg`, `dw`, `audit`):** Separates raw daily landing (`stg`), analytical Star Schema (`dw`), and operational observability (`audit`).
- **Kimball Star Schema (`dw`):**
  - **Dimensions:** `Dim_Date`, `Dim_Customer` (with **SCD Type 2** history tracking `Segment`, `RiskTier`, `City`, `District`), `Dim_Account` (SCD Type 1 via `MERGE`), and `Dim_OperationType`.
  - **Facts:** `Fact_Transactions` (transaction grain) and `Fact_DailyBalance` (daily account aggregation with cumulative `ClosingBalance` via SQL Window Functions).
- **Auditable ETL & Incident Tracking (`audit`):**
  - `ETL_Batch_Log` records batch timestamps, status (`RUNNING`, `SUCCESS`, `SUCCESS_WITH_WARNINGS`, `FAILED`), and row counts (`RowsExtracted`, `RowsValid`, `RowsRejected`, `RowsLoadedDW`).
  - `ETL_Error_Rows` quarantines rejected records (`INVALID_TAX_ID`, `INVALID_IBAN`, `ORPHAN_CUSTOMER`, `INVALID_AMOUNT`, `ORPHAN_ACCOUNT`, `DUPLICATE_TRANSACTION_ID`, `FK_RESOLUTION_FAILED`) with `RawPayLoad` and `ResolutionStatus` instead of breaking the pipeline.
  - `DQ_Rule_Results` stores automated post-load data quality checks.
- **Incremental Inbox → Archive Pipeline:** Processes daily CSV drops from `data/inbox/` (supporting partial drops such as `transactions.csv` alone), validates against existing DW keys, and archives processed files to `data/archive/<timestamp>_batch_<id>/` to prevent duplicate loads.
- **Power BI Reporting:** Two-page interactive dashboard covering cash flow KPIs (`Total Inflows`, `Total Outflows`, `Net Cash Flow`, `Total Fees`), channel/segment breakdowns, and ETL incident monitoring.

---

## Project Architecture

```text
banking-dw-etl/
├── README.md
├── LICENSE
├── requirements.txt
├── .gitignore
│
├── assets/
│   ├── powerbi_banking_overview.png      # Banking KPIs & cash flow page
│   └── powerbi_etl_monitor.png           # ETL batch health & incident tracking page
│
├── etl/
│   ├── config.py                         # SQL Server pyodbc connection configuration
│   ├── generate_data.py                  # Synthetic Portuguese banking CSV generator + DQ anomalies
│   └── run_etl.py                        # Auditable ETL runner (validate -> stage -> DW procs -> DQ checks)
│
├── powerbi/
│   └── BankingDW_Dashboard.pbix          # Power BI Desktop report connected to BankingDW views
│
└── sql/
    ├── 01_setup_schemas.sql              # BankingDW database and schemas (stg, dw, audit)
    ├── 02_audit_tables.sql               # ETL_Batch_Log, ETL_Error_Rows, DQ_Rule_Results
    ├── 03_staging_tables.sql             # stg.Customers, stg.Accounts, stg.Transactions
    ├── 04_dw_star_schema.sql             # Star Schema tables + Dim_OperationType seed data
    ├── 05_stored_procedures_etl.sql      # Incremental load procedures, SCD Type 2, MERGE & Window Functions
    ├── 06_analytics_and_dq_views.sql     # Consumption views for Power BI
    └── 07_verification_queries.sql       # Quick validation queries for SSMS
```

---

## Getting Started

### Prerequisites
- **SQL Server** (tested with `(localdb)\MSSQLLocalDB` and **SSMS 22**)
- **ODBC Driver 18 for SQL Server**
- **Python 3.10+** (`pyodbc`)
- **Power BI Desktop** (to open `powerbi/BankingDW_Dashboard.pbix`)

### 1. Initialize the Database (SSMS)
Execute the scripts in `sql/` in numerical order:
1. `sql/01_setup_schemas.sql`
2. `sql/02_audit_tables.sql`
3. `sql/03_staging_tables.sql`
4. `sql/04_dw_star_schema.sql`
5. `sql/05_stored_procedures_etl.sql`
6. `sql/06_analytics_and_dq_views.sql`

### 2. Set Up Python Environment & Run the ETL
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# Generate Day 1 synthetic banking CSVs into data/inbox/ (includes intentional DQ incidents)
python -m etl.generate_data

# Execute the auditable ETL pipeline (inbox -> stage -> DW -> archive)
python -m etl.run_etl

# Optional: simulate Day 2 incremental drop (SCD Type 2 customer updates + new transactions)
python -m etl.generate_data --day2
python -m etl.run_etl
```

### 3. Verify & Open Power BI
- Run `sql/07_verification_queries.sql` in SSMS to inspect batch logs, open incidents, and monthly KPIs.
- Open `powerbi/BankingDW_Dashboard.pbix` in Power BI Desktop and click **Refresh** against `(localdb)\MSSQLLocalDB` (`BankingDW`).

---

## Daily Operations Workflow

1. **Drop daily extracts** (`transactions.csv`, and optionally `customers.csv` / `accounts.csv`) into `data/inbox/`.
2. **Run the ETL** (`python -m etl.run_etl`, or schedule it daily via Windows Task Scheduler) — valid records load into `BankingDW`, anomalies are quarantined in `audit.ETL_Error_Rows`, and processed CSVs are moved to `data/archive/`.
3. **Monitor & Refresh** — refresh `powerbi/BankingDW_Dashboard.pbix` to review updated banking KPIs and investigate any `OPEN` incidents on the **ETL & Data Quality Monitor** page.

---

## Future Roadmap

- **Automated Testing (`pytest`):** Unit and integration tests covering data quality validation rules (`TaxID`, `IBAN`, duplicates, negative amounts) and SCD Type 2 history transitions.
- **Alerting & File Logging:** Rotating execution logs (`logs/etl_YYYYMMDD.log`) with automated webhook/email alerts when a batch fails or exceeds a rejection threshold.
- **Incident Resolution Workflow:** Stored procedure (`audit.sp_Update_Incident_Status`) to transition quarantined rows (`OPEN` → `INVESTIGATING` → `RESOLVED`) and support targeted reprocessing.
- **Scheduling & Portability:** Windows Task Scheduler setup for unattended daily runs, plus `docker-compose.yml` and `.env.example` for cross-platform SQL Server deployment.

---

## License
This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.
