import os
import sqlalchemy
from google.cloud.sql.connector import Connector

INSTANCE_CONNECTION_NAME = os.environ["INSTANCE_CONNECTION_NAME"]
DB_USER = os.environ["DB_USER"]
DB_PASS = os.environ["DB_PASS"]
DB_NAME = os.environ["DB_NAME"]

connector = Connector()


def getconn():
    return connector.connect(
        INSTANCE_CONNECTION_NAME, "pymysql",
        user=DB_USER, password=DB_PASS, db=DB_NAME,
    )


pool = sqlalchemy.create_engine("mysql+pymysql://", creator=getconn)

with pool.connect() as conn:
    print("=== requests ===")
    for row in conn.execute(sqlalchemy.text("SELECT * FROM requests ORDER BY id")):
        print(row)
    print()
    print("=== request_errors ===")
    for row in conn.execute(sqlalchemy.text("SELECT * FROM request_errors ORDER BY id")):
        print(row)

connector.close()
