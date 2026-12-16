"""Exercise production WSGI startup on loopback using an isolated temporary database."""
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def main():
    with tempfile.TemporaryDirectory(prefix="panelsight-production-") as directory:
        root = Path(directory)
        (root / "evidence").mkdir()
        env = os.environ.copy()
        env.update({"DJANGO_SETTINGS_MODULE": "panelsight.production",
                    "PANELSIGHT_DJANGO_SECRET": secrets.token_urlsafe(64),
                    "PANELSIGHT_ALLOWED_HOSTS": "127.0.0.1",
                    "PANELSIGHT_DATABASE_PATH": str(root / "isolated.sqlite3"),
                    "PANELSIGHT_REFERENCE_ROOT": str(root / "evidence"),
                    "PANELSIGHT_MEDIA_ROOT": str(root / "drafts"),
                    "PANELSIGHT_TRUSTED_PROXY": "127.0.0.1",
                    "PANELSIGHT_CSRF_TRUSTED_ORIGINS": "",
                    "PANELSIGHT_HSTS_SECONDS": "0",
                    "ABBY_MODEL": "gemini-3.8-flash", "ABBY_VERIFY_SSL": "true",
                    "ABBY_STRICT_SCHEMA": "false", "ABBY_REASONING_EFFORT": "",
                    "ABBY_API_KEY": "synthetic-smoke-only"})
        subprocess.run([sys.executable, "manage.py", "migrate", "--noinput", "--verbosity", "0"],
                       env=env, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        check = subprocess.run([sys.executable, "manage.py", "check", "--deploy"],
                               env=env, capture_output=True, text=True)
        if check.returncode:
            raise SystemExit("Production deployment checks failed.")
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        proc = subprocess.Popen([sys.executable, "-m", "panelsight.server", "--port", str(port)], env=env,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        opener = build_opener(NoRedirect)

        def status(path, forwarded=False):
            req = Request(f"http://127.0.0.1:{port}{path}",
                          headers={"X-Forwarded-Proto": "https"} if forwarded else {})
            try:
                with opener.open(req, timeout=2) as response:
                    return response.status
            except HTTPError as exc:
                return exc.code

        try:
            for _ in range(100):
                try:
                    status("/health/live/", True)
                    break
                except (URLError, TimeoutError, OSError):
                    if proc.poll() is not None:
                        raise SystemExit("Production WSGI server exited during startup.")
                    time.sleep(.1)
            else:
                raise SystemExit("Production WSGI startup timed out.")
            results = {"deployment_check_exit": check.returncode,
                       "deployment_warnings": [line.strip() for line in (check.stdout + check.stderr).splitlines()
                                               if "(security.W" in line],
                       "http_redirect": status("/health/live/"),
                       "https_liveness": status("/health/live/", True),
                       "https_readiness": status("/health/ready/", True),
                       "unauthenticated_home": status("/", True),
                       "login": status("/accounts/login/", True),
                       "live_abby_calls": 0}
            if [results[k] for k in ("http_redirect", "https_liveness", "https_readiness",
                                      "unauthenticated_home", "login")] != [301, 200, 200, 302, 200]:
                raise SystemExit(1)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        def management(*arguments, environment=env):
            subprocess.run([sys.executable, "manage.py", *arguments], env=environment,
                           check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        backup, restored = root / "backup", root / "restored"
        management("audit_evidence")
        management("backup_panelsight", "--destination", str(backup), "--quiesced")
        management("restore_panelsight", "--source", str(backup), "--destination", str(restored))
        restored_env = {**env, "PANELSIGHT_DATABASE_PATH": str(restored / "database.sqlite3"),
                        "PANELSIGHT_REFERENCE_ROOT": str(restored / "evidence")}
        management("audit_evidence", environment=restored_env)
        results["backup_restore_and_audits"] = "passed on isolated empty database"
        print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
