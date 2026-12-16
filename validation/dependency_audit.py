"""Check installed public runtime packages against PyPI advisory metadata."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from importlib.metadata import PackageNotFoundError, version
import json
from urllib.request import Request, urlopen

# Explicit public allowlist prevents disclosure of private package names.
PACKAGES = (
    "Django", "asgiref", "sqlparse", "httpx", "httpcore", "anyio", "certifi", "idna", "h11",
    "pydantic", "pydantic-core", "annotated-types", "typing-extensions", "typing-inspection",
    "numpy", "opencv-python-headless", "Pillow", "python-dotenv", "waitress",
)


def check(name):
    try:
        installed = version(name)
    except PackageNotFoundError:
        return {"package": name, "state": "not_installed"}
    try:
        url = f"https://pypi.org/pypi/{name}/{installed}/json"
        with urlopen(Request(url, headers={"User-Agent": "PanelSight-dependency-audit/1"}), timeout=15) as response:
            data = json.load(response)
        return {"package": name, "version": installed, "state": "checked",
                "advisories": [{"id": item.get("id"), "fixed_in": item.get("fixed_in", [])}
                               for item in data.get("vulnerabilities", [])]}
    except (OSError, ValueError, TypeError):
        return {"package": name, "version": installed, "state": "unavailable"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--online", action="store_true", help="Allow public PyPI metadata requests.")
    args = parser.parse_args()
    if not args.online:
        parser.error("Use --online to query public package metadata.")
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(check, PACKAGES))
    print(json.dumps({"source": "PyPI release advisory metadata", "packages": results}, indent=2))
    if any(r["state"] != "checked" or r.get("advisories") for r in results):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
