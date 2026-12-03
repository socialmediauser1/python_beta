# Costume Constructor

An outfit builder: administrators keep a catalog of clothing, designers sign up and combine
catalog items into outfits. Server-rendered FastAPI app with PostgreSQL (or SQLite for
quick local runs).

## Features

| Area | Who | What |
|---|---|---|
| Catalog (`/clothes`) | everyone can browse; admins add, edit, delete | name, category (top, bottom, shoes, hats), colour, size, description, image URL |
| Outfits (`/outfits`) | designers and admins | create outfits from catalog items; designers see and change only their own, admins see all and can reassign. Guests (a role an admin can set) can browse but not create |
| Users (`/users`) | admins | add users, change username, role or password, delete (the last admin cannot be removed or demoted) |
| Accounts | everyone | sign up (always as a designer), log in, log out |

## Security model

- **Sessions:** a signed cookie (`cc_session`, Starlette `SessionMiddleware`) holding the user id and an
  HMAC of the password hash and a per-user session version. Changing the password or logging out ends every
  session of that account, copied cookies included. Any replica with the same `SECRET_KEY` accepts the cookie —
  no server-side session store needed.
- **CSRF:** every form carries a per-session token that is checked on every POST.
- **Passwords:** bcrypt; 6 characters to 72 bytes, taken exactly as typed. Usernames are lowercase and unique.
- **Rate limits** (counted in the database, so they hold across replicas, and counted *before* the password is
  checked, so parallel guesses cannot exceed them): 5 login attempts per client address and username and 30 per
  address in 5 minutes, 10 sign-ups per address per hour. Limits are per address, so nobody can lock another
  person out of their account. Unknown usernames cost the same bcrypt time as wrong passwords. For a public
  deployment add a limit at the load balancer or WAF as well.
- **Authorization:** catalog and user management need the admin role; outfits are visible only to their owner and
  admins.
- **Admin bootstrap:** `ADMIN_USERNAME`/`ADMIN_PASSWORD` create the first admin on a database that has none. An
  existing account is never promoted, and the name is reserved at sign-up.

## Configuration

All configuration comes from environment variables (see [.env.example](.env.example)). A local `.env` file is
read for convenience but never overrides variables that are already set.

| Variable | Default | Notes |
|---|---|---|
| `APP_ENV` | `production` | production refuses to start without `DATABASE_URL` and a `SECRET_KEY` of 32+ characters; use `development` locally |
| `DATABASE_URL` | SQLite file `costume.db` (development only) | `postgresql://user:pass@host:5432/db` (also `postgres://`) |
| `SECRET_KEY` | random per process (development only) | signs sessions; **every replica must share it** |
| `ADMIN_USERNAME`, `ADMIN_PASSWORD` | — | creates the first admin when the database has none (never promotes an existing account) |
| `COOKIE_SECURE` | `true` in production | the session cookie is only sent over HTTPS, so **sign-in fails on a plain-HTTP site**; set `false` only for an HTTP-only demo |
| `TRUSTED_PROXIES` | `127.0.0.1` | addresses whose `X-Forwarded-For`/`-Proto` are trusted, e.g. the load balancer's subnet range or `*` |
| `SESSION_MAX_AGE` | `604800` (7 days) | seconds |
| `RUN_MIGRATIONS` | `true` | run `alembic upgrade head` at startup |
| `DB_STARTUP_TIMEOUT` | `30` | seconds to wait for the database before exiting with an error |
| `LOG_LEVEL` | `INFO` | |

## Run locally

Needs Python 3.12+.

```bash
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env                               # set ADMIN_PASSWORD (and SECRET_KEY)
uvicorn app.main:app --reload
```

Open http://localhost:8000 and log in with `ADMIN_USERNAME` / `ADMIN_PASSWORD`.

Behind a load balancer set `TRUSTED_PROXIES` to the balancer's address range: the app then takes the client
address (used by the rate limits and logs) and the original scheme (used in redirects) from the
`X-Forwarded-*` headers. The app does this itself, so it works however the server is started.

## Health endpoints

| Path | Meaning | Use for |
|---|---|---|
| `/healthz` (also `/health`) | the process answers; never touches the database | liveness probe |
| `/readyz` | the database answers and has this release's schema; 503 otherwise | readiness probe / load balancer target health |

Startup can take a while (waiting for the database, or for another replica's migration), and the port opens only
after it finishes, so give Kubernetes a `startupProbe` on `/healthz` with a generous failure threshold.

## Database and migrations

The schema is managed by Alembic (`migrations/`). Each replica runs `alembic upgrade head` and the admin
bootstrap at startup inside a PostgreSQL advisory lock, so replicas that start together take turns and only the
first one changes anything. To run migrations as a separate step instead (for example a Kubernetes Job), set
`RUN_MIGRATIONS=false` on the app (replicas then wait for the schema before starting) and run:

```bash
alembic upgrade head
alembic revision --autogenerate -m "describe the change"   # after editing app/models.py
```

If a database is unreachable at startup the process waits up to `DB_STARTUP_TIMEOUT` seconds, then exits with
an error instead of serving traffic it cannot handle.

Only new databases are supported: the 2025 beta created its tables without Alembic and is not upgraded in place.

## Tests

```bash
pytest                                                          # SQLite
TEST_DATABASE_URL=postgresql://user:pass@localhost:5432/test pytest   # PostgreSQL (tables are emptied!)
```

The suite covers sessions and CSRF, password edge cases, authorization per role, data integrity (cascades,
duplicates, unknown ids), health endpoints, configuration parsing and concurrent startup on PostgreSQL.

## Architecture

![Architecture](docs/architecture.png)

What the product is for, who uses it, and what an hour of downtime costs:
[docs/product-definition.md](docs/product-definition.md). How to deploy, roll back and
debug: [docs/RUNBOOK.md](docs/RUNBOOK.md).

The app replicas are stateless. Everything durable is in PostgreSQL, and the session lives
in a cookie signed with the shared `SECRET_KEY`. So any replica can answer any request,
and losing one signs nobody out. Every response carries an `X-Served-By` header (EC2
instance id and AZ, or the pod name). `/status` shows it live.

## Containers

```bash
cp .env.example .env        # set DB_PASSWORD and SECRET_KEY (ADMIN_* optional)
docker compose up --build   # app on http://localhost:8000 (APP_PORT), PostgreSQL in a volume
docker compose logs -f app
```

The `Dockerfile` has two stages.
- The build stage installs the dependencies into a virtualenv.
- The runtime stage is `python:3.13-alpine` with only that virtualenv, the app, its
  templates and the migrations (about 190 MB). It has no pip and no compiler, runs as
  uid 10001, and has a `HEALTHCHECK` on `/healthz`.

## CI/CD

`.github/workflows/ci.yml` runs on every push and pull request, in three stages:

1. **lint** and **iac** run in parallel; both are cheap checks.
   - lint: `ruff check`, `ruff format --check`, and `pip-audit` on the pinned
     dependencies.
   - iac: `terraform fmt` and `validate`, plus `kubeconform -strict` on the Kubernetes
     manifests.
2. **test**: pytest on SQLite and on a PostgreSQL 17 service container (a matrix). The
   JUnit reports are uploaded even when tests fail.
3. **image**:
   - builds with buildx and the GitHub Actions layer cache;
   - starts the image against a real PostgreSQL and waits for `/readyz`;
   - checks that the image runs as a non-root user;
   - on a push, publishes `ghcr.io/socialmediauser1/costume-constructor:sha-<commit>`;
     `main` also moves `latest`.

Pull requests build and test but never publish. Deployments use the immutable
`sha-<commit>` tag.

## Deploy to AWS

Prerequisites: Terraform ≥ 1.6 and AWS CLI credentials with EC2, ELB and Auto Scaling rights.

```bash
cd infra/aws
cp terraform.tfvars.example terraform.tfvars   # image = ghcr.io/socialmediauser1/costume-constructor:sha-<commit>
terraform init
terraform plan -out tf.plan
terraform apply tf.plan
curl "$(terraform output -raw app_url)/readyz"  # 3-4 minutes after apply, while instances boot
terraform output -raw admin_password             # sign in as admin
```

What it creates in eu-central-1:
- a VPC with a public subnet in each of two AZs;
- an ALB that health-checks `/healthz` every 5 s (2 failures take a target out);
- an Auto Scaling group with min 2 and max 3 `t3.micro` app instances, using ELB health
  checks and a rolling instance refresh;
- one `t3.micro` PostgreSQL instance;
- security groups that only allow internet → ALB → app → DB.

The ALB checks `/healthz` rather than `/readyz` because the ASG replaces instances that
fail it. A database outage must not make the ASG terminate healthy app servers.

Tear down with `terraform destroy`.

## Deploy to Kubernetes (local minikube, 3 nodes)

Prerequisites: Docker, minikube ≥ 1.33 and kubectl.

```bash
bash k8s/up.sh ghcr.io/socialmediauser1/costume-constructor:sha-<commit>
kubectl -n costume get pods -o wide                      # 3 app pods, one per node
minikube service costume -n costume -p costume --url     # keep it open; prints the URL
kubectl -n costume logs -l app=costume -f                # logs of all app pods
minikube delete -p costume                               # tear down
```

What is in `k8s/`:
- **Deployment**: 3 replicas spread one per node, `maxUnavailable: 0`, and a PDB
  (`minAvailable: 2`).
- **Probes:**
  - startup: `/healthz`, up to 90 s for migrations;
  - liveness: `/healthz`;
  - readiness: `/readyz`, so the database and schema version are checked.
- **Resources**: requests and limits on every container. `kubectl top` measured
  70 MiB and ~5m CPU per app pod at rest, and ~100m during startup. So the app gets
  requests of 50m / 128Mi and limits of 500m / 320Mi. bcrypt sign-ins are the CPU
  spikes the limit absorbs.
- **Pod security**: a read-only root filesystem, non-root, all capabilities dropped.
- **Configuration**: a ConfigMap holds the non-secret settings. The Secret
  (database credentials, `SECRET_KEY`, admin) is created by `up.sh` with random values
  and is never committed.

**Storage.** PostgreSQL is a StatefulSet with a 1 GiB PersistentVolumeClaim. minikube's
hostPath provisioner keeps that volume on the node where it was created, so the
database is pinned to the control-plane node, and the drills drain or stop only the
workers. Deleting a pod keeps the data; only deleting the PVC (or the cluster) loses it.

## Cost (AWS, if it ran 24/7)

Approximate on-demand prices for eu-central-1, December 2026:

| Item | Monthly |
|---|---|
| 3 × t3.micro (2 app + 1 DB), $0.012/h | ~$26 |
| Application Load Balancer, hourly + ~1 LCU | ~$27 |
| 5 public IPv4 addresses (3 instances + 2 ALB nodes), $0.005/h | ~$18 |
| ~26 GB gp3 EBS | ~$3 |
| **Total** | **≈ $74 / month** |

The first thing to cut: a wardrobe is used in working hours, mostly in the weeks before
a show. Scheduled actions that scale the app ASG to 0 and stop the DB instance at night
and at weekends would remove about 70% of the EC2 and IPv4 cost (~$30/month).

## Single points of failure and known limitations

- **The PostgreSQL instance** is the single point of failure. If it stops, the app
  replicas stay up but every page that needs data fails until it is back. The fix is
  RDS Multi-AZ (a synchronous standby in the second AZ with automatic failover), which
  the course IAM user is not allowed to create.
- **The database is in one AZ**, so losing eu-central-1a takes the data with it even
  though an app instance survives in eu-central-1b.
- **Secrets reach the instances through EC2 user data**, which anyone with
  `ec2:DescribeInstanceAttribute` can read. They are generated by Terraform and are
  in the git-ignored state file. Secrets Manager or SSM Parameter Store is the fix
  (not allowed in the course account).
- **No TLS**: the ALB listens on HTTP only, so `COOKIE_SECURE=false`. A real deployment
  adds an ACM certificate and an HTTPS listener, then removes that setting.
- **Instances sit in public subnets** to avoid NAT gateways (~$33/month each). Security
  groups allow only the ALB to reach them.

## Failover drills: measured results (3 December 2026)

Each drill ran with `tools/failover_probe.py` sending a request every 250 ms. On AWS the
probe hit the ALB; on Kubernetes it ran in a pod inside the cluster and hit the Service.
"Gap" is the longest time between two successful answers.

| Drill | Requests | Failed | Longest gap | What happened |
|---|---|---|---|---|
| AWS: terminate the app instance in eu-central-1a (unplanned) | 770 | 18 (2.3%) | 4.4 s | 14 × 502 and 4 timeouts within 14 s, until the ALB marked the target unhealthy (5 s × 2 checks); then eu-central-1b served everything. The ASG launched a replacement 1 min 43 s after the termination. |
| AWS: planned removal from the ASG (`terminate-instance-in-auto-scaling-group`) | 1304 | 0 | 2.1 s | Deregistered before it stopped; the replacement served its first request 1 min 48 s later. |
| AWS: stop the database instance for 34 s | `/readyz`: 1182<br>`/healthz`: 660 | 58<br>0 | 46 s<br>0.5 s | Data pages were down for 46 s (the documented SPOF). `/healthz` never failed, so the ASG replaced nothing, and the data was intact afterwards. |
| Kubernetes: `kubectl drain costume-m02` | 400 | 0 | 0.27 s | PDB and preStop: one pod evicted at a time, rescheduled on the other nodes. |
| Kubernetes: `docker stop costume-m02` (node crash) | 461 | 21 (4.6%) | 8.3 s | Requests routed to the dead pod timed out for ~50 s, until the node went NotReady and its endpoint was removed. |
| Kubernetes: rollout to a new image, then to a missing tag, then `rollout undo` | 920 | 0 | 0.25 s | The broken pod sat in `ImagePullBackOff` while the old pods kept serving (`maxUnavailable: 0`); undo removed it. |

Charts: [docs/drills/](docs/drills/). The live view during a drill:

![Status page](docs/drills/status-page.jpg)

**What the numbers say.**
- A planned change (drain, rollout, scale-in) costs nothing.
- An unplanned loss costs as long as the health checks take to notice:
  - about 10–15 s behind the ALB;
  - about 50 s in Kubernetes, which has to wait for the node to be declared NotReady.

  Shorter ALB intervals, or a retry in the client, would shrink the first; an
  outlier-detecting proxy (a service mesh) would shrink the second.
- Losing the database is still an outage, which is why it heads the list of single
  points of failure.

## Project layout

```
app/
  main.py          app, middleware, error pages, health endpoints
  config.py        settings from environment variables
  database.py      engine and sessions
  startup.py       wait for the database, migrate (with a lock), seed the admin
  models.py        SQLAlchemy models
  schemas.py       pydantic validation
  crud.py          database operations
  auth.py          password hashing, login lockout, session helpers
  dependencies.py  current user, admin and ownership checks
  forms.py         form parsing, CSRF, validation messages
  templating.py    Jinja2 setup
  routers/         auth, clothes, outfits, users
migrations/        Alembic
templates/, static/
tests/
Dockerfile, docker-compose.yml, .env.example
.github/workflows/ CI: lint | iac  ->  test (SQLite, PostgreSQL)  ->  image (GHCR)
infra/aws/         Terraform: VPC, 2 AZs, ALB, auto scaling group, database instance
k8s/               Kubernetes manifests and up.sh (3-node minikube)
tools/             failover probe and chart
docs/              product definition, runbook, architecture diagram, drill charts
```
