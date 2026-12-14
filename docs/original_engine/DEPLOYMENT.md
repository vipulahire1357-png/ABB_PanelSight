# Django deployment notes

See the root README for standard local installation and run commands. The original standalone-engine instructions have been retired; the supported application entry points are Django management commands.

## Local Windows installation

Use Python 3.11. For a fresh installation, create `.venv`, install `requirements.txt`, copy `.env.example` only if `.env` is absent, run `manage.py check`, and apply migrations. Keep an existing `.venv`, `.env`, database, and user accounts intact.

Start local development with `manage.py runserver`; it supervises the durable inference worker. For demo data, run `manage.py seed_demo` before starting an inspection. Run the application and engine suites with `python -m pytest -q`; run the Tk GUI smoke test separately on a graphical desktop.

## Production

Use `config.settings_production`, a production WSGI server such as Waitress, and a TLS terminating reverse proxy. Collect static assets with `manage.py collectstatic`; serve `STATIC_ROOT` through the web server. Run the worker as a separately supervised process with the same environment configuration. Do not expose Django's development server to public traffic.

Back up `data/panelsight.sqlite3` and `data/media` before migrations. Provider keys remain in environment configuration and should be scoped to the service account. Abby/Gemini use requires the approvals and data-flow controls described in `.env.example` and the root README.
