"""GUI smoke test. Runs only when a display is available (Windows desktop, or Linux with Xvfb)."""
import os
import sys
import time

import pytest

tk = pytest.importorskip("tkinter")


def _display_ok():
    if sys.platform.startswith("win"):
        return True
    return bool(os.environ.get("DISPLAY"))


pytestmark = pytest.mark.skipif(not _display_ok(), reason="no display available")


def test_full_gui_workflow(tmp_path, monkeypatch):
    from tkinter import messagebox
    from panelsight.storage.db import Database
    from panelsight.ui.app import PanelSightApp
    from tests.conftest import SAMPLES, make_settings
    monkeypatch.setattr(messagebox, "showinfo", lambda *a, **k: None)
    monkeypatch.setattr(messagebox, "showwarning", lambda *a, **k: None)
    errors = []
    monkeypatch.setattr(messagebox, "showerror", lambda *a, **k: errors.append(a))
    monkeypatch.setattr(messagebox, "askyesno", lambda *a, **k: True)
    s = make_settings(tmp_path)
    db = Database(s.resolve(s.db_path))
    root = tk.Tk()
    try:
        app = PanelSightApp(root, s, db, [SAMPLES / "panel_mismatch.png"])
        root.update()
        assert app.reference is not None and len(app.image_paths) == 1
        app.auto_propose()
        assert len(app.rois[app.image_paths[0]]) == 4
        # manual ROI drawing + deletion through the canvas callback
        app.var_roi_type.set("general")
        app._roi_drawn([10, 10, 100, 100])
        assert len(app.rois[app.image_paths[0]]) == 5
        app.tree_rois.selection_set("4")
        app.delete_roi()
        assert len(app.rois[app.image_paths[0]]) == 4
        app.preview_som()
        root.update()
        app.start()
        t0 = time.time()
        while app.result is None and time.time() - t0 < 30:
            root.update()
            time.sleep(0.05)
        assert not errors, errors
        assert app.result is not None and app.result.verdict.value == "FAIL"
        assert app.tree_checks.get_children() and app.tree_issues.get_children()
        app.var_reviewer.set("qa.reviewer")
        app.txt_reason.insert("1.0", "Bench check confirms swap")
        app.add_review()
        assert app.lst_reviews.size() == 1
        app.refresh_history()
        assert len(app.tree_hist.get_children()) == 1
        app.tree_hist.selection_set(app.tree_hist.get_children()[0])
        app.view_history()
        app.export(app.result)
        assert list((tmp_path / "out").glob("*.zip"))
    finally:
        root.destroy()
