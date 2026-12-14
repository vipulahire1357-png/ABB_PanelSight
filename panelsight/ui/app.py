"""ABB PanelSight desktop application (Tkinter)."""
from __future__ import annotations

import json
import logging
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any, Optional

import numpy as np
from PIL import Image, ImageTk

from .. import __version__
from ..config import ConfigError, Settings
from ..domain.models import InspectionResult, RoiType
from ..domain.reference import GoldenReference, ReferenceError_, load_reference
from ..imaging.preprocessing import ALLOWED_EXTENSIONS, LoadedImage, load_image
from ..imaging.quality import assess_quality
from ..inspection.pipeline import InspectionPipeline, PipelineOptions
from ..inspection.review import ReviewNotAuthorized, record_review
from ..reporting.exporter import export_zip
from ..storage.db import Database, DuplicateInspectionError
from ..utils.ids import new_inspection_id
from .widgets import ImageCanvas

log = logging.getLogger("panelsight.ui")

NAVY, BG, PANEL, MUTED, RED = "#14243a", "#eef2f7", "#ffffff", "#64748b", "#FF000F"
VERDICT_BG = {"PASS": "#16865b", "FAIL": "#FF000F", "REVIEW": "#E69600", "ERROR": "#808080"}
ROI_TYPES = [t.value for t in RoiType]


def open_path(p: Path) -> None:
    try:
        if sys.platform.startswith("win"):
            os.startfile(str(p))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(p)])
        else:
            subprocess.Popen(["xdg-open", str(p)])
    except Exception as exc:
        messagebox.showerror("Open folder", f"Could not open {p}: {exc}")


class PanelSightApp:
    def __init__(self, root: tk.Tk, settings: Settings, db: Database, initial_images: Optional[list[Path]] = None):
        self.root = root
        self.s = settings
        self.db = db
        self.reference: Optional[GoldenReference] = None
        self.reference_path: Optional[Path] = None
        self.image_paths: list[Path] = []
        self.loaded: dict[Path, LoadedImage] = {}
        self.rois: dict[Path, list[dict]] = {}
        self.current = 0
        self.redraw_index: Optional[int] = None
        self.worker: Optional[threading.Thread] = None
        self.cancel_event = threading.Event()
        self.msgs: "queue.Queue[tuple]" = queue.Queue()
        self.result: Optional[InspectionResult] = None
        self._photos: list[Any] = []

        root.title(f"ABB PanelSight {__version__}")
        root.geometry("1360x860")
        root.minsize(1100, 700)
        root.configure(bg=BG)
        self._style()
        self._header()
        self.nb = ttk.Notebook(root)
        self.nb.pack(fill="both", expand=True, padx=10, pady=(6, 10))
        self._build_setup()
        self._build_prepare()
        self._build_execute()
        self._build_results()
        self._build_history()
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.after(100, self._poll)
        default_ref = settings.resolve(settings.references_dir) / "example_reference.json"
        if settings.app_mode == "demo" and default_ref.is_file():
            self.set_reference(default_ref)
        if initial_images:
            self.add_images(initial_images)

    # ------------------------------------------------------------------ layout helpers
    def _style(self) -> None:
        st = ttk.Style(self.root)
        try:
            st.theme_use("clam")
        except tk.TclError:
            pass
        st.configure(".", font=("Segoe UI", 10))
        st.configure("TNotebook.Tab", padding=(16, 8), font=("Segoe UI Semibold", 10))
        st.configure("Treeview", rowheight=26)
        st.configure("Treeview.Heading", font=("Segoe UI Semibold", 9))
        st.configure("Accent.TButton", foreground="white", background=RED)
        st.map("Accent.TButton", background=[("active", "#bd1828"), ("disabled", "#cbd5e1")])

    def _header(self) -> None:
        h = tk.Frame(self.root, bg=NAVY, height=64)
        h.pack(fill="x")
        h.pack_propagate(False)
        tk.Label(h, text="ABB", bg=NAVY, fg="#ff414d", font=("Segoe UI Black", 20)).pack(side="left", padx=(20, 8))
        tk.Label(h, text="PanelSight  |  Panel & Switchgear Visual Inspection", bg=NAVY, fg="white",
                 font=("Segoe UI Semibold", 14)).pack(side="left")
        mode = f"{self.s.app_mode.upper()}  |  provider: {self.s.vision_provider}"
        badge_bg = "#E69600" if self.s.simulated else ("#16865b" if self.s.app_mode == "production" else "#64748b")
        txt = mode + ("  |  SIMULATED RESULTS - NOT FOR RELEASE" if self.s.simulated else "")
        tk.Label(h, text=txt, bg=badge_bg, fg="white", font=("Segoe UI Semibold", 9), padx=10, pady=4).pack(
            side="right", padx=20)

    def _frame(self, title: str) -> ttk.Frame:
        f = ttk.Frame(self.nb, padding=10)
        self.nb.add(f, text=title)
        return f

    # ------------------------------------------------------------------ 1. setup
    def _build_setup(self) -> None:
        f = self._frame("1  Inspection setup")
        form = ttk.LabelFrame(f, text="Inspection", padding=10)
        form.pack(fill="x")
        self.var_insp = tk.StringVar(value=new_inspection_id())
        self.var_project = tk.StringVar(value="DEMO-PROJECT" if self.s.app_mode == "demo" else "")
        self.var_panel = tk.StringVar(value="DEMO-PANEL-01" if self.s.app_mode == "demo" else "")
        self.var_operator = tk.StringVar(value="demo.operator" if self.s.app_mode == "demo" else "")
        for r, (lbl, var) in enumerate([("Inspection ID", self.var_insp), ("Project ID", self.var_project),
                                        ("Panel ID", self.var_panel), ("Operator ID", self.var_operator)]):
            ttk.Label(form, text=lbl, width=16).grid(row=r, column=0, sticky="w", pady=3)
            ttk.Entry(form, textvariable=var, width=46).grid(row=r, column=1, sticky="w", pady=3)
        ttk.Button(form, text="New ID", command=lambda: self.var_insp.set(new_inspection_id())).grid(row=0, column=2, padx=6)

        rf = ttk.LabelFrame(f, text="Golden Reference", padding=10)
        rf.pack(fill="x", pady=8)
        self.var_ref = tk.StringVar()
        ttk.Entry(rf, textvariable=self.var_ref, width=90, state="readonly").grid(row=0, column=0, sticky="w")
        ttk.Button(rf, text="Select reference...", command=self.choose_reference).grid(row=0, column=1, padx=6)
        self.lbl_ref = ttk.Label(rf, text="No reference loaded", foreground=MUTED)
        self.lbl_ref.grid(row=1, column=0, columnspan=2, sticky="w", pady=(6, 0))

        pf = ttk.LabelFrame(f, text="Vision provider", padding=10)
        pf.pack(fill="x")
        choices = ["abby", "gemini"] if self.s.app_mode == "production" else ["mock", "abby", "gemini"]
        self.var_provider = tk.StringVar(value=self.s.vision_provider)
        ttk.Combobox(pf, textvariable=self.var_provider, values=choices, state="readonly", width=12).grid(row=0, column=0)
        ttk.Label(pf, text="Abby/Gemini credentials are read from .env. Providers never fall back to each other. "
                           "Gemini requires ALLOW_EXTERNAL_IMAGE_PROCESSING=true.", foreground=MUTED).grid(
            row=0, column=1, padx=10, sticky="w")

        imf = ttk.LabelFrame(f, text="Panel images", padding=10)
        imf.pack(fill="both", expand=True, pady=8)
        self.lst_images = tk.Listbox(imf, height=8, activestyle="none")
        self.lst_images.pack(side="left", fill="both", expand=True)
        bf = ttk.Frame(imf)
        bf.pack(side="left", fill="y", padx=8)
        ttk.Button(bf, text="Add images...", command=self.choose_images).pack(fill="x", pady=2)
        ttk.Button(bf, text="Remove selected", command=self.remove_image).pack(fill="x", pady=2)
        ttk.Button(bf, text="Load sample images", command=self.load_samples).pack(fill="x", pady=2)
        ttk.Button(bf, text="Continue to preparation  >", style="Accent.TButton",
                   command=lambda: self.nb.select(1)).pack(fill="x", pady=(16, 2))

    def choose_reference(self) -> None:
        p = filedialog.askopenfilename(title="Select Golden Reference", initialdir=str(self.s.resolve(self.s.references_dir)),
                                       filetypes=[("Golden Reference JSON", "*.json")])
        if p:
            self.set_reference(Path(p))

    def set_reference(self, p: Path) -> None:
        try:
            ref = load_reference(p, self.s.app_mode)
        except ReferenceError_ as exc:
            messagebox.showerror("Golden Reference", str(exc))
            return
        self.reference, self.reference_path = ref, p
        self.var_ref.set(str(p))
        status = ref.approval.status.upper()
        warn = "" if ref.is_approved else "   (NOT APPROVED - results cannot authorize release)"
        self.lbl_ref.config(text=f"{ref.reference_id} rev {ref.revision}  |  device {ref.device.device_type} "
                                 f"{ref.device.device_id_label}  |  {len(ref.rows)} rows  |  approval: {status}  |  "
                                 f"sha256 {ref.content_hash()[:12]}{warn}",
                            foreground="#16865b" if ref.is_approved else "#b45309")

    def choose_images(self) -> None:
        exts = " ".join(f"*{e}" for e in sorted(ALLOWED_EXTENSIONS))
        ps = filedialog.askopenfilenames(title="Select panel images", initialdir=str(self.s.resolve(self.s.sample_images_dir)),
                                         filetypes=[("Images", exts), ("All files", "*.*")])
        self.add_images([Path(p) for p in ps])

    def load_samples(self) -> None:
        d = self.s.resolve(self.s.sample_images_dir)
        self.add_images(sorted(p for p in d.glob("*") if p.suffix.lower() in ALLOWED_EXTENSIONS))

    def add_images(self, paths: list[Path]) -> None:
        errors = []
        for p in paths:
            p = Path(p).resolve()
            if p in self.image_paths:
                continue
            try:
                li = load_image(p, f"preview_{len(self.image_paths) + 1:03d}", self.s.max_file_mb, self.s.max_pixels)
            except Exception as exc:
                errors.append(str(exc))
                continue
            self.image_paths.append(p)
            self.loaded[p] = li
            self.rois.setdefault(p, [])
            self.lst_images.insert("end", p.name)
        self._refresh_prep_list()
        if errors:
            messagebox.showwarning("Some images were rejected", "\n".join(errors))

    def remove_image(self) -> None:
        sel = self.lst_images.curselection()
        if not sel:
            return
        p = self.image_paths.pop(sel[0])
        self.loaded.pop(p, None)
        self.rois.pop(p, None)
        self.lst_images.delete(sel[0])
        self.current = min(self.current, max(0, len(self.image_paths) - 1))
        self._refresh_prep_list()

    # ------------------------------------------------------------------ 2. preparation
    def _build_prepare(self) -> None:
        f = self._frame("2  Image preparation")
        left = ttk.Frame(f, width=220)
        left.pack(side="left", fill="y")
        ttk.Label(left, text="Images").pack(anchor="w")
        self.lst_prep = tk.Listbox(left, height=10, exportselection=False, activestyle="none")
        self.lst_prep.pack(fill="x")
        self.lst_prep.bind("<<ListboxSelect>>", lambda e: self._select_image(self.lst_prep.curselection()[0])
                           if self.lst_prep.curselection() else None)
        nav = ttk.Frame(left)
        nav.pack(fill="x", pady=4)
        ttk.Button(nav, text="< Prev", command=lambda: self._select_image(self.current - 1)).pack(side="left", expand=True, fill="x")
        ttk.Button(nav, text="Next >", command=lambda: self._select_image(self.current + 1)).pack(side="left", expand=True, fill="x")
        ttk.Label(left, text="Image quality").pack(anchor="w", pady=(10, 0))
        self.lbl_quality = tk.Label(left, text="-", justify="left", anchor="w", wraplength=210, bg=BG, fg=NAVY)
        self.lbl_quality.pack(fill="x")
        ttk.Label(left, text="Help", foreground=MUTED).pack(anchor="w", pady=(14, 0))
        tk.Label(left, text="Left-drag: draw ROI of selected type\nWheel: zoom   Right-drag: pan\n"
                            "Ferrule ROIs inside a row ROI become manual candidates.",
                 justify="left", bg=BG, fg=MUTED, wraplength=210).pack(anchor="w")

        center = ttk.Frame(f)
        center.pack(side="left", fill="both", expand=True, padx=8)
        tb = ttk.Frame(center)
        tb.pack(fill="x", pady=(0, 4))
        ttk.Label(tb, text="ROI type").pack(side="left")
        self.var_roi_type = tk.StringVar(value="upper_terminal_row")
        ttk.Combobox(tb, textvariable=self.var_roi_type, values=ROI_TYPES, state="readonly", width=20).pack(side="left", padx=4)
        ttk.Button(tb, text="Auto-propose ROIs", command=self.auto_propose).pack(side="left", padx=2)
        ttk.Button(tb, text="Fit", command=lambda: self.canvas.fit()).pack(side="left", padx=2)
        ttk.Button(tb, text="Preview Set-of-Mark", command=self.preview_som).pack(side="left", padx=2)
        self.canvas = ImageCanvas(center, on_roi_drawn=self._roi_drawn)
        self.canvas.pack(fill="both", expand=True)

        right = ttk.Frame(f, width=330)
        right.pack(side="left", fill="y")
        ttk.Label(right, text="ROIs on this image").pack(anchor="w")
        self.tree_rois = ttk.Treeview(right, columns=("n", "type", "bbox", "src"), show="headings", height=16,
                                      selectmode="browse")
        for c, w in (("n", 30), ("type", 130), ("bbox", 130), ("src", 70)):
            self.tree_rois.heading(c, text=c)
            self.tree_rois.column(c, width=w, anchor="w")
        self.tree_rois.pack(fill="y", expand=True)
        self.tree_rois.bind("<<TreeviewSelect>>", self._roi_selected)
        for txt, cmd in (("Apply selected type to ROI", self.change_roi_type), ("Redraw selected ROI", self.redraw_roi),
                         ("Delete selected ROI", self.delete_roi), ("Clear all ROIs on image", self.clear_rois),
                         ("Save ROI template...", self.save_rois), ("Load ROI template...", self.load_rois)):
            ttk.Button(right, text=txt, command=cmd).pack(fill="x", pady=2)
        ttk.Button(right, text="Continue to execution  >", style="Accent.TButton",
                   command=lambda: self.nb.select(2)).pack(fill="x", pady=(12, 0))

    def _refresh_prep_list(self) -> None:
        self.lst_prep.delete(0, "end")
        for p in self.image_paths:
            self.lst_prep.insert("end", f"{p.name}  ({len(self.rois.get(p, []))} ROI)")
        if self.image_paths:
            self._select_image(self.current)
        else:
            self.canvas.set_image(None)
            self._refresh_roi_tree()

    def _cur_path(self) -> Optional[Path]:
        return self.image_paths[self.current] if self.image_paths else None

    def _select_image(self, idx: int) -> None:
        if not self.image_paths:
            return
        self.current = max(0, min(len(self.image_paths) - 1, idx))
        p = self._cur_path()
        self.lst_prep.selection_clear(0, "end")
        self.lst_prep.selection_set(self.current)
        self.canvas.set_image(self.loaded[p].rgb, self.rois[p])
        self.root.after(50, self.canvas.fit)
        q = assess_quality(self.loaded[p].rgb, self.s.min_image_side)
        txt = f"{q.width_px} x {q.height_px} px\nsharpness {q.blur_score:.0f}\nglare {q.glare_ratio:.1%}\n" \
              f"brightness {q.mean_brightness:.0f}\n"
        txt += ("\n".join("WARNING " + w for w in q.warnings)) if q.warnings else "No quality warnings"
        self.lbl_quality.config(text=txt, fg="#b45309" if q.warnings else "#16865b")
        self._refresh_roi_tree()

    def _refresh_roi_tree(self) -> None:
        self.tree_rois.delete(*self.tree_rois.get_children())
        p = self._cur_path()
        for i, r in enumerate(self.rois.get(p, []) if p else []):
            self.tree_rois.insert("", "end", iid=str(i), values=(i + 1, r["roi_type"], str(r["bbox"]), r.get("source", "manual")))
        if p:
            self.lst_prep.delete(self.current)
            self.lst_prep.insert(self.current, f"{p.name}  ({len(self.rois[p])} ROI)")
            self.lst_prep.selection_set(self.current)

    def _roi_drawn(self, bbox: list[int]) -> None:
        p = self._cur_path()
        if p is None:
            return
        if self.redraw_index is not None and self.redraw_index < len(self.rois[p]):
            self.rois[p][self.redraw_index]["bbox"] = bbox
            self.rois[p][self.redraw_index]["source"] = "manual"
            self.redraw_index = None
        else:
            self.rois[p].append({"roi_type": self.var_roi_type.get(), "bbox": bbox, "source": "manual"})
        self.canvas.rois = self.rois[p]
        self._refresh_roi_tree()

    def _roi_selected(self, _e=None) -> None:
        sel = self.tree_rois.selection()
        self.canvas.selected = int(sel[0]) if sel else None
        self.canvas.render()

    def _sel_roi(self) -> Optional[int]:
        sel = self.tree_rois.selection()
        if not sel:
            messagebox.showinfo("ROI", "Select an ROI in the list first.")
            return None
        return int(sel[0])

    def change_roi_type(self) -> None:
        i = self._sel_roi()
        if i is not None:
            self.rois[self._cur_path()][i]["roi_type"] = self.var_roi_type.get()
            self._refresh_roi_tree()
            self.canvas.render()

    def redraw_roi(self) -> None:
        i = self._sel_roi()
        if i is not None:
            self.redraw_index = i
            messagebox.showinfo("Redraw ROI", f"Draw the new rectangle for ROI {i + 1} on the image.")

    def delete_roi(self) -> None:
        i = self._sel_roi()
        if i is not None:
            del self.rois[self._cur_path()][i]
            self.canvas.selected = None
            self._refresh_roi_tree()
            self.canvas.render()

    def clear_rois(self) -> None:
        p = self._cur_path()
        if p and self.rois[p] and messagebox.askyesno("Clear ROIs", "Remove all ROIs on this image?"):
            self.rois[p].clear()
            self._refresh_roi_tree()
            self.canvas.render()

    def auto_propose(self) -> None:
        p = self._cur_path()
        if p is None:
            return
        pl = InspectionPipeline(self.s)
        props = pl.auto_rois(self.loaded[p])
        if not props:
            messagebox.showwarning("Auto-propose", "No reliable ROI geometry found. Draw ROIs manually.")
            return
        if self.rois[p] and not messagebox.askyesno("Auto-propose", "Replace existing ROIs on this image?"):
            return
        self.rois[p] = [{"roi_type": r.roi_type.value, "bbox": r.bbox_xyxy_px, "source": "auto_opencv"} for r in props]
        self.canvas.rois = self.rois[p]
        self._refresh_roi_tree()
        self.canvas.render()
        messagebox.showinfo("Auto-propose", f"{len(props)} ROI proposals added. Verify and correct them before inspection.")

    def save_rois(self) -> None:
        p = self._cur_path()
        if not p:
            return
        dest = filedialog.asksaveasfilename(defaultextension=".json", filetypes=[("ROI template", "*.json")])
        if dest:
            Path(dest).write_text(json.dumps({"rois": self.rois[p]}, indent=2), encoding="utf-8")

    def load_rois(self) -> None:
        p = self._cur_path()
        if not p:
            return
        src = filedialog.askopenfilename(filetypes=[("ROI template", "*.json")])
        if not src:
            return
        try:
            data = json.loads(Path(src).read_text(encoding="utf-8"))
            rois = [{"roi_type": RoiType(r["roi_type"]).value, "bbox": [int(v) for v in r["bbox"]][:4],
                     "source": "template"} for r in data["rois"]]
        except Exception as exc:
            messagebox.showerror("ROI template", f"Invalid template: {exc}")
            return
        self.rois[p] = rois
        self.canvas.rois = rois
        self._refresh_roi_tree()
        self.canvas.render()

    def _roi_specs(self) -> list[dict]:
        return [{"image_index": i, "roi_type": r["roi_type"], "bbox": r["bbox"], "source": r.get("source", "manual")}
                for i, p in enumerate(self.image_paths) for r in self.rois.get(p, [])]

    def _settings_for_run(self) -> Settings:
        s = self.s.model_copy(update={"vision_provider": self.var_provider.get()})
        s = Settings(**s.model_dump())  # re-validate (production safety rules)
        s.require_provider_ready()
        return s

    def _validate_inputs(self) -> Optional[str]:
        if self.reference is None:
            return "Select a Golden Reference."
        if not self.image_paths:
            return "Add at least one panel image."
        if not any(self.rois.get(p) for p in self.image_paths):
            return "Define ROIs (draw them or use Auto-propose) on at least one image."
        for v, n in ((self.var_operator, "Operator ID"), (self.var_project, "Project ID"), (self.var_panel, "Panel ID"),
                     (self.var_insp, "Inspection ID")):
            if not v.get().strip():
                return f"{n} is required."
        return None

    def preview_som(self) -> None:
        err = self._validate_inputs()
        if err:
            messagebox.showwarning("Preview", err)
            return
        try:
            pl = InspectionPipeline(self.s)
            prep = pl.prepare(self.image_paths, self.reference, self.var_operator.get(), self.var_project.get(),
                              self.var_panel.get(), self.var_insp.get(), self._roi_specs())
        except Exception as exc:
            messagebox.showerror("Preview", str(exc))
            return
        win = tk.Toplevel(self.root)
        win.title("Set-of-Mark preview (exactly what will be sent)")
        win.geometry("1000x720")
        cv = tk.Canvas(win, bg="#1f2937")
        sb = ttk.Scrollbar(win, orient="vertical", command=cv.yview)
        cv.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        cv.pack(fill="both", expand=True)
        inner = tk.Frame(cv, bg="#1f2937")
        cv.create_window(0, 0, window=inner, anchor="nw")
        photos = []
        if not prep.crops:
            tk.Label(inner, text="No crops: ROIs contain no candidates. Add ferrule ROIs manually.", fg="white",
                     bg="#1f2937").pack()
        for pc in prep.crops:
            rec = pc.record
            img = Image.fromarray(pc.marked_rgb if pc.marked_rgb is not None else pc.crop_rgb)
            img.thumbnail((940, 420))
            ph = ImageTk.PhotoImage(img)
            photos.append(ph)
            mapping = ", ".join(f"[{m.mark}]={m.candidate_id}" for m in rec.marks)
            tk.Label(inner, text=f"{rec.crop_id} | {rec.roi_type} | {prep.image(rec.source_image_id).file_name} | "
                                 f"bbox {rec.bbox_xyxy_px} | {mapping}", fg="white", bg="#1f2937",
                     wraplength=940, justify="left").pack(anchor="w", padx=8, pady=(10, 2))
            tk.Label(inner, image=ph, bg="#1f2937").pack(anchor="w", padx=8)
        inner.update_idletasks()
        cv.configure(scrollregion=cv.bbox("all"))
        win._photos = photos  # keep references

    # ------------------------------------------------------------------ 3. execution
    def _build_execute(self) -> None:
        f = self._frame("3  Inspection execution")
        top = ttk.Frame(f)
        top.pack(fill="x")
        self.btn_start = ttk.Button(top, text="Start inspection", style="Accent.TButton", command=self.start)
        self.btn_start.pack(side="left")
        self.btn_cancel = ttk.Button(top, text="Cancel inspection", command=self.cancel, state="disabled")
        self.btn_cancel.pack(side="left", padx=8)
        self.lbl_stage = ttk.Label(top, text="Idle", font=("Segoe UI Semibold", 11))
        self.lbl_stage.pack(side="left", padx=16)
        self.pbar = ttk.Progressbar(f, mode="determinate", maximum=100)
        self.pbar.pack(fill="x", pady=10)
        self.lbl_counts = ttk.Label(f, text="Completed 0 / pending 0 crops")
        self.lbl_counts.pack(anchor="w")
        ttk.Label(f, text="Activity log").pack(anchor="w", pady=(10, 0))
        self.txt_log = tk.Text(f, height=20, state="disabled", bg="#0f172a", fg="#e2e8f0", font=("Consolas", 9))
        self.txt_log.pack(fill="both", expand=True)

    def _log(self, msg: str) -> None:
        self.txt_log.configure(state="normal")
        self.txt_log.insert("end", msg + "\n")
        self.txt_log.see("end")
        self.txt_log.configure(state="disabled")

    def start(self) -> None:
        if self.worker and self.worker.is_alive():
            return
        err = self._validate_inputs()
        if err:
            messagebox.showwarning("Cannot start", err)
            return
        try:
            s = self._settings_for_run()
        except (ConfigError, ValueError) as exc:
            messagebox.showerror("Provider configuration", str(exc))
            return
        self.cancel_event = threading.Event()
        self.btn_start.config(state="disabled")
        self.btn_cancel.config(state="normal")
        self.pbar.config(value=0)
        self._log(f"Starting {self.var_insp.get()} with provider={s.vision_provider} ...")
        args = (s, list(self.image_paths), self.reference, self.var_operator.get().strip(), self.var_project.get().strip(),
                self.var_panel.get().strip(), self.var_insp.get().strip(), self._roi_specs())
        self.worker = threading.Thread(target=self._work, args=args, daemon=True)
        self.worker.start()

    def _work(self, s, paths, ref, operator, project, panel, insp_id, rois) -> None:
        try:
            self.msgs.put(("progress", "Loading images and building crops", 0, 1))
            pl = InspectionPipeline(s, db=self.db)
            prep = pl.prepare(paths, ref, operator, project, panel, insp_id, rois, PipelineOptions.from_settings(s))
            if prep.load_errors:
                self.msgs.put(("log", "Image warnings: " + "; ".join(prep.load_errors)))
            self.msgs.put(("log", f"{len(prep.rois)} ROIs, {len(prep.candidates)} candidates, {len(prep.crops)} crops"))
            res = pl.run(prep, self.cancel_event, lambda st, d, t: self.msgs.put(("progress", st, d, t)))
            self.msgs.put(("done", res))
        except DuplicateInspectionError as exc:
            self.msgs.put(("error", str(exc)))
        except Exception as exc:
            log.exception("inspection failed")
            self.msgs.put(("error", f"{type(exc).__name__}: {exc}"))

    def cancel(self) -> None:
        if self.worker and self.worker.is_alive():
            self.cancel_event.set()
            self._log("Cancellation requested; waiting for in-flight requests to stop ...")

    def _poll(self) -> None:
        try:
            while True:
                m = self.msgs.get_nowait()
                if m[0] == "progress":
                    _, stage, d, t = m
                    self.lbl_stage.config(text=stage)
                    self.pbar.config(value=(100 * d / t) if t else 0)
                    self.lbl_counts.config(text=f"Completed {d} / pending {max(0, t - d)} crops")
                    self._log(f"[{d}/{t}] {stage}")
                elif m[0] == "log":
                    self._log(m[1])
                elif m[0] == "done":
                    self._finish()
                    res: InspectionResult = m[1]
                    self._log(f"Finished: {res.verdict.value} ({res.execution_state.value}). Output: {res.output_dir}")
                    self.show_result(res)
                    self.var_insp.set(new_inspection_id())
                    self.refresh_history()
                elif m[0] == "error":
                    self._finish()
                    self.lbl_stage.config(text="Error")
                    self._log("ERROR: " + m[1])
                    messagebox.showerror("Inspection error", m[1])
        except queue.Empty:
            pass
        self.root.after(100, self._poll)

    def _finish(self) -> None:
        self.btn_start.config(state="normal")
        self.btn_cancel.config(state="disabled")

    # ------------------------------------------------------------------ 4. results
    def _build_results(self) -> None:
        f = self._frame("4  Inspection results")
        self.lbl_verdict = tk.Label(f, text="No result", bg="#808080", fg="white", font=("Segoe UI Black", 18), pady=8)
        self.lbl_verdict.pack(fill="x")
        self.lbl_reasons = tk.Label(f, text="", bg=BG, fg=NAVY, justify="left", anchor="w", wraplength=1250)
        self.lbl_reasons.pack(fill="x", pady=4)
        body = ttk.PanedWindow(f, orient="horizontal")
        body.pack(fill="both", expand=True)
        lf = ttk.Frame(body)
        body.add(lf, weight=3)
        sel = ttk.Frame(lf)
        sel.pack(fill="x")
        ttk.Label(sel, text="Annotated image").pack(side="left")
        self.var_annot = tk.StringVar()
        self.cmb_annot = ttk.Combobox(sel, textvariable=self.var_annot, state="readonly", width=50)
        self.cmb_annot.pack(side="left", padx=6)
        self.cmb_annot.bind("<<ComboboxSelected>>", lambda e: self._show_annot())
        self.res_canvas = ImageCanvas(lf)
        self.res_canvas.draw_enabled = False
        self.res_canvas.pack(fill="both", expand=True)
        rf = ttk.Frame(body)
        body.add(rf, weight=4)
        tabs = ttk.Notebook(rf)
        tabs.pack(fill="both", expand=True)
        self.tree_checks = self._tree(tabs, "Ferrule & terminal checks",
                                      [("row", 60), ("pos", 40), ("terminal", 60), ("type", 120), ("expected", 140),
                                       ("detected", 160), ("result", 80), ("issues", 200)])
        self.tree_device = self._tree(tabs, "Device identity", [("check", 120), ("expected", 140), ("detected", 160),
                                                               ("result", 90), ("issues", 220)])
        self.tree_issues = self._tree(tabs, "Issues / review items", [("severity", 70), ("code", 200), ("message", 520)])
        self.tree_issues.bind("<<TreeviewSelect>>", self._issue_selected)
        ev = ttk.Frame(tabs, padding=6)
        tabs.add(ev, text="Evidence preview")
        self.lbl_evidence = tk.Label(ev, text="Select an issue to preview evidence", bg=BG)
        self.lbl_evidence.pack(fill="both", expand=True)
        self.evidence_tab = ev
        self.result_tabs = tabs
        rv = ttk.Frame(tabs, padding=8)
        tabs.add(rv, text="Human review")
        ttk.Label(rv, text="Reviewer ID").grid(row=0, column=0, sticky="w")
        self.var_reviewer = tk.StringVar()
        ttk.Entry(rv, textvariable=self.var_reviewer, width=30).grid(row=0, column=1, sticky="w")
        ttk.Label(rv, text="Disposition").grid(row=1, column=0, sticky="w")
        self.var_disp = tk.StringVar(value="RECAPTURE_REQUIRED")
        ttk.Combobox(rv, textvariable=self.var_disp, state="readonly", width=28,
                     values=["ACCEPT", "REJECT", "REWORK_AND_REINSPECT", "RECAPTURE_REQUIRED"]).grid(row=1, column=1, sticky="w")
        ttk.Label(rv, text="Reason").grid(row=2, column=0, sticky="nw")
        self.txt_reason = tk.Text(rv, height=4, width=60)
        self.txt_reason.grid(row=2, column=1, sticky="w", pady=4)
        ttk.Button(rv, text="Record review (append-only)", command=self.add_review).grid(row=3, column=1, sticky="w")
        self.lst_reviews = tk.Listbox(rv, height=6, width=100)
        self.lst_reviews.grid(row=4, column=0, columnspan=2, sticky="we", pady=8)
        ttk.Label(rv, text="Reviews never change the automated verdict. Only reviewers listed in AUTHORIZED_REVIEWERS "
                           "are marked authorized; simulated inspections can never be authorized.",
                  foreground=MUTED, wraplength=600).grid(row=5, column=0, columnspan=2, sticky="w")
        bf = ttk.Frame(f)
        bf.pack(fill="x", pady=4)
        ttk.Button(bf, text="Open output folder", command=lambda: self.result and self.result.output_dir and
                   open_path(Path(self.result.output_dir))).pack(side="left")
        ttk.Button(bf, text="Export inspection ZIP", command=lambda: self.export(self.result)).pack(side="left", padx=6)

    def _tree(self, nb: ttk.Notebook, title: str, cols: list[tuple[str, int]]) -> ttk.Treeview:
        fr = ttk.Frame(nb)
        nb.add(fr, text=title)
        t = ttk.Treeview(fr, columns=[c for c, _ in cols], show="headings")
        for c, w in cols:
            t.heading(c, text=c)
            t.column(c, width=w, anchor="w")
        sb = ttk.Scrollbar(fr, orient="vertical", command=t.yview)
        t.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        t.pack(fill="both", expand=True)
        for tag, col in (("MATCH", "#dcfce7"), ("MISMATCH", "#fee2e2"), ("REVIEW", "#fef3c7"), ("NOT_EVALUATED", "#e5e7eb"),
                         ("FAIL", "#fee2e2"), ("ERROR", "#e5e7eb"), ("INFO", "#ffffff")):
            t.tag_configure(tag, background=col)
        return t

    def show_result(self, res: InspectionResult) -> None:
        self.result = res
        v = res.verdict.value
        extra = "" if res.release_authorized else "   (not a release authorization)"
        sim = "   SIMULATED" if res.simulated else ""
        self.lbl_verdict.config(text=f"{v}{sim}   |   {res.inspection_id}{extra}", bg=VERDICT_BG[v])
        self.lbl_reasons.config(text=f"Execution: {res.execution_state.value}  |  Reference {res.reference_id} rev "
                                     f"{res.reference_revision}  |  Provider {res.provider}/{res.model}\n"
                                     + "\n".join(res.verdict_reasons))
        for t in (self.tree_checks, self.tree_device, self.tree_issues):
            t.delete(*t.get_children())
        for c in res.checks:
            codes = ", ".join(x.value for x in c.issue_codes)
            if c.check_type in ("device_type", "device_id", "coverage", "reference_approval"):
                self.tree_device.insert("", "end", values=(c.check_type, c.expected or "", c.detected or "", c.result, codes),
                                        tags=(c.result,))
            else:
                self.tree_checks.insert("", "end", values=(c.row_id or "", c.position or "", c.terminal_id or "",
                                                           c.check_type, c.expected or "", c.detected or "", c.result,
                                                           codes), tags=(c.result,))
        order = {"FAIL": 0, "ERROR": 1, "REVIEW": 2, "INFO": 3}
        self._issue_files: dict[str, Optional[str]] = {}
        for n, i in enumerate(sorted(res.issues, key=lambda i: order[i.severity.value])):
            iid = f"iss{n}"
            self.tree_issues.insert("", "end", iid=iid, values=(i.severity.value, i.code.value, i.message),
                                    tags=(i.severity.value,))
            self._issue_files[iid] = next((e.file for e in i.evidence if e.file), None)
        files = []
        if res.output_dir and (Path(res.output_dir) / "annotated_images").is_dir():
            files = sorted(p.name for p in (Path(res.output_dir) / "annotated_images").glob("*"))
        self.cmb_annot.config(values=files)
        self.var_annot.set(files[0] if files else "")
        self._show_annot()
        self._refresh_reviews()
        self.nb.select(3)

    def _show_annot(self) -> None:
        if not (self.result and self.result.output_dir and self.var_annot.get()):
            self.res_canvas.set_image(None)
            return
        p = Path(self.result.output_dir) / "annotated_images" / self.var_annot.get()
        try:
            with Image.open(p) as im:
                self.res_canvas.set_image(np.array(im.convert("RGB")))
            self.root.after(50, self.res_canvas.fit)
        except Exception as exc:
            self.res_canvas.set_image(None)
            log.warning("cannot show annotated image: %s", exc)

    def _issue_selected(self, _e=None) -> None:
        sel = self.tree_issues.selection()
        if not sel or not self.result or not self.result.output_dir:
            return
        f = self._issue_files.get(sel[0])
        if not f:
            self.lbl_evidence.config(image="", text="No image evidence for this issue")
            return
        try:
            with Image.open(Path(self.result.output_dir) / f) as im:
                im = im.convert("RGB")
                im.thumbnail((700, 500))
                ph = ImageTk.PhotoImage(im)
            self._photos = [ph]
            self.lbl_evidence.config(image=ph, text="")
            self.result_tabs.select(self.evidence_tab)
        except Exception as exc:
            self.lbl_evidence.config(image="", text=f"Evidence unavailable: {exc}")

    def _refresh_reviews(self) -> None:
        self.lst_reviews.delete(0, "end")
        if not self.result:
            return
        for r in self.db.list_reviews(self.result.inspection_id):
            self.lst_reviews.insert("end", f"{r.reviewed_at}  {r.reviewer_id}  {r.disposition}  "
                                           f"{'AUTHORIZED' if r.authorized else 'not authorized'}"
                                           f"{'  SIMULATED' if r.simulated else ''}  - {r.reason}")

    def add_review(self) -> None:
        if not self.result:
            messagebox.showinfo("Review", "Open an inspection result first.")
            return
        reason = self.txt_reason.get("1.0", "end").strip()
        try:
            rv = record_review(self.db, self.s, self.result.inspection_id, self.var_reviewer.get(), reason,
                               self.var_disp.get())
        except (ReviewNotAuthorized, ValueError, KeyError) as exc:
            messagebox.showerror("Review", str(exc))
            return
        self.txt_reason.delete("1.0", "end")
        self._refresh_reviews()
        self.refresh_history()
        messagebox.showinfo("Review", f"Review {rv.review_id} recorded ({'authorized' if rv.authorized else 'not authorized'}).")

    def export(self, res: Optional[InspectionResult]) -> None:
        if not res or not res.output_dir:
            messagebox.showinfo("Export", "No inspection output available.")
            return
        try:
            z = export_zip(Path(res.output_dir))
        except Exception as exc:
            messagebox.showerror("Export", str(exc))
            return
        messagebox.showinfo("Export", f"ZIP created:\n{z}")

    # ------------------------------------------------------------------ 5. history
    def _build_history(self) -> None:
        f = self._frame("5  Inspection history")
        flt = ttk.Frame(f)
        flt.pack(fill="x")
        self.var_h_text, self.var_h_from, self.var_h_to = tk.StringVar(), tk.StringVar(), tk.StringVar()
        for lbl, var, w in (("ID / project / panel / operator", self.var_h_text, 28), ("From (YYYY-MM-DD)", self.var_h_from, 12),
                            ("To (YYYY-MM-DD)", self.var_h_to, 12)):
            ttk.Label(flt, text=lbl).pack(side="left", padx=(0, 4))
            ttk.Entry(flt, textvariable=var, width=w).pack(side="left", padx=(0, 12))
        ttk.Button(flt, text="Search", command=self.refresh_history).pack(side="left")
        cols = [("inspection_id", 220), ("created_at", 160), ("operator_id", 110), ("project_id", 110), ("panel_id", 110),
                ("reference", 110), ("provider", 70), ("verdict", 70), ("state", 160), ("review", 180)]
        self.tree_hist = ttk.Treeview(f, columns=[c for c, _ in cols], show="headings")
        for c, w in cols:
            self.tree_hist.heading(c, text=c)
            self.tree_hist.column(c, width=w, anchor="w")
        for tag, col in (("PASS", "#dcfce7"), ("FAIL", "#fee2e2"), ("REVIEW", "#fef3c7"), ("ERROR", "#e5e7eb")):
            self.tree_hist.tag_configure(tag, background=col)
        self.tree_hist.pack(fill="both", expand=True, pady=6)
        self.tree_hist.bind("<Double-1>", lambda e: self.view_history())
        bf = ttk.Frame(f)
        bf.pack(fill="x")
        ttk.Button(bf, text="View result", command=self.view_history).pack(side="left")
        ttk.Button(bf, text="Export ZIP", command=lambda: self.export(self._hist_result())).pack(side="left", padx=6)
        ttk.Button(bf, text="Open folder", command=lambda: (r := self._hist_result()) and r.output_dir and
                   open_path(Path(r.output_dir))).pack(side="left")
        self.refresh_history()

    def refresh_history(self) -> None:
        self.tree_hist.delete(*self.tree_hist.get_children())
        try:
            rows = self.db.list_inspections(self.var_h_text.get().strip(), self.var_h_from.get().strip(),
                                            self.var_h_to.get().strip())
        except Exception as exc:
            messagebox.showerror("History", str(exc))
            return
        for r in rows:
            prov = r["provider"] + (" (sim)" if r["simulated"] else "")
            self.tree_hist.insert("", "end", iid=r["inspection_id"], tags=(r["verdict"],), values=(
                r["inspection_id"], r["created_at"], r["operator_id"], r["project_id"], r["panel_id"],
                f"{r['reference_id']} r{r['reference_revision']}", prov, r["verdict"], r["execution_state"],
                r["latest_review"]))

    def _hist_result(self) -> Optional[InspectionResult]:
        sel = self.tree_hist.selection()
        if not sel:
            messagebox.showinfo("History", "Select an inspection first.")
            return None
        return self.db.load_result(sel[0])

    def view_history(self) -> None:
        r = self._hist_result()
        if r:
            self.show_result(r)

    # ------------------------------------------------------------------ shutdown
    def on_close(self) -> None:
        if self.worker and self.worker.is_alive():
            if not messagebox.askyesno("Exit", "An inspection is running. Cancel it and exit?"):
                return
            self.cancel_event.set()
            self.worker.join(timeout=10)
        self.root.destroy()


def run_app(settings: Settings, db: Database, initial_images: Optional[list[Path]] = None) -> None:
    root = tk.Tk()
    PanelSightApp(root, settings, db, initial_images)
    root.mainloop()
