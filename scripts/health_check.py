"""Offline installation health check. Never contacts any API and never uploads images.
Usage: python scripts/health_check.py [--live]   (--live performs ONE text-only connectivity request)"""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def run_health(settings) -> int:
    ok = True

    def line(name, good, detail=""):
        nonlocal ok
        ok &= bool(good)
        print(f"  [{'OK' if good else 'FAIL'}] {name}{(' - ' + detail) if detail else ''}")

    print(f"ABB PanelSight health check ({settings.app_mode} mode, provider={settings.vision_provider})")
    v = sys.version_info
    line("Python version", v >= (3, 10), f"{v.major}.{v.minor}.{v.micro} (3.11 recommended)")
    for mod in ("cv2", "PIL", "pydantic", "httpx", "numpy", "dotenv", "tkinter"):
        try:
            m = importlib.import_module(mod)
            line(f"import {mod}", True, getattr(m, "__version__", ""))
        except Exception as exc:
            line(f"import {mod}", False, str(exc))
    try:
        importlib.import_module("google.genai")
        print("  [OK] import google.genai (native Gemini provider available)")
    except Exception:
        print("  [INFO] google-genai not installed (only needed for VISION_PROVIDER=gemini)")
        if settings.vision_provider == "gemini":
            line("google-genai required for gemini", False)
    from panelsight.storage.db import Database
    try:
        db = Database(settings.resolve(settings.db_path))
        line("SQLite database", True, f"schema v{db.schema_version()} at {settings.db_path}")
    except Exception as exc:
        line("SQLite database", False, str(exc))
    from panelsight.domain.reference import load_reference
    ex = settings.resolve(settings.references_dir) / "example_reference.json"
    try:
        r = load_reference(ex, "demo")
        line("Example reference", True, f"{r.reference_id} rev {r.revision} ({r.approval.status})")
    except Exception as exc:
        line("Example reference", False, str(exc))
    samples = list(settings.resolve(settings.sample_images_dir).glob("*.png"))
    line("Synthetic sample images", len(samples) >= 3, f"{len(samples)} found")
    for d in (settings.output_dir, settings.data_dir):
        p = settings.resolve(d)
        try:
            p.mkdir(parents=True, exist_ok=True)
            t = p / ".write_test"
            t.write_text("x")
            t.unlink()
            line(f"writable {d}", True)
        except Exception as exc:
            line(f"writable {d}", False, str(exc))
    try:
        settings.require_provider_ready()
        line("Provider configuration", True, settings.vision_provider)
    except Exception as exc:
        line("Provider configuration", False, str(exc))
    print("RESULT:", "HEALTHY" if ok else "PROBLEMS FOUND")
    return 0 if ok else 1


async def _live_check(settings) -> None:
    """Optional: one TEXT-ONLY request (no images) to confirm endpoint/auth/model."""
    import httpx
    if settings.vision_provider != "abby":
        print("Live check implemented for Abby only.")
        return
    key = settings.abby_api_key.get_secret_value()
    auth = f"{settings.abby_auth_scheme} {key}".strip() if settings.abby_auth_scheme else key
    async with httpx.AsyncClient(timeout=30, verify=settings.ca_bundle or settings.verify_tls) as c:
        r = await c.post(settings.abby_endpoint, headers={settings.abby_auth_header: auth},
                         json={"model": settings.abby_model, "max_tokens": 5,
                               "messages": [{"role": "user", "content": "Reply with OK."}]})
        print("Live Abby check: HTTP", r.status_code)


if __name__ == "__main__":
    from panelsight.config import load_settings
    s = load_settings()
    s.ensure_dirs()
    code = run_health(s)
    if "--live" in sys.argv:
        import asyncio
        asyncio.run(_live_check(s))
    sys.exit(code)
