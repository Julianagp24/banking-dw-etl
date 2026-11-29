import os
import pyodbc


def get_connection() -> pyodbc.Connection:
    """Create a connection to the BankingDW SQL Server database."""
    driver = os.getenv("DB_DRIVER", "ODBC Driver 18 for SQL Server")
    server = os.getenv("DB_SERVER", r"(localdb)\MSSQLLocalDB")
    database = os.getenv("DB_NAME", "BankingDW")

    conn_str = (
        f"DRIVER={{{driver}}};"
        f"SERVER={server};"
        f"DATABASE={database};"
        "Trusted_Connection=yes;"
        "TrustServerCertificate=yes;"
    )
    return pyodbc.connect(conn_str, autocommit=False)