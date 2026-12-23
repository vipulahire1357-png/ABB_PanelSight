"""Loopback-only browser test server with synthetic perception and an isolated database."""
import argparse
import json
import os
from pathlib import Path
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--provision-user", action="store_true", help="Interactively create an account in the temporary test database.")
    args = parser.parse_args()
    os.environ["DJANGO_SETTINGS_MODULE"] = "panelsight.settings"
    os.environ["PANELSIGHT_DEBUG"] = "true"
    os.environ["ABBY_API_KEY"] = "synthetic-browser-test-only"
    import django
    from django.conf import settings
    with tempfile.TemporaryDirectory(prefix="panelsight-browser-") as directory:
        root = Path(directory)
        settings.DATABASES["default"]["NAME"] = str(root / "browser.sqlite3")
        settings.MEDIA_ROOT = root / "drafts"
        settings.REFERENCE_ROOT = root / "evidence"
        settings.REFERENCE_ROOT.mkdir()
        settings.ALLOWED_HOSTS = ["localhost", "127.0.0.1"]
        django.setup()
        from django.core.management import call_command
        from inspection_engine import InspectionEngine
        from inspection_engine.abby_client import AbbyResponse, TokenUsage
        from inspection_engine.config import Settings
        import cv2
        import webapp.views
        import webapp.services.inspections
        from .synthetic import create
        create(root / "fixtures")
        raw = {"device": {"name": "VMR", "id": "ID01", "box": [250, 280, 750, 720],
                          "id_box": [433, 410, 533, 590], "status": "ok"},
               "upper": [{"id": f"-A01-{i}", "box": [50, 320+i*133, 200, 390+i*133], "status": "ok"} for i in range(3)],
               "lower": [{"id": f"-B01-{i}", "box": [800, 320+i*133, 950, 390+i*133], "status": "ok"} for i in range(2)],
               "unassigned": [], "rows": {"upper": "present", "lower": "present"}, "devices": 1, "issues": []}

        class SyntheticClient:
            async def complete(self, **kwargs):
                return AbbyResponse(json.dumps(raw), "stop", False, TokenUsage(), 0.001, 1, 0, True, 200)

        def synthetic_inspect(data, filename):
            result = InspectionEngine(Settings(), client=SyntheticClient()).inspect_sync(data)
            ok, encoded = cv2.imencode(".jpg", result.annotated_bgr)
            if not ok:
                raise ValueError("Synthetic annotation failed.")
            return result.to_dict(), encoded.tobytes()

        webapp.views.inspect_bytes = synthetic_inspect
        webapp.services.inspections.inspect_bytes = synthetic_inspect
        call_command("migrate", verbosity=0, interactive=False)
        if args.provision_user:
            call_command("create_user")
        print("Synthetic browser test server ready on loopback.", flush=True)
        call_command("runserver", f"127.0.0.1:{args.port}", use_reloader=False, verbosity=0)


if __name__ == "__main__":
    main()
