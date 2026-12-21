#!/bin/sh
# Creates the dfot-secrets Secret with fresh random keys. Usage: sh k8s/make-secret.sh admin@example.com 'a-strong-password'
# SAVE STORE_KEY from the output of:  kubectl -n dfot get secret dfot-secrets -o jsonpath='{.data.STORE_KEY}' | base64 -d
# Without it the database cannot be read. Run once; running it again replaces the keys.
set -eu
[ $# -eq 2 ] || { echo "usage: $0 ADMIN_EMAIL ADMIN_PASSWORD" >&2; exit 2; }
r() { python3 -c 'import secrets; print(secrets.token_urlsafe(48))'; }
kubectl get namespace dfot >/dev/null 2>&1 || kubectl create namespace dfot
kubectl -n dfot create secret generic dfot-secrets \
  --from-literal=SERVICE_SECRET="$(r)" --from-literal=STORE_KEY="$(r)" \
  --from-literal=SESSION_SECRET="$(r)" --from-literal=WEB_SECRET="$(r)" \
  --from-literal=BOOTSTRAP_ADMIN_EMAIL="$1" --from-literal=BOOTSTRAP_ADMIN_PASSWORD="$2"
