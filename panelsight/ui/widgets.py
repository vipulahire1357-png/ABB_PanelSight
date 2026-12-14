"""Reusable Tkinter widgets: zoom/pan image canvas with ROI drawing."""
from __future__ import annotations

import tkinter as tk
from typing import Callable, Optional

import numpy as np
from PIL import Image, ImageTk

ROI_COLORS = {
    "device": "#6764f6", "device_id": "#93a1ff", "upper_terminal_row": "#FF000F", "lower_terminal_row": "#ff957e",
    "ferrule": "#16865b", "suspected_mismatch": "#E69600", "general": "#64748b",
}


class ImageCanvas(tk.Canvas):
    """Canvas showing an RGB numpy image with zoom (wheel), pan (right/middle drag) and ROI drawing (left drag)."""

    def __init__(self, master, on_roi_drawn: Optional[Callable[[list[int]], None]] = None, **kw):
        super().__init__(master, bg="#1f2937", highlightthickness=0, **kw)
        self.on_roi_drawn = on_roi_drawn
        self.rgb: Optional[np.ndarray] = None
        self.scale = 1.0
        self.ox = 0.0   # image coordinate at canvas left edge
        self.oy = 0.0
        self._photo = None
        self._drag = None
        self._pan = None
        self.rois: list[dict] = []
        self.selected: Optional[int] = None
        self.draw_enabled = True
        self.bind("<Configure>", lambda e: self.render())
        self.bind("<ButtonPress-1>", self._down)
        self.bind("<B1-Motion>", self._move)
        self.bind("<ButtonRelease-1>", self._up)
        for b in ("<ButtonPress-2>", "<ButtonPress-3>"):
            self.bind(b, self._pan_start)
        for b in ("<B2-Motion>", "<B3-Motion>"):
            self.bind(b, self._pan_move)
        self.bind("<MouseWheel>", self._wheel)
        self.bind("<Button-4>", lambda e: self._zoom_at(e.x, e.y, 1.25))
        self.bind("<Button-5>", lambda e: self._zoom_at(e.x, e.y, 0.8))

    def set_image(self, rgb: Optional[np.ndarray], rois: Optional[list[dict]] = None) -> None:
        self.rgb = rgb
        self.rois = rois if rois is not None else []
        self.selected = None
        self.fit()

    def fit(self) -> None:
        if self.rgb is None:
            self.render()
            return
        w, h = max(1, self.winfo_width()), max(1, self.winfo_height())
        ih, iw = self.rgb.shape[:2]
        self.scale = min(w / iw, h / ih) or 1.0
        self.ox = -(w / self.scale - iw) / 2
        self.oy = -(h / self.scale - ih) / 2
        self.render()

    def to_img(self, x: float, y: float) -> tuple[float, float]:
        return self.ox + x / self.scale, self.oy + y / self.scale

    def to_canvas(self, x: float, y: float) -> tuple[float, float]:
        return (x - self.ox) * self.scale, (y - self.oy) * self.scale

    def render(self) -> None:
        self.delete("all")
        if self.rgb is None:
            self.create_text(self.winfo_width() // 2, self.winfo_height() // 2, text="No image", fill="#cbd5e1")
            return
        w, h = max(1, self.winfo_width()), max(1, self.winfo_height())
        ih, iw = self.rgb.shape[:2]
        x1, y1 = max(0, int(self.ox)), max(0, int(self.oy))
        x2, y2 = min(iw, int(self.ox + w / self.scale) + 1), min(ih, int(self.oy + h / self.scale) + 1)
        if x2 > x1 and y2 > y1:
            sub = Image.fromarray(self.rgb[y1:y2, x1:x2])
            dw, dh = max(1, int((x2 - x1) * self.scale)), max(1, int((y2 - y1) * self.scale))
            sub = sub.resize((dw, dh), Image.Resampling.BILINEAR if self.scale < 1 else Image.Resampling.NEAREST)
            self._photo = ImageTk.PhotoImage(sub)
            cx, cy = self.to_canvas(x1, y1)
            self.create_image(cx, cy, image=self._photo, anchor="nw")
        for i, r in enumerate(self.rois):
            b = r["bbox"]
            a = self.to_canvas(b[0], b[1])
            z = self.to_canvas(b[2], b[3])
            col = ROI_COLORS.get(r["roi_type"], "#ffffff")
            self.create_rectangle(*a, *z, outline=col, width=3 if i == self.selected else 1.5,
                                  dash=() if i == self.selected else (4, 2))
            self.create_text(a[0] + 3, a[1] - 2, text=f"{i + 1}:{r['roi_type']}", anchor="sw", fill=col,
                             font=("Segoe UI", 9, "bold"))

    def _wheel(self, e) -> None:
        self._zoom_at(e.x, e.y, 1.25 if e.delta > 0 else 0.8)

    def _zoom_at(self, x, y, f) -> None:
        if self.rgb is None:
            return
        ix, iy = self.to_img(x, y)
        self.scale = max(0.05, min(16.0, self.scale * f))
        self.ox, self.oy = ix - x / self.scale, iy - y / self.scale
        self.render()

    def _pan_start(self, e) -> None:
        self._pan = (e.x, e.y, self.ox, self.oy)

    def _pan_move(self, e) -> None:
        if self._pan:
            x0, y0, ox, oy = self._pan
            self.ox, self.oy = ox - (e.x - x0) / self.scale, oy - (e.y - y0) / self.scale
            self.render()

    def _down(self, e) -> None:
        if self.rgb is None or not self.draw_enabled:
            return
        self._drag = (e.x, e.y)
        self._rect = self.create_rectangle(e.x, e.y, e.x, e.y, outline="#ffffff", width=2, dash=(3, 3))

    def _move(self, e) -> None:
        if self._drag:
            self.coords(self._rect, self._drag[0], self._drag[1], e.x, e.y)

    def _up(self, e) -> None:
        if not self._drag:
            return
        (x0, y0), self._drag = self._drag, None
        a, b = self.to_img(x0, y0), self.to_img(e.x, e.y)
        ih, iw = self.rgb.shape[:2]
        x1, x2 = sorted((max(0, min(iw, a[0])), max(0, min(iw, b[0]))))
        y1, y2 = sorted((max(0, min(ih, a[1])), max(0, min(ih, b[1]))))
        if x2 - x1 < 8 or y2 - y1 < 8:
            self.render()   # click / tiny rectangle: ignore
            return
        if self.on_roi_drawn:
            self.on_roi_drawn([int(x1), int(y1), int(round(x2)), int(round(y2))])
        self.render()
