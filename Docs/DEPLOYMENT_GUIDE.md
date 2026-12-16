# Deployment guide

## Prerequisites

Use Python 3.11 or later, an approved Windows host, persistent local storage with non-replacing atomic rename support, and an approved HTTPS reverse proxy. POSIX deployments also require hard-link support. Keep SQLite and evidence on storage with appropriate access controls and tested backup support. Validate capacity for the intended workload. One server process enforces the configured ABBY admission limit.

## Prepare

From the existing checkout, create or use the local environment.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
```

Provision environment variables through the approved secret manager and service configuration. Do not put secrets in the repository or command history. The following names are required for production.

| Variable | Purpose |
| --- | --- |
| `DJANGO_SETTINGS_MODULE` | `panelsight.production` |
| `PANELSIGHT_DJANGO_SECRET` | Unique random secret of at least 50 characters |
| `PANELSIGHT_ALLOWED_HOSTS` | Comma-separated explicit hostnames |
| `PANELSIGHT_DATABASE_PATH` | Absolute persistent SQLite path |
| `PANELSIGHT_REFERENCE_ROOT` | Absolute permanent evidence directory |
| `PANELSIGHT_MEDIA_ROOT` | Absolute private draft directory |
| `PANELSIGHT_TRUSTED_PROXY` | Explicit IP of the directly connected proxy, normally `127.0.0.1` |
| `PANELSIGHT_CSRF_TRUSTED_ORIGINS` | Explicit HTTPS origins when required |
| `ABBY_API_KEY` | Approved gateway credential supplied privately |

The approved model is `gemini-3.8-flash`. TLS verification is required. Strict schema and reasoning controls remain disabled until separately verified. Existing `.env` files are read by the engine and are never rewritten. Process variables take precedence.

## Migrate and start

Stop all writers and verify a backup before migrating an existing installation. Follow the [backup guide](BACKUP_AND_RECOVERY.md). Confirm the configured paths and evidence inventory with the owner. Do not create an empty replacement for missing historical evidence.

```powershell
.\.venv\Scripts\python.exe manage.py check --deploy
.\.venv\Scripts\python.exe manage.py migrate --plan
.\.venv\Scripts\python.exe manage.py migrate --noinput
.\.venv\Scripts\python.exe manage.py audit_evidence
.\.venv\Scripts\python.exe manage.py collectstatic --noinput
.\.venv\Scripts\python.exe manage.py createsuperuser
.\.venv\Scripts\python.exe -m panelsight.server --port 8080 --threads 4
```

Create the superuser only if required. Use Django administration to manage users and project grants. Grant `webapp.add_project` to approved project creators. A creator receives the project administrator role. Assign associate and quality reviewer grants per project. Existing records have no inferred user identity after migration.

The server binds to loopback. Terminate TLS at the approved proxy, pass the original host, overwrite `X-Forwarded-Proto` with the actual scheme, and restrict access to the backend. Waitress trusts that header only from the configured proxy IP. Serve `static-collected` as static files through the proxy. Never expose the evidence or draft directories as static media. Configure service supervision, request limits and log retention.

Health endpoints are `/health/live/` and `/health/ready/`. Readiness checks database connectivity and the evidence directory. It does not contact ABBY or validate every evidence file.

## Troubleshooting

- Redirect loops usually indicate a proxy scheme or trusted-IP mismatch. Verify the actual peer address and proxy header handling.
- A 403 may indicate missing project grants or CSRF configuration. Check the user role and exact HTTPS origin.
- A 503 readiness response requires checking the database path and evidence directory permissions.
- If evidence publication fails, check free space, filesystem publication support and service-account permissions. Preserve all existing files.
- If SQLite contention persists, reduce concurrent writers and assess an approved database migration before adding workers.
- Keep HSTS disabled until the security team approves the domain and duration. Set `PANELSIGHT_HSTS_SECONDS` after approval. Django reports W004 while it is disabled.

Reference [Django deployment checks](https://docs.djangoproject.com/en/5.2/ref/checks/) and [Waitress reverse proxy guidance](https://docs.pylonsproject.org/projects/waitress/en/stable/reverse-proxy.html).
