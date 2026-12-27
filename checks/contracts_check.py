"""Проверка формы данных без запуска сервера."""

import json
from pathlib import Path

from graphql import build_schema, parse, validate, validate_schema
from jsonschema import Draft202012Validator, FormatChecker
from openapi_spec_validator import validate as validate_api


def read(name):
    return (Path(__file__).resolve().parents[1] / "contracts" / name).read_text("utf8")


if not __debug__:
    raise SystemExit("Нужны включённые проверки Python")
api = json.loads(read("openapi.json"))
validate_api(api)
schema = build_schema(read("catalog.graphql"))
assert not validate_schema(schema)
assert not validate(schema, parse(read("example.graphql")))
assert validate(schema, parse("{ compare(skus: []) { internalCost } }"))
event = json.loads(read("event.json"))
spec = json.loads(read("event.schema.json"))
Draft202012Validator.check_schema(spec)
assert {k: v for k, v in spec.items() if k not in ("title", "$schema")} == api["components"][
    "schemas"
]["Event"]
validator = Draft202012Validator(spec, format_checker=FormatChecker())
validator.validate(event)
for changes in [
    {"cohort": "D"},
    {"text": "тест"},
    {"store_id": "неверный"},
    {"kind": "other"},
    {"occurred_at": "вчера"},
]:
    assert not validator.is_valid(event | changes)
print("Проверены OpenAPI, GraphQL, схема события и примеры.")
