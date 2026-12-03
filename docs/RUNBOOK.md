# Costume Constructor runbook

Short and practical: how to ship a version, how to undo it, and what to look at first
when the wardrobe stops loading.

## Deploy a new version

Once CI is green, every push produces `ghcr.io/socialmediauser1/costume-constructor:sha-<commit>`
(and `main` also moves `latest`). Only deploy a tag whose CI run is green: the image job
already started that exact image against PostgreSQL and checked `/readyz`.

Database migrations run automatically when a container starts. Every replica tries, but
only the one holding a PostgreSQL advisory lock migrates; the others wait for it. Make
migrations backwards compatible (add columns, do not rename them in place): during a
rollout, old and new replicas share the database.

**AWS**

```bash
cd infra/aws
# set image = "ghcr.io/socialmediauser1/costume-constructor:sha-<commit>" in terraform.tfvars
terraform plan -out tf.plan      # expect: launch template updated in place, ASG refresh
terraform apply tf.plan
aws autoscaling describe-instance-refreshes --auto-scaling-group-name costume-demo-app \
  --query 'InstanceRefreshes[0].[Status,PercentageComplete]'
```

The new launch template version triggers a rolling instance refresh. One instance is
replaced at a time, and at least 50% stay healthy behind the ALB.

**Kubernetes**

```bash
kubectl -n costume set image deployment/costume app=ghcr.io/socialmediauser1/costume-constructor:sha-<commit>
kubectl -n costume rollout status deployment/costume
```

`maxUnavailable: 0` means a new pod must be Ready before an old one is removed.

## Roll back

**AWS:** put the previous good tag back in `terraform.tfvars` and run `terraform apply`
(another instance refresh). To stop a refresh that is going wrong:
`aws autoscaling cancel-instance-refresh --auto-scaling-group-name costume-demo-app`.

**Kubernetes**

```bash
kubectl -n costume rollout history deployment/costume
kubectl -n costume rollout undo deployment/costume                 # previous revision
kubectl -n costume rollout undo deployment/costume --to-revision=<n>
```

A rollback does not undo a migration. Rolling back across a schema change needs the old
code to work with the new schema; that is why migrations must be additive.

## When it stops working: first three checks

1. **Are any backends healthy?**
   - AWS: `aws elbv2 describe-target-health --target-group-arn $(terraform output -raw target_group_arn)`.
     - The ALB checks `/healthz`, which does not touch the database, so `unhealthy`
       means the container itself is down or hung: go to check 3.
     - All targets `healthy` but pages fail with 500 or 503: the app cannot reach the
       database, go to check 2.
   - Kubernetes: `kubectl -n costume get pods -o wide` and `kubectl -n costume get endpoints costume`.
     - Pods `Running` but `0/1` ready: readiness is failing (database or schema).
     - `CrashLoopBackOff`: go to check 3.
2. **Is the database up?** It is the single point of failure.
   - AWS: `aws ec2 describe-instance-status --instance-ids <db id>`; on the instance,
     `docker ps` and `docker logs postgres`.
   - Kubernetes: `kubectl -n costume get pod postgres-0` and `kubectl -n costume logs postgres-0`.
   - `curl <url>/readyz` says what is wrong: `"database": "down"`, or `"schema"`
     differing from `"expected"` (a migration did not run).
3. **What does the app log say?**
   - Kubernetes: `kubectl -n costume logs -l app=costume --tail=100` (add `--previous`
     after a crash).
   - AWS: `docker logs costume` on an app instance (SSH via `admin_cidrs` + `ssh_key_name`).
   - Local: `docker compose logs app`.

   Typical causes:
   - `SECRET_KEY` missing or under 32 characters. The app refuses to start and says so.
   - A wrong `DB_PASSWORD`, after the Secret or tfvars changed.
   - A bad image tag: `ImagePullBackOff`, or `Unable to find image` in
     `/var/log/cloud-init-output.log`.

**Users report "signed out after every click":** the site is served over plain HTTP but
`COOKIE_SECURE` is not `false`, so the browser never sends the cookie back. The app logs
a warning about this on every rejected form.

**Users report "too many attempts":** the sign-in limit (5 per address and username,
30 per address, per 5 minutes) is stored in the `rate_limits` table. If it trips for a
whole office behind one NAT address, wait 5 minutes or delete that address's rows.

## Failover drills (what the demo shows)

Open `/status` in a browser. The strip shows every answer from `/healthz`, coloured by
the backend that served it, four times a second; errors are red. For numbers, run the
probe. In Git Bash, prefix it with `MSYS_NO_PATHCONV=1`, or `--path` gets rewritten into
a Windows path:

```bash
python tools/failover_probe.py "$URL" --duration 120 --csv drill.csv
python tools/failover_chart.py drill.csv drill.svg --title "..." --event "HH:MM:SS=what I did"
```

- **AWS, unplanned:** `aws ec2 terminate-instances --instance-ids <app id>`. Expect a
  few seconds of intermittent 502s while the ALB health check (5 s x 2) notices. Then
  the other AZ carries everything, and the ASG has a replacement serving within about
  2 minutes.
- **AWS, planned:** `aws autoscaling terminate-instance-in-auto-scaling-group
  --instance-id <id> --no-should-decrement-desired-capacity`. This deregisters the
  instance first, so there are no errors.
- **Kubernetes, planned:**
  1. Probe from inside the cluster (`kubectl -n costume run probe --image=python:3.13-alpine ...`).
  2. Run `kubectl drain costume-m02 --ignore-daemonsets --delete-emptydir-data`.
  3. Afterwards run `kubectl uncordon costume-m02` and
     `kubectl -n costume rollout restart deployment/costume` to spread the pods out again.
- **Kubernetes, crash:** `docker stop costume-m03`. Requests routed to that node time
  out until it is marked NotReady and its endpoints are removed. Bring it back with
  `minikube node delete m03 -p costume && minikube node add -p costume`.
