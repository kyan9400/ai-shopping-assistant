"""Создать локальные секреты без перезаписи."""

import json
import os
import secrets
from pathlib import Path

directory = Path(__file__).resolve().parents[1] / ".secrets"
directory.mkdir(mode=0o700, exist_ok=True)
if os.name == "posix":
    directory.chmod(0o700)
for name in (
    "admin",
    "api",
    "worker",
    "office",
    "loader",
    "token",
    "connector",
    "metrics",
    "grafana",
    "restic",
):
    path = directory / name
    if not path.exists():
        with path.open("x", encoding="ascii") as f:
            f.write(secrets.token_hex(32))
    if len(path.read_text().strip()) < 32:
        raise ValueError(f"Недостаточная длина секрета {name}")
    if os.name == "posix":
        # Каталог на машине доступен владельцу, файлы монтируются для другого UID.
        path.chmod(0o644)
# У магазина нет доступа к ключам других участников.
connections = directory / "commerce"
first = "00000000-0000-4000-8000-000000000001"
if not connections.exists():
    settings = {}
    for i, host in enumerate(["demo.example", "second.example"], 1):
        sid = first[:-1] + str(i)
        settings[sid] = {
            "host": host,
            "origin": "http://127.0.0.1:" + os.getenv("MERCHANT_PORT", "8095"),
            "cart": "http://merchant:8001/hooks/cart",
            "crm": "http://merchant:8001/hooks/crm",
            **{k: secrets.token_hex(32) for k in ("access", "inbound", "outbound")},
        }
    with connections.open("x", encoding="utf8") as file:
        json.dump(settings, file, indent=2)
merchant = directory / "demo_shop"
if not merchant.exists():
    config = json.loads(connections.read_text("utf8"))[first]
    with merchant.open("x", encoding="utf8") as file:
        json.dump({"store": first, **{k: config[k] for k in ("access", "outbound")}}, file)
if os.name == "posix":
    connections.chmod(0o644)
    merchant.chmod(0o644)
print("Секреты стенда готовы.")
