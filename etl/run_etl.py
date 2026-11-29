"""Auditable ETL pipeline for BankingDW (inbox -> stage -> DW -> archive)."""

from __future__ import annotations

import csv
import json
import re
import shutil
from datetime import datetime
from pathlib import Path
import pyodbc

from etl.config import get_connection
from etl.generate_data import INBOX_DIR, ROOT_DIR

ARCHIVE_DIR = ROOT_DIR / "data" / "archive"
IBAN_RE = re.compile(r"^PT50[0-9]{21}$")
TAX_ID_RE = re.compile(r"^[0-9]{9}$")


def _read_csv(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _start_batch(cur: pyodbc.Cursor, batch_name: str, source_file: str) -> int:
    """Create a RUNNING batch entry and return its generated BatchID."""
    cur.execute(
        """
        INSERT INTO audit.ETL_Batch_Log (BatchName, SourceFile, Status)
        OUTPUT INSERTED.BatchID
        VALUES (?, ?, N'RUNNING');
        """,
        batch_name,
        source_file,
    )
    return int(cur.fetchone()[0])


def _log_errors(cur: pyodbc.Cursor, batch_id: int, errors: list[tuple[str, str, str, str, dict]]) -> None:
    """Persist rejected records to audit.ETL_Error_Rows."""
    if not errors:
        return
    cur.executemany(
        """
        INSERT INTO audit.ETL_Error_Rows
            (BatchID, TableName, RecordIdentifier, ErrorRule, ErrorDetail, RawPayLoad)
        VALUES (?, ?, ?, ?, ?, ?);
        """,
        [
            (batch_id, tbl, rec_id, rule, detail, json.dumps(payload, ensure_ascii=False))
            for tbl, rec_id, rule, detail, payload in errors
        ],
    )


def _archive_files(files: list[Path], batch_id: int) -> Path:
    """Move processed CSVs from data/inbox/ to data/archive/<timestamp>_batch_<id>/."""
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    dest_dir = ARCHIVE_DIR / f"{stamp}_batch_{batch_id}"
    dest_dir.mkdir(parents=True, exist_ok=True)
    for f in files:
        if f.exists():
            shutil.move(str(f), str(dest_dir / f.name))
    return dest_dir


def run_pipeline() -> None:
    cust_path = INBOX_DIR / "customers.csv"
    acc_path = INBOX_DIR / "accounts.csv"
    tx_path = INBOX_DIR / "transactions.csv"

    present_files = [p for p in (cust_path, acc_path, tx_path) if p.exists()]
    if not present_files:
        print(f"No CSV files found in {INBOX_DIR}. Nothing to process.")
        return

    raw_customers = _read_csv(cust_path)
    raw_accounts = _read_csv(acc_path)
    raw_txs = _read_csv(tx_path)
    total_extracted = len(raw_customers) + len(raw_accounts) + len(raw_txs)

    with get_connection() as conn:
        cur = conn.cursor()
        cur.fast_executemany = True

        batch_id = _start_batch(cur, "Daily_Banking_DW_Load", str(INBOX_DIR))
        conn.commit()

        try:
            errors: list[tuple[str, str, str, str, dict]] = []

            # Fetch existing DW business keys so incremental drops can reference prior loads
            cur.execute("SELECT CustomerID FROM dw.Dim_Customer WHERE IsCurrent = 1;")
            existing_cust_ids = {row[0] for row in cur.fetchall()}

            cur.execute("SELECT AccountID FROM dw.Dim_Account;")
            existing_acc_ids = {row[0] for row in cur.fetchall()}

            # 1. Validate Customers (9-digit Portuguese TaxID)
            valid_customers = []
            valid_cust_ids = set(existing_cust_ids)
            for r in raw_customers:
                if not TAX_ID_RE.match(r["TaxID"]):
                    errors.append((
                        "stg.Customers", r["CustomerID"], "INVALID_TAX_ID",
                        f"TaxID '{r['TaxID']}' must be 9 digits.", r
                    ))
                    continue
                valid_customers.append(r)
                valid_cust_ids.add(r["CustomerID"])

            # 2. Validate Accounts (PT50 IBAN + existing CustomerID)
            valid_accounts = []
            valid_acc_ids = set(existing_acc_ids)
            for r in raw_accounts:
                if not IBAN_RE.match(r["IBAN"]):
                    errors.append((
                        "stg.Accounts", r["AccountID"], "INVALID_IBAN",
                        f"IBAN '{r['IBAN']}' failed PT50 format validation.", r
                    ))
                    continue
                if r["CustomerID"] not in valid_cust_ids:
                    errors.append((
                        "stg.Accounts", r["AccountID"], "ORPHAN_CUSTOMER",
                        f"CustomerID '{r['CustomerID']}' not found in valid customers.", r
                    ))
                    continue
                valid_accounts.append(r)
                valid_acc_ids.add(r["AccountID"])

            # 3. Validate Transactions (no duplicates, positive amount, valid AccountID)
            valid_txs = []
            seen_tx_ids = set()
            min_dt = None
            max_dt = None
            for r in raw_txs:
                tx_id = r["TransactionID"]
                if tx_id in seen_tx_ids:
                    errors.append((
                        "stg.Transactions", tx_id, "DUPLICATE_TRANSACTION_ID",
                        "Duplicate TransactionID in source extract.", r
                    ))
                    continue
                seen_tx_ids.add(tx_id)

                amt = float(r["Amount"])
                fee = float(r["FeeAmount"])
                if amt <= 0 or fee < 0:
                    errors.append((
                        "stg.Transactions", tx_id, "INVALID_AMOUNT",
                        f"Amount ({amt}) must be > 0 and FeeAmount ({fee}) >= 0.", r
                    ))
                    continue

                if r["AccountID"] not in valid_acc_ids:
                    errors.append((
                        "stg.Transactions", tx_id, "ORPHAN_ACCOUNT",
                        f"AccountID '{r['AccountID']}' not found in valid accounts.", r
                    ))
                    continue

                tx_dt = datetime.strptime(r["TransactionTimestamp"], "%Y-%m-%d %H:%M:%S")
                min_dt = tx_dt.date() if min_dt is None else min(min_dt, tx_dt.date())
                max_dt = tx_dt.date() if max_dt is None else max(max_dt, tx_dt.date())
                valid_txs.append(r)

            # Log Python-level DQ errors
            _log_errors(cur, batch_id, errors)

            # 4. Truncate & Load Staging tables
            cur.execute("TRUNCATE TABLE stg.Customers;")
            cur.execute("TRUNCATE TABLE stg.Accounts;")
            cur.execute("TRUNCATE TABLE stg.Transactions;")

            if valid_customers:
                cur.executemany(
                    """
                    INSERT INTO stg.Customers
                        (CustomerID, FullName, TaxID, Segment, RiskTier, City, District, UpdatedDate, BatchID)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    [
                        (
                            r["CustomerID"], r["FullName"], r["TaxID"], r["Segment"],
                            r["RiskTier"], r["City"], r["District"], r["UpdatedDate"], batch_id
                        )
                        for r in valid_customers
                    ],
                )
            if valid_accounts:
                cur.executemany(
                    """
                    INSERT INTO stg.Accounts
                        (AccountID, IBAN, CustomerID, AccountType, Currency, BranchCode, Status, OpenedDate, BatchID)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    [
                        (
                            r["AccountID"], r["IBAN"], r["CustomerID"], r["AccountType"],
                            r["Currency"], r["BranchCode"], r["Status"], r["OpenedDate"], batch_id
                        )
                        for r in valid_accounts
                    ],
                )
            if valid_txs:
                cur.executemany(
                    """
                    INSERT INTO stg.Transactions
                        (TransactionID, AccountID, OperationCode, Channel, Amount, FeeAmount, TransactionTimestamp, Status, BatchID)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    [
                        (
                            r["TransactionID"], r["AccountID"], r["OperationCode"], r["Channel"],
                            r["Amount"], r["FeeAmount"], r["TransactionTimestamp"], r["Status"], batch_id
                        )
                        for r in valid_txs
                    ],
                )

            # 5. Execute DW Stored Procedures
            if min_dt and max_dt:
                cur.execute("EXEC dw.sp_Load_Dim_Date ?, ?;", min_dt.isoformat(), max_dt.isoformat())
            cur.execute("EXEC dw.sp_Load_Dim_Customer_SCD2;")
            cur.execute("EXEC dw.sp_Load_Dim_Account;")

            cur.execute(
                """
                DECLARE @Inserted INT;
                EXEC dw.sp_Load_Fact_Transactions @BatchID = ?, @RowsInserted = @Inserted OUTPUT;
                SELECT @Inserted;
                """,
                batch_id,
            )
            rows_loaded_dw = int(cur.fetchone()[0])

            cur.execute("EXEC dw.sp_Load_Fact_DailyBalance;")

            # Count all rejected rows for this batch (Python + SQL FK errors)
            cur.execute("SELECT COUNT(*) FROM audit.ETL_Error_Rows WHERE BatchID = ?;", batch_id)
            total_rejected = int(cur.fetchone()[0])
            total_valid = len(valid_customers) + len(valid_accounts) + len(valid_txs)

            # 6. Post-load Data Quality assertions
            cur.execute(
                """
                INSERT INTO audit.DQ_Rule_Results (BatchID, CheckName, TableName, Passed, FailedRowCount)
                VALUES
                    (?, N'No_NonPositive_Amounts', N'dw.Fact_Transactions',
                     CASE WHEN EXISTS (SELECT 1 FROM dw.Fact_Transactions WHERE Amount <= 0) THEN 0 ELSE 1 END,
                     (SELECT COUNT(*) FROM dw.Fact_Transactions WHERE Amount <= 0)),
                    (?, N'Single_Current_Row_Per_Customer', N'dw.Dim_Customer',
                     CASE WHEN EXISTS (
                        SELECT CustomerID FROM dw.Dim_Customer WHERE IsCurrent = 1 GROUP BY CustomerID HAVING COUNT(*) > 1
                     ) THEN 0 ELSE 1 END,
                     (SELECT COUNT(*) FROM (
                        SELECT CustomerID FROM dw.Dim_Customer WHERE IsCurrent = 1 GROUP BY CustomerID HAVING COUNT(*) > 1
                     ) dup));
                """,
                batch_id,
                batch_id,
            )

            # 7. Finalize batch log
            final_status = "SUCCESS_WITH_WARNINGS" if total_rejected > 0 else "SUCCESS"
            cur.execute(
                """
                UPDATE audit.ETL_Batch_Log
                   SET EndedAt = SYSUTCDATETIME(),
                       Status = ?,
                       RowsExtracted = ?,
                       RowsValid = ?,
                       RowsRejected = ?,
                       RowsLoadedDW = ?
                 WHERE BatchID = ?;
                """,
                final_status,
                total_extracted,
                total_valid,
                total_rejected,
                rows_loaded_dw,
                batch_id,
            )
            conn.commit()

            archived_to = _archive_files(present_files, batch_id)
            print(
                f"Batch #{batch_id} finished: Status={final_status} | "
                f"Extracted={total_extracted}, Valid={total_valid}, "
                f"Rejected={total_rejected}, LoadedDW={rows_loaded_dw} | "
                f"Archived to {archived_to}"
            )

        except Exception as exc:
            conn.rollback()
            cur.execute(
                """
                UPDATE audit.ETL_Batch_Log
                   SET EndedAt = SYSUTCDATETIME(),
                       Status = N'FAILED',
                       ErrorMessage = ?
                 WHERE BatchID = ?;
                """,
                str(exc)[:4000],
                batch_id,
            )
            conn.commit()
            raise


if __name__ == "__main__":
    run_pipeline()
