"""Печатает разовое задание для проверки оператором. Не меняет кластер."""

import argparse
import json
import re
import subprocess

import yaml

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("action", choices=["init", "check", "list", "backup", "retain", "restore"])
parser.add_argument("--namespace", required=True)
parser.add_argument("--values", required=True)
parser.add_argument("--snapshot")
parser.add_argument("--scratch-gib", type=int, default=10)
args = parser.parse_args()
if not re.fullmatch("shopping-(stage|prod|restore-[a-z0-9]{1,16})", args.namespace):
    parser.error("Нужно отдельное пространство имён магазина")
if args.action == "restore" and (
    not args.namespace.startswith("shopping-restore-")
    or not re.fullmatch("[0-9a-f]{8,64}", args.snapshot or "")
):
    parser.error("Требуются пространство shopping-restore-… и идентификатор снимка.")
if not 1 <= args.scratch_gib <= 512:
    parser.error("Допустимый временный диск от 1 до 512 ГиБ.")
chart = subprocess.check_output(
    [
        "helm",
        "template",
        "shopping",
        "infrastructure/k8s",
        "--namespace",
        args.namespace,
        "-f",
        args.values,
        "--set",
        "dataOnly=false,cloud=true",
        "--show-only",
        "templates/backup.yaml",
    ],
    encoding="utf-8",
)
template = yaml.safe_load(chart)["spec"]["jobTemplate"]["spec"]
template.update(backoffLimit=0, activeDeadlineSeconds=7200)
pod = template["template"]["spec"]
container = pod["containers"][0]
container["args"] = [args.action]
if args.action not in ("backup", "restore"):
    pod["volumes"][1]["projected"]["sources"].pop(0)
if args.action == "restore":
    host = "db." + args.namespace + ".svc.cluster.local"
    container["args"].append(args.snapshot)
    pod["volumes"][0]["emptyDir"]["sizeLimit"] = str(args.scratch_gib) + "Gi"
    container["env"] += [
        {"name": "PGHOST", "value": host},
        {"name": "CONFIRM_RESTORE", "value": host + "/shopping"},
    ]
print(
    json.dumps(
        {
            "apiVersion": "batch/v1",
            "kind": "Job",
            "metadata": {"generateName": "shop-" + args.action + "-", "namespace": args.namespace},
            "spec": template,
        },
        indent=2,
    )
)
