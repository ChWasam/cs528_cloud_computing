import json
import os

from google.cloud import pubsub_v1

PROJECT_ID = os.environ["PROJECT_ID"]
SUBSCRIPTION_NAME = os.environ["SUBSCRIPTION_NAME"]

subscriber = pubsub_v1.SubscriberClient()
subscription_path = subscriber.subscription_path(PROJECT_ID, SUBSCRIPTION_NAME)


def callback(message):
    data = json.loads(message.data.decode("utf-8"))
    print(f"Forbidden request from {data.get('country')} for file {data.get('filename')}")
    message.ack()


streaming_pull_future = subscriber.subscribe(subscription_path, callback=callback)
print(f"Listening for forbidden-country messages on {subscription_path}...")

try:
    streaming_pull_future.result()
except KeyboardInterrupt:
    streaming_pull_future.cancel()
    streaming_pull_future.result()
