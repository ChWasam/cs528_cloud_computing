"""Creates the HW5 Cloud SQL database and tables. Idempotent — safe to re-run.

Reads connection info from environment variables (set by setup.sh / VM metadata,
never hardcoded):
    INSTANCE_CONNECTION_NAME   PROJECT_ID:REGION:INSTANCE_NAME
    DB_USER                    e.g. root
    DB_PASS                    root password
    DB_NAME                    e.g. requests_db
"""
import os

import sqlalchemy
from google.cloud.sql.connector import Connector

INSTANCE_CONNECTION_NAME = os.environ["INSTANCE_CONNECTION_NAME"]
DB_USER = os.environ["DB_USER"]
DB_PASS = os.environ["DB_PASS"]
DB_NAME = os.environ["DB_NAME"]

connector = Connector()


def _getconn():
    return connector.connect(
        INSTANCE_CONNECTION_NAME,
        "pymysql",
        user=DB_USER,
        password=DB_PASS,
    )


pool = sqlalchemy.create_engine("mysql+pymysql://", creator=_getconn)

DDL = [
    f"CREATE DATABASE IF NOT EXISTS {DB_NAME}",
    f"""CREATE TABLE IF NOT EXISTS {DB_NAME}.requests (
        id              BIGINT AUTO_INCREMENT PRIMARY KEY,
        country         VARCHAR(64)  NOT NULL,
        client_ip       VARCHAR(45)  NOT NULL,
        gender          ENUM('Male','Female') NOT NULL,
        age             VARCHAR(10)  NOT NULL,
        income          VARCHAR(16)  NOT NULL,
        is_banned       BOOLEAN      NOT NULL,
        time_of_day     DATETIME     NOT NULL,
        requested_file  VARCHAR(255) NOT NULL
    )""",
    f"""CREATE TABLE IF NOT EXISTS {DB_NAME}.request_errors (
        id               BIGINT AUTO_INCREMENT PRIMARY KEY,
        time_of_request  DATETIME     NOT NULL,
        requested_file   VARCHAR(255) NOT NULL,
        error_code       SMALLINT     NOT NULL
    )""",
]

if __name__ == "__main__":
    with pool.connect() as conn:
        for stmt in DDL:
            conn.execute(sqlalchemy.text(stmt))
        conn.commit()
    connector.close()
    print(f"Schema ready: database '{DB_NAME}' with tables 'requests' and 'request_errors'.")
