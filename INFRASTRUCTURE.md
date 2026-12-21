# Infrastructure: ONE image, three ways to run it

The root `Dockerfile` builds a single Fedora image that contains the database tier (`store`), the business-rules tier (`core`)
and the UI tier (`web`). The environment variable `ROLE` chooses what a container runs:

| ROLE | Runs | Used by |
|---|---|---|
| `all` (default) | database + business rules + UI in one container, with bucket backup | Render's free plan, `compose.free.yaml`, `podman run` |
| `store` | the database tier only | `compose.yaml`, `k8s/store.yaml` |
| `core` | the business-rules tier only | `compose.yaml`, `k8s/core.yaml` |
| `web` | the UI tier only | `compose.yaml`, `k8s/web.yaml` |

```
Render free plan        Dockerfile, ROLE=all                  one container, three processes
Local / one server      compose.yaml                          three containers, three isolated networks
Kubernetes cluster      k8s/                                  StatefulSet + two Deployments + NetworkPolicies
```
Kubernetes cannot run inside Render's free plan (it needs privileged containers and far more than 512 MB), so the free plan
gets `ROLE=all`; the same image is split into its tiers wherever you control the machine.

## Secrets
Set **one** `APP_SECRET` (32+ random characters) and every container derives the four internal secrets (`SERVICE_SECRET`,
`STORE_KEY`, `SESSION_SECRET`, `WEB_SECRET`) from it, identically. Or set the four yourself; explicit values win.
Never change `STORE_KEY` (or `APP_SECRET`) once data exists: the database cannot be read without it.

## What was fixed
- **First-admin race (all platforms).** `core` tried to create the administrator once at start-up; if the database was not ready,
  it logged an error and never tried again, so nobody could sign in. It now retries in the background (up to 3 minutes).
- **One image instead of three** to build, scan and keep in step; `compose.yaml` builds it once.
- **Compose:** services wait for healthy dependencies, have health checks, restart policies, memory limits, read-only
  filesystems and no capabilities. The unprivileged user owns `/data`, `/app/data` and `/backup`, so fresh volumes are writable.
- **Kubernetes:** a single-replica StatefulSet with its own volume for the database, probes, non-root pods, resource limits, and
  NetworkPolicies that recreate compose's three networks.
- `scripts/gen_secrets.py` writes `APP_SECRET` and no longer puts a comment after a value in `.env`.

## 1. Render free plan
See `FREE-RENDER.md`. Try the same container locally first:
```
python scripts/gen_secrets.py
podman compose -f compose.free.yaml up --build      # http://localhost:8080
```

## 2. Three containers with compose
```
python scripts/gen_secrets.py
podman compose up --build                            # http://localhost:8080, staff at /staff
```

## 3. Kubernetes (k3s, kind, or any cluster)
```
podman build -t dfot:latest .
# load it into the cluster (kind: `kind load docker-image dfot:latest`) or push it to a registry and set `images:` in k8s/kustomization.yaml
sh k8s/make-secret.sh admin@example.com 'a-strong-password'     # random keys; SAVE STORE_KEY (command inside the script)
# edit host and ingress class in k8s/ingress.yaml
kubectl apply -k k8s/
kubectl -n dfot get pods -w
```
Remove `BOOTSTRAP_ADMIN_*` from the secret once the admin exists. Keep `dfot-store` at one replica; `dfot-core` and `dfot-web`
may be scaled.

## Older per-tier files
`store/Containerfile`, `core/Containerfile`, `web/Containerfile` and `render.yaml` (a paid three-service Blueprint) still work and
are still used by the CI workflow; the root `Dockerfile` is the one to use for everything else.

## Not tested here
No container runtime or Kubernetes cluster was available. The start script was run in every role (including separate tiers
started in the wrong order), the backup and restore cycle was run, and all YAML was parsed and cross-checked, but expect small
fixes on the first real image build.
