"""Synthetic offline planning benchmark. Run with python -m tests.benchmark_adaptive_verification."""
import json
import time

import numpy as np

from adaptive_verification import AdaptiveConfig, build_plan
from spatial_engine import analyze_spatial
from spatial_engine.images import rgb_sha256

from .spatial_helpers import dev, perception


def main():
    rows = []
    for count in (1, 8, 32):
        width, height = 1800, 500
        image = np.random.default_rng(42).integers(25, 230, (height, width, 3), dtype=np.uint8)
        devices = []
        for i in range(count):
            x = 20 + i * 54
            devices.append(dev([x, 150, x + 44, 350], f"X{i + 1}"))
        p = perception(*devices, width=width, height=height)
        p.image.sha256 = rgb_sha256(image)
        for d in p.devices:
            d.device_id.text, d.device_id.status = None, "unreadable"
        spatial = analyze_spatial(p)
        started = time.perf_counter()
        plan = build_plan(p, spatial, image, AdaptiveConfig(enabled=True))
        elapsed = time.perf_counter() - started
        plan.require_integrity()
        rows.append({"devices": count, "planning_seconds": round(elapsed, 4),
                     "targets": len(plan.targets), "selected": sum(t.decision == "verify" for t in plan.targets),
                     "planned_completions": len(plan.batches), "rois": len(plan.rois),
                     "png_bytes": sum(r.png_bytes for r in plan.rois)})
    print(json.dumps(rows, indent=2))


if __name__ == "__main__":
    main()
