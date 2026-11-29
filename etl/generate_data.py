"""Generate realistic Portuguese banking CSV datasets with intentional DQ incidents."""

from __future__ import annotations

import argparse
import csv
import random
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
INBOX_DIR = ROOT_DIR / "data" / "inbox"

FIRST_NAMES = [
    "Ana", "Beatriz", "Bruno", "Carolina", "Diogo", "Duarte", "Filipa", "Francisco",
    "Gonçalo", "Inês", "Joana", "João", "Juliana", "Leonor", "Lucas", "Mafalda",
    "Mariana", "Martim", "Miguel", "Nuno", "Pedro", "Rafael", "Rita", "Sofia", "Tiago",
]
LAST_NAMES = [
    "Almeida", "Antunes", "Barbosa", "Cardoso", "Carvalho", "Costa", "Dias",
    "Fernandes", "Ferreira", "Gonçalves", "Lopes", "Martins", "Mendes", "Moreira",
    "Nunes", "Oliveira", "Pereira", "Pinto", "Ribeiro", "Rodrigues", "Santos", "Silva",
]
CITIES = [
    ("Braga", "Braga"),
    ("Barcelos", "Braga"),
    ("Guimarães", "Braga"),
    ("Porto", "Porto"),
    ("Vila Nova de Gaia", "Porto"),
    ("Lisboa", "Lisboa"),
    ("Aveiro", "Aveiro"),
    ("Coimbra", "Coimbra"),
    ("Faro", "Faro"),
]
SEGMENTS = ["Retail", "Affluent", "Private", "SME"]
RISK_TIERS = ["LOW", "MEDIUM", "HIGH"]
ACCOUNT_TYPES = ["Checking", "Savings", "Business"]
BRANCHES = ["BRG01", "BRC01", "OPO01", "OPO02", "LIS01", "AVE01"]

# Must match (OperationCode, Channel) seeded in dw.Dim_OperationType
OPERATIONS = [
    ("SAL_CREDIT", "TRANSFER", 950.0, 3200.0, 0.0),
    ("TRF_IN", "TRANSFER", 50.0, 1800.0, 0.0),
    ("MBW_IN", "MBWAY", 5.0, 250.0, 0.0),
    ("DEP_CASH", "ATM", 40.0, 900.0, 0.0),
    ("TRF_OUT", "TRANSFER", 30.0, 1500.0, 0.50),
    ("MBW_OUT", "MBWAY", 3.0, 200.0, 0.0),
    ("POS_PURCH", "CARD", 4.0, 350.0, 0.0),
    ("ATM_WDL", "ATM", 20.0, 200.0, 0.0),
    ("DD_UTIL", "DIRECT_DEBIT", 18.0, 240.0, 0.25),
]


def _make_iban(idx: int) -> str:
    """Build a valid-format PT50 IBAN (25 chars total)."""
    return f"PT500035{idx:017d}"


def _write_csv(path: Path, rows: list[dict[str, str]]) -> None:
    if not rows:
        return
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def generate_all(seed: int = 42, num_customers: int = 120, num_transactions: int = 3000) -> dict[str, Path]:
    rng = random.Random(seed)
    INBOX_DIR.mkdir(parents=True, exist_ok=True)

    today = date(2026, 11, 25)
    start_date = today - timedelta(days=90)

    # 1. Generate valid customers
    customers = []
    for i in range(1, num_customers + 1):
        city, district = rng.choice(CITIES)
        customers.append({
            "CustomerID": f"CUST{i:04d}",
            "FullName": f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}",
            "TaxID": f"{200000000 + (i * 7919) % 99999999:09d}",
            "Segment": rng.choices(SEGMENTS, weights=[55, 25, 10, 10])[0],
            "RiskTier": rng.choices(RISK_TIERS, weights=[65, 27, 8])[0],
            "City": city,
            "District": district,
            "UpdatedDate": start_date.isoformat(),
        })

    # Inject 1 invalid customer (bad TaxID) to test audit logging
    customers.append({
        "CustomerID": "CUST9901",
        "FullName": "Cliente Sem NIF",
        "TaxID": "INVALID",
        "Segment": "Retail",
        "RiskTier": "LOW",
        "City": "Braga",
        "District": "Braga",
        "UpdatedDate": start_date.isoformat(),
    })

    # 2. Generate valid accounts (1-2 per valid customer)
    accounts = []
    acc_idx = 1
    for cust in customers[:-1]:
        n_acc = 2 if rng.random() < 0.35 else 1
        for _ in range(n_acc):
            accounts.append({
                "AccountID": f"ACC{acc_idx:05d}",
                "IBAN": _make_iban(acc_idx),
                "CustomerID": cust["CustomerID"],
                "AccountType": rng.choice(ACCOUNT_TYPES),
                "Currency": "EUR",
                "BranchCode": rng.choice(BRANCHES),
                "Status": "ACTIVE" if rng.random() < 0.96 else "SUSPENDED",
                "OpenedDate": (start_date - timedelta(days=rng.randint(30, 1200))).isoformat(),
            })
            acc_idx += 1

    # Inject 2 invalid accounts (bad IBAN + unknown CustomerID)
    accounts.append({
        "AccountID": "ACC99001",
        "IBAN": "BAD_IBAN_123",
        "CustomerID": "CUST0001",
        "AccountType": "Checking",
        "Currency": "EUR",
        "BranchCode": "BRG01",
        "Status": "ACTIVE",
        "OpenedDate": start_date.isoformat(),
    })
    accounts.append({
        "AccountID": "ACC99002",
        "IBAN": _make_iban(99002),
        "CustomerID": "CUST_UNKNOWN",
        "AccountType": "Checking",
        "Currency": "EUR",
        "BranchCode": "BRG01",
        "Status": "ACTIVE",
        "OpenedDate": start_date.isoformat(),
    })

    # 3. Generate valid transactions across the 90-day window
    valid_accounts = [a for a in accounts if a["AccountID"].startswith("ACC0")]
    transactions = []
    for t_idx in range(1, num_transactions + 1):
        acc = rng.choice(valid_accounts)
        op_code, channel, min_amt, max_amt, fee = rng.choice(OPERATIONS)
        day_offset = rng.randint(0, 89)
        tx_dt = datetime.combine(
            start_date + timedelta(days=day_offset),
            datetime.min.time(),
        ) + timedelta(seconds=rng.randint(28800, 82800))

        amount = round(rng.uniform(min_amt, max_amt), 2)
        status = rng.choices(["COMPLETED", "FAILED", "REVERSED"], weights=[94, 4, 2])[0]

        transactions.append({
            "TransactionID": f"TXN{t_idx:07d}",
            "AccountID": acc["AccountID"],
            "OperationCode": op_code,
            "Channel": channel,
            "Amount": f"{amount:.2f}",
            "FeeAmount": f"{fee:.2f}",
            "TransactionTimestamp": tx_dt.strftime("%Y-%m-%d %H:%M:%S"),
            "Status": status,
        })

    # Inject 4 realistic data quality incidents
    transactions.append({
        "TransactionID": "TXN9990001",
        "AccountID": valid_accounts[0]["AccountID"],
        "OperationCode": "POS_PURCH",
        "Channel": "CARD",
        "Amount": "-45.90",
        "FeeAmount": "0.00",
        "TransactionTimestamp": f"{today.isoformat()} 11:20:00",
        "Status": "COMPLETED",
    })
    transactions.append({
        "TransactionID": "TXN9990002",
        "AccountID": "ACC_DOES_NOT_EXIST",
        "OperationCode": "TRF_OUT",
        "Channel": "TRANSFER",
        "Amount": "120.00",
        "FeeAmount": "0.50",
        "TransactionTimestamp": f"{today.isoformat()} 12:05:00",
        "Status": "COMPLETED",
    })
    transactions.append({
        "TransactionID": "TXN9990003",
        "AccountID": valid_accounts[1]["AccountID"],
        "OperationCode": "CRYPTO_SWAP",
        "Channel": "APP",
        "Amount": "500.00",
        "FeeAmount": "0.00",
        "TransactionTimestamp": f"{today.isoformat()} 14:30:00",
        "Status": "COMPLETED",
    })
    transactions.append(dict(transactions[0]))

    files = {
        "customers": INBOX_DIR / "customers.csv",
        "accounts": INBOX_DIR / "accounts.csv",
        "transactions": INBOX_DIR / "transactions.csv",
    }
    _write_csv(files["customers"], customers)
    _write_csv(files["accounts"], accounts)
    _write_csv(files["transactions"], transactions)

    print(f"Generated Day 1 CSVs in {INBOX_DIR}: {len(customers)} customers, {len(accounts)} accounts, {len(transactions)} transactions.")
    return files


def generate_day2(seed: int = 99, num_transactions: int = 150) -> dict[str, Path]:
    """Generate an incremental Day 2 drop to exercise SCD Type 2 and incremental loads."""
    rng = random.Random(seed)
    INBOX_DIR.mkdir(parents=True, exist_ok=True)
    day2 = date(2026, 11, 26)

    # 5 existing customers changing Segment/City/RiskTier (triggers SCD Type 2 new version)
    customers = [
        {
            "CustomerID": f"CUST{i:04d}",
            "FullName": f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}",
            "TaxID": f"{200000000 + (i * 7919) % 99999999:09d}",
            "Segment": "Private",
            "RiskTier": "LOW",
            "City": "Lisboa",
            "District": "Lisboa",
            "UpdatedDate": day2.isoformat(),
        }
        for i in range(1, 6)
    ]

    # 150 new Day 2 transactions referencing existing ACC00001..ACC00100
    transactions = []
    for idx in range(3001, 3001 + num_transactions):
        acc_num = rng.randint(1, 100)
        op_code, channel, min_amt, max_amt, fee = rng.choice(OPERATIONS)
        tx_dt = datetime.combine(day2, datetime.min.time()) + timedelta(seconds=rng.randint(28800, 82800))
        amount = round(rng.uniform(min_amt, max_amt), 2)
        status = rng.choices(["COMPLETED", "FAILED"], weights=[96, 4])[0]

        transactions.append({
            "TransactionID": f"TXN{idx:07d}",
            "AccountID": f"ACC{acc_num:05d}",
            "OperationCode": op_code,
            "Channel": channel,
            "Amount": f"{amount:.2f}",
            "FeeAmount": f"{fee:.2f}",
            "TransactionTimestamp": tx_dt.strftime("%Y-%m-%d %H:%M:%S"),
            "Status": status,
        })

    # Inject 1 Day 2 anomaly
    transactions.append({
        "TransactionID": "TXN9990004",
        "AccountID": "ACC00001",
        "OperationCode": "MBW_OUT",
        "Channel": "MBWAY",
        "Amount": "-15.00",
        "FeeAmount": "0.00",
        "TransactionTimestamp": f"{day2.isoformat()} 15:10:00",
        "Status": "COMPLETED",
    })

    files = {
        "customers": INBOX_DIR / "customers.csv",
        "transactions": INBOX_DIR / "transactions.csv",
    }
    _write_csv(files["customers"], customers)
    _write_csv(files["transactions"], transactions)

    print(f"Generated Day 2 CSVs in {INBOX_DIR}: {len(customers)} customer updates, {len(transactions)} transactions.")
    return files


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generate banking CSVs in data/inbox/")
    parser.add_argument("--day2", action="store_true", help="Generate incremental Day 2 drop (SCD2 + new transactions).")
    args = parser.parse_args()

    if args.day2:
        generate_day2()
    else:
        generate_all()
