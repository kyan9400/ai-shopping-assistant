"""Проверка вариантов Helm без доступа к кластеру и облачным ключам."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import kubernetes_validate
import yaml

if not __debug__:
    raise SystemExit("Требуются проверки assert.")


def render(options, valid=True):
    cmd = [
        "helm",
        "template",
        "shopping",
        "infrastructure/k8s",
        "--namespace",
        "shopping-stage",
        "--kube-version",
        "1.33.1",
        "-f",
        "-",
    ]
    res = subprocess.run(cmd, input=json.dumps(options), capture_output=True, encoding="utf-8")
    if not valid:
        assert res.returncode and "Error:" in res.stderr
        return {}
    assert not res.returncode, res.stderr
    result = {}
    for obj in yaml.safe_load_all(res.stdout):
        if not obj:
            continue
        key = (obj["kind"], obj["metadata"]["name"])
        assert key not in result and obj["kind"] != "Secret"
        result[key] = obj
        if obj["apiVersion"] != "monitoring.coreos.com/v1":
            kubernetes_validate.validate(obj, "1.33.0", strict=True)
        if key[0] in ("Deployment", "Job", "StatefulSet", "CronJob"):
            spec = obj["spec"]
            if key[0] == "CronJob":
                spec = spec["jobTemplate"]["spec"]
            pod = spec["template"]["spec"]
            assert pod["automountServiceAccountToken"] is False
            assert pod["securityContext"]["runAsNonRoot"] is True
            if key[0] == "Deployment":
                assert pod["initContainers"][0]["name"] == "wait-dependencies"
            for c in pod.get("initContainers", []) + pod["containers"]:
                assert c["resources"]["limits"] and c["resources"]["requests"]
                assert c["securityContext"]["allowPrivilegeEscalation"] is False
                assert not c["image"].endswith(":latest")
                if c in pod["containers"] and key[0] in ("Deployment", "StatefulSet"):
                    assert "readinessProbe" in c and "livenessProbe" in c
    return result


local = render({})
assert ("StatefulSet", "db") in local and ("Ingress", "shopping") not in local
assert not any(k == "Deployment" for k, n in render({"dataOnly": True}))
cloud = {
    "cloud": True,
    "images": {
        k: "example.invalid/" + k + "@sha256:" + "a" * 64 for k in ("api", "migrations", "recovery")
    },
    "monitoring": True,
    "autoscale": True,
    "backup": {
        "enabled": True,
        "repository": "s3:https://storage.yandexcloud.net/test/shopping",
        "cidrs": ["192.0.2.1/32"],
    },
    "deliveryCidrs": ["192.0.2.9/32"],
    "ingress": {"enabled": True, "host": "api.example.org"},
}
objects = render(cloud)
assert len([k for k in objects if k[0] == "Deployment"]) == 4
assert objects["CronJob", "shop-backup"]["spec"]["concurrencyPolicy"] == "Forbid"
assert objects["HorizontalPodAutoscaler", "shop-api"]["spec"]["minReplicas"] >= 2
assert (
    objects["ServiceMonitor", "shopping"]["spec"]["endpoints"][0]["authorization"]["credentials"][
        "key"
    ]
    == "metrics"
)
paths = objects["Ingress", "shopping"]["spec"]["rules"][0]["http"]["paths"]
assert {p["path"] for p in paths} == {"/embed", "/api/v1/commerce"}
assert ("NetworkPolicy", "default-deny") in objects
render({**cloud, "images": {"api": "example.invalid/test:latest"}}, False)
render({**cloud, "deliveryCidrs": ["0.0.0.0/0"]}, False)
render({**cloud, "backup": {"enabled": False}}, False)
rules = objects["PrometheusRule", "shopping"]["spec"]
with tempfile.TemporaryDirectory() as folder:
    values = Path(folder) / "values.yaml"
    values.write_text(json.dumps(cloud), encoding="utf-8")
    generator = [sys.executable, "infrastructure/recovery/job.py", "--values", str(values)]
    for action in ("list", "backup", "init", "retain", "check", "restore"):
        run = subprocess.check_output(
            [*generator, action, "--namespace", "shopping-restore-test", "--snapshot", "abcd1234"]
        )
        job = json.loads(run)
        kubernetes_validate.validate(job, "1.33.0", strict=True)
        assert job["spec"]["backoffLimit"] == 0
        sources = job["spec"]["template"]["spec"]["volumes"][1]["projected"]["sources"]
        assert len(sources) == (2 if action in ("backup", "restore") else 1)
    assert subprocess.run(
        [*generator, "restore", "--namespace", "shopping-prod", "--snapshot", "abcd1234"],
        capture_output=True,
    ).returncode
    path = Path(folder) / "rules.yml"
    path.write_text(yaml.safe_dump(rules, allow_unicode=True), encoding="utf8")
    subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "--entrypoint",
            "/bin/promtool",
            "-v",
            f"{path}:/rules.yml:ro",
            "prom/prometheus:v3.15.0",
            "check",
            "rules",
            "/rules.yml",
        ],
        check=True,
    )
print("Манифесты", len(local), len(objects), "и ограничения облачного выпуска проверены.")
