"""Quiesced SQLite and evidence snapshots. Restore only into a new directory."""
import hashlib
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import sqlite3

from django.conf import settings

VERSION = "panelsight.backup.v1"


def _digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _files(root):
    root = root.resolve()
    if not root.is_dir():
        raise ValueError("The evidence directory is unavailable.")
    for directory, subdirs, names in os.walk(root, followlinks=False):
        parent = Path(directory)
        for name in [*subdirs, *names]:
            path = parent / name
            if path.is_symlink() or path.resolve() != path:
                raise ValueError("Evidence contains a link or junction.")
        for name in names:
            path = parent / name
            if not path.is_file():
                raise ValueError("Evidence contains a non-regular file.")
            yield path


def _check_database(path):
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("SQLite integrity check failed.")


def _new_directory(destination, protected):
    destination = Path(destination).resolve()
    for item in protected:
        item = Path(item).resolve()
        if destination == item or item in destination.parents or destination in item.parents:
            raise ValueError("The destination overlaps protected storage.")
    destination.mkdir(parents=True, exist_ok=False)
    return destination


def create_backup(destination, *, quiesced=False):
    if not quiesced:
        raise ValueError("Stop all application writers and acknowledge the quiesced snapshot.")
    database = Path(settings.DATABASES["default"]["NAME"]).resolve()
    evidence = Path(settings.REFERENCE_ROOT).resolve()
    if not database.is_file() or not evidence.is_dir():
        raise ValueError("The database and evidence directory must exist.")
    target = _new_directory(destination, (database, evidence, settings.MEDIA_ROOT))
    (target / "evidence").mkdir()
    db_target = target / "database.sqlite3"
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as source:
        with closing(sqlite3.connect(db_target)) as copy:
            source.backup(copy)
    _check_database(db_target)
    entries = [{"path": "database.sqlite3", "sha256": _digest(db_target), "size": db_target.stat().st_size}]
    for source in sorted(_files(evidence)):
        relative = Path("evidence") / source.relative_to(evidence)
        target_file = target / relative
        target_file.parent.mkdir(parents=True, exist_ok=True)
        before = source.stat()
        digest = _digest(source)
        shutil.copyfile(source, target_file)
        after = source.stat()
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns) or _digest(target_file) != digest:
            raise ValueError("Evidence changed during backup. The incomplete snapshot must not be used.")
        entries.append({"path": relative.as_posix(), "sha256": digest, "size": after.st_size})
    manifest = {"schema_version": VERSION, "files": entries,
                "configuration": {"database_engine": "sqlite3", "evidence_format": "panelsight.v1"}}
    (target / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    verify_backup(target)
    return target


def verify_backup(source):
    source = Path(source).resolve()
    if not (source / "evidence").is_dir():
        raise ValueError("Backup evidence directory is missing.")
    actual = {p.relative_to(source).as_posix() for p in _files(source)}
    if "manifest.json" not in actual:
        raise ValueError("Backup manifest is missing.")
    actual.remove("manifest.json")
    manifest = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or manifest.get("schema_version") != VERSION or not isinstance(manifest.get("files"), list):
        raise ValueError("Unsupported backup manifest.")
    expected = set()
    for entry in manifest["files"]:
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
            raise ValueError("Invalid backup manifest entry.")
        name = entry["path"]
        relative = Path(name)
        if ("\\" in name or ":" in name or relative.is_absolute() or ".." in relative.parts or
                name in expected or (name != "database.sqlite3" and not name.startswith("evidence/"))):
            raise ValueError("Invalid backup manifest path.")
        if (type(entry.get("size")) is not int or entry["size"] < 0 or
                not isinstance(entry.get("sha256"), str) or len(entry["sha256"]) != 64):
            raise ValueError("Invalid backup manifest digest or size.")
        expected.add(name)
        path = source / relative
        if not path.is_file() or path.stat().st_size != entry["size"] or _digest(path) != entry["sha256"]:
            raise ValueError("Backup file integrity check failed.")
    if actual != expected or "database.sqlite3" not in expected:
        raise ValueError("Backup inventory differs from the manifest.")
    _check_database(source / "database.sqlite3")
    return manifest


def restore_backup(source, destination):
    source = Path(source).resolve()
    manifest = verify_backup(source)
    target = _new_directory(destination, (source, settings.DATABASES["default"]["NAME"],
                                         settings.REFERENCE_ROOT, settings.MEDIA_ROOT))
    (target / "evidence").mkdir()
    for entry in manifest["files"]:
        relative = Path(entry["path"])
        path = target / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / relative, path)
        if _digest(path) != entry["sha256"]:
            raise ValueError("Restored file failed integrity verification.")
    (target / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    verify_backup(target)
    return target
