"""Safe, atomic filesystem helpers for drafts and permanent references."""
from __future__ import annotations
import os
import re
import uuid
from pathlib import Path
from django.conf import settings

def _inside(root: Path, candidate: Path) -> Path:
    root = root.resolve()
    resolved = candidate.resolve()
    if resolved != root and root not in resolved.parents:
        raise ValueError("Resolved file path escapes its storage root.")
    return resolved

def draft_dir(session_key: str, draft_id: str) -> Path:
    # Session keys are opaque inputs; hash them before forming a path component.
    import hashlib
    sid = hashlib.sha256(session_key.encode("utf-8")).hexdigest()
    root = Path(settings.MEDIA_ROOT).resolve()
    path = _inside(root, root / sid / str(uuid.UUID(draft_id)))
    path.mkdir(parents=True, exist_ok=True)
    return path

def write_bytes(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        raise FileExistsError("Refusing to overwrite stored image data.")
    temp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with temp.open("xb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        # Windows rename refuses an existing destination. POSIX rename replaces it.
        if os.name == "nt":
            os.rename(temp, path)
        else:
            os.link(temp, path)
    finally:
        temp.unlink(missing_ok=True)

def draft_path(relative: str) -> Path:
    return _inside(Path(settings.MEDIA_ROOT), Path(settings.MEDIA_ROOT) / relative)

def draft_file(draft, relative: str) -> Path:
    """Resolve a draft file only inside its session-owned directory."""
    import hashlib
    root = Path(settings.MEDIA_ROOT).resolve()
    sid = hashlib.sha256(draft.session_key.encode("utf-8")).hexdigest()
    folder = root / sid / str(draft.id)
    rel = Path(relative)
    candidate = root / rel
    if rel.is_absolute() or ".." in rel.parts or candidate.parent != folder or candidate.resolve() != candidate:
        raise ValueError("Invalid draft evidence location.")
    return candidate

def safe_folder_name(value: str, fallback: str = "item") -> str:
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", value.strip()).strip("._") or fallback
    if stem.upper() in {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}:
        stem = f"_{stem}"
    return stem[:72]

def reference_path(project_name: str, project_folder_id: str, device_class: str, ref_id: str) -> Path:
    root = Path(settings.REFERENCE_ROOT).resolve()
    project_id = uuid.UUID(project_folder_id)
    reference_id = uuid.UUID(ref_id)
    project_component = f"{safe_folder_name(project_name)}__{project_id}"
    class_component = f"{safe_folder_name(device_class)}__{reference_id}"
    return _inside(root, root / project_component / class_component)

def reference_file(relative: str) -> Path:
    root = Path(settings.REFERENCE_ROOT).resolve()
    return _inside(root, root / relative)
