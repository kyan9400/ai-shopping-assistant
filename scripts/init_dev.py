"""Создать локальные секреты без перезаписи."""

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
print("Секреты стенда готовы.")
