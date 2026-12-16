"""Inspect tracked file names and high-confidence secret patterns without printing contents."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import subprocess
import zipfile

PATTERNS = {
    "private_key": re.compile(rb"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"),
    "abby_key_assignment": re.compile(
        rb"(?im)^\s*ABBY_API_KEY\s*=\s*[\x22\x27]?([A-Za-z0-9_./+=-]{24,})"),
}
TEXT = {".py", ".js", ".json", ".md", ".txt", ".toml", ".env", ".yml", ".yaml", ".example", ".html"}
SENSITIVE = {".sqlite", ".sqlite3", ".db", ".pem", ".key"}


def scan():
    raw = subprocess.check_output(["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"])
    names = [name.decode("utf-8", "surrogateescape") for name in raw.split(b"\0") if name]
    findings, archives, extensions = [], [], Counter()

    def inspect(name, data):
        for kind, pattern in PATTERNS.items():
            if pattern.search(data):
                findings.append({"path": name, "kind": kind})

    for name in names:
        path = Path(name)
        ext = path.suffix.lower()
        extensions[ext or "(none)"] += 1
        if ext in SENSITIVE or path.name == ".env":
            findings.append({"path": name, "kind": "sensitive_filename"})
        if not path.is_file():
            continue
        if ext in TEXT and path.stat().st_size <= 1024 * 1024:
            inspect(name, path.read_bytes())
        if ext == ".zip":
            try:
                with zipfile.ZipFile(path) as archive:
                    members = archive.infolist()
                    archives.append({"path": name, "members": len(members)})
                    if len(members) > 2000:
                        findings.append({"path": name, "kind": "archive_scan_limit"})
                        continue
                    for member in members:
                        inner = Path(member.filename.replace("\\", "/"))
                        if inner.suffix.lower() in SENSITIVE or inner.name == ".env":
                            findings.append({"path": name + "!" + str(inner), "kind": "sensitive_filename"})
                        if inner.suffix.lower() in TEXT and member.file_size <= 1024 * 1024:
                            inspect(name + "!" + str(inner), archive.read(member))
            except (OSError, zipfile.BadZipFile, RuntimeError):
                findings.append({"path": name, "kind": "archive_unreadable"})
    return {"files_scanned": len(names), "extensions": dict(sorted(extensions.items())),
            "archives": archives, "findings": findings,
            "scope": "Tracked and non-ignored working-tree text and bounded ZIP contents. No Git history or entropy scan."}


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    print(json.dumps(scan(), indent=2))
