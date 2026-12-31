#!/usr/bin/env bash
# Run once as the creator of the disposable cluster. Only the coordinator uses this identity.
set -euo pipefail
umask 077
context=kind-board-demo
ns=board-proof
kubectl --context "$context" -n "$ns" create serviceaccount dispatcher
kubectl --context "$context" -n "$ns" apply -f - <<'ROLE'
apiVersion: rbac.authorization.k8s.io/v1
kind: Role
metadata:
  name: dispatcher
rules:
  - apiGroups: [""]
    resources: ["pods"]
    verbs: ["create", "get", "list"]
  - apiGroups: [""]
    resources: ["pods/log"]
    verbs: ["get"]
  - apiGroups: [""]
    resources: ["configmaps"]
    verbs: ["create", "get"]
ROLE
kubectl --context "$context" -n "$ns" create rolebinding dispatcher \
    --role=dispatcher --serviceaccount="$ns:dispatcher"
python - "$1" <<'PYTHON'
import json
from pathlib import Path
import subprocess
import sys

def read(*args):
    return subprocess.check_output(["kubectl", "--context", "kind-board-demo", *args], text=True).strip()

# Keep the cluster endpoint and CA. Never copy the administrator's client credentials.
cluster = json.loads(read("config", "view", "--minify", "--raw", "-o", "jsonpath={.clusters[0]}"))
token = read("-n", "board-proof", "create", "token", "dispatcher", "--duration=15m")
context = {"cluster": cluster["name"], "user": "dispatcher", "namespace": "board-proof"}
with Path(sys.argv[1]).open("x") as out:
    json.dump({"apiVersion": "v1", "kind": "Config", "current-context": "kind-board-demo",
               "clusters": [cluster], "contexts": [{"name": "kind-board-demo", "context": context}],
               "users": [{"name": "dispatcher", "user": {"token": token}}]}, out)
PYTHON
export KUBECONFIG="$1"
kubectl auth can-i create pods -n "$ns"
for action in "get secrets -n $ns" "create pods -n default" "delete pods -n $ns"; do
    read -ra args <<< "$action"
    result=$(kubectl auth can-i "${args[@]}" || true)
    test "$result" = no
done
