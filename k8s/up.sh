#!/usr/bin/env bash
# Start a 3-node minikube cluster and deploy Costume Constructor on it.
# Usage: k8s/up.sh [image]   e.g. k8s/up.sh ghcr.io/socialmediauser1/costume-constructor:sha-abc1234
set -euo pipefail
cd "$(dirname "$0")"

PROFILE=costume
IMAGE=${1:-}

if ! minikube status -p "$PROFILE" >/dev/null 2>&1; then
  minikube start -p "$PROFILE" --nodes 3 --cpus 2 --memory 2200 --driver docker
fi
minikube addons enable metrics-server -p "$PROFILE" >/dev/null
kubectl config use-context "$PROFILE" >/dev/null
# Pods placed while a node is still NotReady would pile up on the other two nodes.
kubectl wait --for=condition=Ready nodes --all --timeout=180s

kubectl apply -f 00-namespace.yaml
# Create the Secret once with random values; keep it on re-runs (a new SECRET_KEY would
# sign everybody out, a new DB_PASSWORD would no longer match the existing database).
random() { head -c 64 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c "$1"; }
if ! kubectl -n costume get secret costume-secrets >/dev/null 2>&1; then
  admin_password=$(random 20)
  kubectl -n costume create secret generic costume-secrets \
    --from-literal=DB_USER=costume \
    --from-literal=DB_PASSWORD="$(random 24)" \
    --from-literal=SECRET_KEY="$(random 48)" \
    --from-literal=ADMIN_USERNAME=admin \
    --from-literal=ADMIN_PASSWORD="$admin_password"
  echo "Administrator: admin (password: kubectl -n costume get secret costume-secrets -o jsonpath='{.data.ADMIN_PASSWORD}' | base64 -d)"
fi

# Substitute the image before applying, so a fresh cluster does one rollout, not two.
if [ -n "$IMAGE" ]; then
  kubectl kustomize . | sed "s#ghcr.io/socialmediauser1/costume-constructor:latest#${IMAGE}#" | kubectl apply -f -
else
  kubectl apply -k .
fi
kubectl -n costume rollout status statefulset/postgres --timeout=180s
kubectl -n costume rollout status deployment/costume --timeout=300s
kubectl -n costume get pods -o wide
echo "Service URL: minikube service costume -n costume -p $PROFILE --url"
