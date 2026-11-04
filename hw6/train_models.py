"""CS528 HW6 — trains 2 models from requests_db and uploads test-set output
to GCS.

Model 1: client_ip -> country (RandomForestClassifier on IP octets)
Model 2: country/gender/age/is_banned -> income (RandomForestClassifier)

Reads DB connection info from environment variables (set via .env locally,
or VM metadata when run through run.sh) — same pattern as hw5/setup_schema.py.
"""
import io
import os
import time

import pandas as pd
import sqlalchemy
from google.cloud import storage
from google.cloud.sql.connector import Connector
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score
from sklearn.model_selection import train_test_split

PROJECT_ID = "ece-528-cloud-computing-507521"
BUCKET_NAME = "bu-cs528-your-chwasam-hw2"
OUTPUT_PREFIX = "hw6-output/"
RANDOM_SEED = 42

INSTANCE_CONNECTION_NAME = os.environ["INSTANCE_CONNECTION_NAME"]
DB_USER = os.environ["DB_USER"]
DB_PASS = os.environ["DB_PASS"]
DB_NAME = os.environ["DB_NAME"]

connector = Connector()


def _getconn():
    return connector.connect(
        INSTANCE_CONNECTION_NAME, "pymysql", user=DB_USER, password=DB_PASS, db=DB_NAME
    )


engine = sqlalchemy.create_engine("mysql+pymysql://", creator=_getconn)


def read_sql_retry(sql, tries=3, delay=5):

    last_exc = None
    for attempt in range(1, tries + 1):
        try:
            return pd.read_sql(sql, engine)
        except Exception as exc:
            last_exc = exc
            print(f"DB read failed (attempt {attempt}/{tries}): {exc!r} — retrying in {delay}s")
            time.sleep(delay)
    raise last_exc


def upload_text(blob_name, text):
    client = storage.Client(project=PROJECT_ID)
    bucket = client.bucket(BUCKET_NAME)
    bucket.blob(OUTPUT_PREFIX + blob_name).upload_from_string(text)


def train_model_1():
    """client_ip -> country, via IP octets as features."""
    df = read_sql_retry("SELECT client_ip, country FROM ip_country")

    octets = df["client_ip"].str.split(".", expand=True)
    if octets.shape[1] != 4 or octets.isnull().any().any():
        bad = df["client_ip"][octets.isnull().any(axis=1)] if octets.shape[1] == 4 else df["client_ip"]
        raise ValueError(f"Found client_ip values that aren't clean IPv4 dotted-quads: {bad.head().tolist()}")
    octets = octets.astype(int)
    octets.columns = ["o1", "o2", "o3", "o4"]

    X, y = octets, df["country"]
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.2, random_state=RANDOM_SEED
    )

    clf = RandomForestClassifier(n_estimators=100, random_state=RANDOM_SEED, n_jobs=-1)
    clf.fit(X_train, y_train)
    pred = clf.predict(X_test)
    acc = accuracy_score(y_test, pred)

    out = io.StringIO()
    out.write("# Model 1: client IP octets -> country (RandomForestClassifier, n_estimators=100)\n")
    out.write(f"# Test set size: {len(y_test)}\n")
    out.write(f"# Test accuracy: {acc:.4f}\n\n")
    out.write("predicted,actual\n")
    for p, a in zip(pred, y_test):
        out.write(f"{p},{a}\n")
    upload_text("model1_ip_to_country.txt", out.getvalue())

    print(f"Model 1 test accuracy: {acc:.4f}")
    return acc


def train_model_2():
    df = read_sql_retry(
        """
        SELECT c.country, r.gender, r.age, c.is_banned, r.income
        FROM requests r
        JOIN ip_country ic ON r.client_ip = ic.client_ip
        JOIN countries c ON ic.country = c.country
        """
    )

    before = len(df)
    df = df[(df["income"] != "Unknown") & (df["age"] != "Unknown")]
    dropped = before - len(df)
    if dropped:
        print(f"Model 2: dropped {dropped} 'Unknown' artifact rows out of {before}")

    X = pd.get_dummies(df[["country", "gender", "age", "is_banned"]])
    y = df["income"]
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.2, random_state=RANDOM_SEED, stratify=y
    )

    clf = RandomForestClassifier(n_estimators=200, random_state=RANDOM_SEED, n_jobs=-1)
    clf.fit(X_train, y_train)
    pred = clf.predict(X_test)
    acc = accuracy_score(y_test, pred)

    out = io.StringIO()
    out.write("# Model 2: country/gender/age/is_banned -> income (RandomForestClassifier, n_estimators=200)\n")
    out.write(f"# Test set size: {len(y_test)}\n")
    out.write(f"# Test accuracy: {acc:.4f}\n")
    out.write("# Note: per the assignment's own caveat, income is a weak/noisy signal from\n")
    out.write("# these fields; 35%+ is the target, and the result is sensitive to random_state.\n\n")
    out.write("predicted,actual\n")
    for p, a in zip(pred, y_test):
        out.write(f"{p},{a}\n")
    upload_text("model2_income_prediction.txt", out.getvalue())

    print(f"Model 2 test accuracy: {acc:.4f}")
    return acc


if __name__ == "__main__":
    acc1 = train_model_1()
    acc2 = train_model_2()
    connector.close()
    print(f"\nSummary: Model 1 (IP->country) = {acc1:.4f}, Model 2 (fields->income) = {acc2:.4f}")

    upload_text("DONE", f"Model 1 accuracy: {acc1:.4f}\nModel 2 accuracy: {acc2:.4f}\n")
