"""Испытание на новом кластере kind. Не подключается к облачному контексту."""

import os
import re
import subprocess

tag = os.environ["SHOP_TAG"]
cluster = "shop12-verify"
ctx = "kind-" + cluster
ns = "shopping-test"
if not re.fullmatch("[a-z0-9-]{1,64}", tag) or not __debug__:
    raise SystemExit("Проверьте SHOP_TAG и режим Python.")


def run(*args, read=False):
    return subprocess.run(
        args, check=True, stdout=subprocess.PIPE if read else None, encoding="utf-8"
    ).stdout


def kube(*args, read=False):
    return run("kubectl", "--context", ctx, "-n", ns, *args, read=read)


assert cluster in run("kind", "get", "clusters", read=True).splitlines()
api = "shopping-api:" + tag
migrations = "shopping-migrations:" + tag
kube("create", "namespace", ns)
kube("label", "namespace", ns, "pod-security.kubernetes.io/enforce=restricted")
keys = "admin api worker office loader token connector metrics commerce".split()
kube(
    "create", "secret", "generic", "shopping-runtime", *["--from-file=.secrets/" + k for k in keys]
)
images = [api, migrations, "pgvector/pgvector:0.8.0-pg17", "redis:7.4-alpine", "apache/kafka:4.0.0"]
run("kind", "load", "docker-image", "--name", cluster, *images)
try:
    run(
        "helm",
        "install",
        "shopping",
        "infrastructure/k8s",
        "--namespace",
        ns,
        "--kube-context",
        ctx,
        "--set-string",
        f"images.api={api},images.migrations={migrations}",
        "--wait",
        "--wait-for-jobs",
        "--timeout",
        "9m",
    )
    for name in ("api", "worker", "importer", "delivery"):
        kube("rollout", "status", "deployment/shop-" + name, "--timeout=180s")
    kube(
        "exec",
        "deployment/shop-api",
        "--",
        "python",
        "-c",
        """
from urllib.request import Request,urlopen
from packages.core.runtime import secret
for path in ('live','ready','metrics'):
    req=Request('http://127.0.0.1:8000/'+path,headers={'Authorization':'Bearer '+secret('metrics')})
    with urlopen(req,timeout=10) as response:
        assert response.status==200 and response.read()
        print(path,response.status)
""",
    )
    kube("rollout", "restart", "deployment/shop-api")
    kube("rollout", "status", "deployment/shop-api", "--timeout=240s")
    kube("get", "pods")
    restarts = kube(
        "get",
        "pods",
        "-l",
        "app=worker",
        "-o",
        "jsonpath={.items[*].status.containerStatuses[*].restartCount}",
        read=True,
    )
    assert restarts.strip() == "0", "Обработчик Kafka перезапускался при старте"
except (subprocess.CalledProcessError, AssertionError):
    kube("get", "pods")
    kube("get", "events", "--sort-by=.lastTimestamp")
    raise
