"""Публикация подтверждённых событий магазина в Kafka."""

import json
import time
from pathlib import Path
from typing import Any

import psycopg
from confluent_kafka import KafkaError, KafkaException, Producer
from confluent_kafka.admin import AdminClient
from confluent_kafka.cimpl import NewTopic

from packages.core.runtime import TOPIC, connect, scope


def prepare() -> None:
    client = AdminClient({"bootstrap.servers": "kafka:9092"})
    for future in client.create_topics(
        [NewTopic(name, 3, 1) for name in (TOPIC, "shopping.errors.v1")], request_timeout=25
    ).values():
        try:
            future.result()
        except KafkaException as exc:
            if exc.args[0].code() != KafkaError.TOPIC_ALREADY_EXISTS:
                raise


def publish(producer: Producer) -> bool:
    with connect("worker") as db:
        scope(db)
        row = db.execute("""SELECT e.* FROM shop.outbox o JOIN shop.events e USING(store_id,event_id)
        WHERE sent_at IS NULL ORDER BY queued_at,event_id LIMIT 1 FOR UPDATE OF o SKIP LOCKED""").fetchone()
        if not row:
            return False
        row["occurred_at"] = row["occurred_at"].isoformat()
        ack: list[bool] = []

        def delivered(err: Any, msg: Any) -> None:
            ack.append(err is None)

        producer.produce(
            TOPIC,
            key=str(row["store_id"]) + ":" + str(row["session_id"]),
            value=json.dumps(row, default=str),
            on_delivery=delivered,
        )
        if producer.flush(12) or ack != [True]:
            raise RuntimeError("Нет подтверждения брокера")
        db.execute(
            "UPDATE shop.outbox SET sent_at=clock_timestamp() WHERE store_id=%s AND event_id=%s",
            (row["store_id"], row["event_id"]),
        )
        return True


if __name__ == "__main__":
    prepare()
    producer = Producer(
        {"bootstrap.servers": "kafka:9092", "enable.idempotence": True, "message.timeout.ms": 10000}
    )
    while True:
        try:
            sent = publish(producer)
            Path("/tmp/heartbeat").touch()
            if not sent:
                time.sleep(2)
        except (RuntimeError, psycopg.Error, KafkaException):
            print("Отправка отложена. Повтор через 5 секунд.")
            time.sleep(5)
