"""Проверки компонентов на временных контейнерах без публикации портов."""

import json
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

root = Path(__file__).resolve().parents[1]


def docker(*args, body=None, timeout=150):
    result = subprocess.run(
        ["docker", *args],
        check=False,
        capture_output=True,
        encoding="utf-8",
        input=body,
        timeout=timeout,
    )
    if result.returncode:
        raise RuntimeError(result.stderr[-1200:])
    return result.stdout.strip()


@contextmanager
def temporary(image, *args):
    cid = docker(
        "run",
        "-d",
        "--rm",
        "--network",
        "none",
        "--hostname",
        "localhost",
        *args,
        image,
    )
    try:
        yield lambda *cmd, **kw: docker("exec", "-i", cid, *cmd, **kw)
    finally:
        docker("rm", "-f", cid)


def pg():
    with temporary("pgvector/pgvector:0.8.0-pg17", "-e", "POSTGRES_HOST_AUTH_METHOD=trust") as run:
        for _ in range(90):
            try:
                run("pg_isready", "-U", "postgres", "-h", "127.0.0.1")
                break
            except RuntimeError:
                time.sleep(1)
        sql = "\n".join(
            (root / f).read_text("utf8")
            for f in ["db/001_catalog.sql", "db/002_search.sql", "checks/catalog.sql"]
        )
        print(
            run(
                "psql",
                "-X",
                "-q",
                "-U",
                "postgres",
                "-v",
                "ON_ERROR_STOP=1",
                body="SET plpgsql.check_asserts=on;\n" + sql,
            )
        )
        print("Проверены ограничения, два магазина, повторы, цены и ранжирование.")


def cache():
    with temporary("redis:7.4-alpine") as run:

        def cmd(*args):
            return run("redis-cli", "--raw", *args)

        key = "dialog:{shop1}:visitor1"
        assert cmd("SET", key, "v1", "EX", "1800", "NX") == "OK"
        assert cmd("SET", key, "v2", "EX", "1800", "NX") == ""
        assert cmd("GET", "dialog:{shop2}:visitor1") == ""
        assert 0 < int(cmd("TTL", key)) <= 1800
        assert cmd("DEL", key) == "1" and cmd("GET", key) == ""
        print("Redis. Проверены ключ, срок жизни и очистка.")


def kafka():
    with temporary(
        "apache/kafka:4.0.0",
        "-e",
        "KAFKA_JVM_PERFORMANCE_OPTS=-XX:TieredStopAtLevel=1 -XX:ActiveProcessorCount=2",
    ) as run:
        for _ in range(120):
            try:
                run("/bin/bash", "-ec", "exec 3<>/dev/tcp/localhost/9092")
                break
            except RuntimeError:
                time.sleep(1)

        def cli(tool, *options, body=None):
            return run(
                "/opt/kafka/bin/kafka-" + tool + ".sh",
                "--bootstrap-server",
                "localhost:9092",
                *options,
                body=body,
            )

        event = json.loads((root / "contracts/event.json").read_text("utf8"))
        record = (
            event["store_id"]
            + ":"
            + event["session_id"]
            + "|"
            + json.dumps(event, separators=(",", ":"))
        )
        topic = "shopping.funnel.v1"
        cli(
            "topics",
            "--create",
            "--topic",
            topic,
            "--partitions",
            "3",
            "--replication-factor",
            "1",
        )
        cli(
            "console-producer",
            "--topic",
            topic,
            "--property",
            "parse.key=true",
            "--property",
            "key.separator=|",
            body=record + "\n",
        )
        value = cli(
            "console-consumer",
            "--topic",
            topic,
            "--from-beginning",
            "--timeout-ms",
            "30000",
            "--max-messages",
            "1",
            "--property",
            "print.key=true",
            "--property",
            "key.separator=|",
        )
        assert value == record
        print("Kafka. Ключ и событие совпали.")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Запустите без оптимизации Python")
    for step in sys.argv[1:] or ["pg", "cache", "kafka"]:
        {"pg": pg, "cache": cache, "kafka": kafka}[step]()
