"""Reproducible offline benchmarks using only synthetic data."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import io
import json
import os
import statistics
import tempfile
import time
import tracemalloc


def comparison():
    from comparison_engine.evaluation import evaluate, standard_scenarios
    result = evaluate(standard_scenarios(3))
    result.pop("per_scenario")
    return result


def image():
    from PIL import Image, ImageDraw
    from inspection_engine.config import Settings
    from inspection_engine.image_processing import load_image, preprocess
    im = Image.new("RGB", (2400, 1600), "white")
    draw = ImageDraw.Draw(im)
    for y in range(0, 1600, 15):
        draw.text((20, y), "-0012-ABCD-004", fill="black")
    buf = io.BytesIO()
    im.save(buf, "PNG")
    loaded = load_image(buf.getvalue(), settings=Settings())
    rows = []
    for side in (1024, 1536, 2048, 2400):
        for quality in (75, 85, 88, 92):
            elapsed = []
            for _ in range(3):
                start = time.perf_counter()
                prepared = preprocess(loaded, Settings(max_long_side=side, jpeg_quality=quality))
                elapsed.append((time.perf_counter() - start) * 1000)
            rows.append({"long_side": side, "quality": quality, "median_ms": round(statistics.median(elapsed), 2),
                         "bytes": len(prepared.data)})
    return {"conditions": "synthetic text, three warm runs; OCR accuracy not measured", "rows": rows}


def database(sizes):
    import django
    os.environ["DJANGO_SETTINGS_MODULE"] = "panelsight.settings"
    os.environ["PANELSIGHT_DEBUG"] = "true"
    from django.conf import settings
    from pathlib import Path
    with tempfile.TemporaryDirectory(prefix="panelsight-benchmark-") as temp:
        root = Path(temp)
        # Always replace the database before setup, even when environment settings differ.
        settings.DATABASES["default"]["NAME"] = str(root / "benchmark.sqlite3")
        settings.REFERENCE_ROOT = root / "evidence"
        settings.MEDIA_ROOT = root / "drafts"
        settings.ALLOWED_HOSTS = ["testserver", "localhost"]
        django.setup()
        from django.core.management import call_command
        from django.db import close_old_connections, connection
        from django.test import Client
        from django.urls import reverse
        from webapp.models import Project, GoldenReference, InspectionDraft, Inspection
        from webapp.services.inspections import allocate_attempt
        call_command("migrate", verbosity=0, interactive=False)
        from django.contrib.auth import get_user_model
        from django.contrib.auth.models import Group
        user = get_user_model().objects.create_user(username="benchmark-operator")
        user.groups.add(Group.objects.get_or_create(name="ADMIN")[0])
        client = Client()
        client.force_login(user)
        settings.REFERENCE_ROOT.mkdir()
        project = Project.objects.create(name="Synthetic benchmark")
        ref = GoldenReference.objects.create(project=project, device_class="Synthetic",
            admin_name="Synthetic", image_path="Images/source.png", cropped_image_path="Images/crop.png",
            annotated_image_path="Images/annotation.jpg", metadata_path="Metadata/reference.json", metadata={}, original_metadata={})
        payload = {"perception": {"upper": [{"text": f"X-{n:03}", "box_px": [n, 1, n+1, 5]} for n in range(24)],
                                  "lower": []}}
        measurements = []
        inserted = 0
        for size in sorted(set(sizes)):
            if size < 1:
                raise ValueError("Dataset size must be positive.")
            for begin in range(inserted, size, 200):
                indices = range(begin, min(size, begin+200))
                drafts = [InspectionDraft(session_key=f"synthetic-{i}", project=project, golden_reference=ref,
                          panel_id=f"P{i:06}", associate_name="Synthetic", reference_metadata_sha256="0"*64,
                          reference_image_sha256="0"*64, state="submitted") for i in indices]
                InspectionDraft.objects.bulk_create(drafts)
                Inspection.objects.bulk_create([Inspection(source_draft=d, golden_reference=ref, panel_id=d.panel_id,
                    associate_name="Synthetic", attempt_number=1, source_image_path=f"Images/{d.id}_source.png",
                    image_path=f"Images/{d.id}.png", annotated_image_path=f"Images/{d.id}_annotated.jpg",
                    metadata_path=f"Metadata/{d.id}.json", original_perception=payload, perception=payload,
                    metadata=payload, processing_status="COMPLETE", reference_metadata_sha256="0"*64,
                    reference_image_sha256="0"*64) for d in drafts])
            inserted = size
            urls = {"results": reverse("webapp:inspection_results") + f"?project={project.id}",
                    "history": reverse("webapp:history_folder", args=[project.id, ref.id, "metadata"])}
            for label, url in urls.items():
                times, peaks, queries = [], [], []
                for _ in range(3):
                    tracemalloc.start()
                    from django.test.utils import CaptureQueriesContext
                    with CaptureQueriesContext(connection) as captured:
                        start = time.perf_counter()
                        response = client.get(url)
                        elapsed = (time.perf_counter() - start) * 1000
                    _, peak = tracemalloc.get_traced_memory()
                    tracemalloc.stop()
                    if response.status_code != 200:
                        raise ValueError(f"{label} returned {response.status_code}")
                    times.append(elapsed); peaks.append(peak); queries.append(len(captured))
                measurements.append({"size": size, "page": label, "median_ms": round(statistics.median(times), 2),
                                     "max_python_peak_bytes": max(peaks), "queries": max(queries)})
        contention = []
        for users in (1, 3, 5):
            def worker(_):
                close_old_connections()
                try:
                    return [allocate_attempt(ref, f"contention-{users}") for _ in range(20)]
                finally:
                    close_old_connections()
            start, cpu = time.perf_counter(), time.process_time()
            with ThreadPoolExecutor(max_workers=users) as pool:
                values = [v for batch in pool.map(worker, range(users)) for v in batch]
            contention.append({"users": users, "allocations": len(values), "unique": len(set(values)),
                               "wall_ms": round((time.perf_counter()-start)*1000, 2),
                               "cpu_ms": round((time.process_time()-cpu)*1000, 2)})
        connection.close()
        return {"conditions": "isolated SQLite; pending records, no physical evidence or live ABBY; Python memory only",
                "pages": measurements, "attempt_allocation": contention}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=["comparison", "image", "database", "all"], default="all")
    parser.add_argument("--sizes", default="100,1000,10000")
    args = parser.parse_args()
    result = {}
    for name, function in (("comparison", comparison), ("image", image), ("database", database)):
        if args.suite in (name, "all"):
            result[name] = function([int(s) for s in args.sizes.split(",")]) if name == "database" else function()
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
