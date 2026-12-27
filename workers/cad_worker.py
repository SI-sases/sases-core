"""CadQuery/OpenCASCADE capability worker for SASES.

Capability: sases.cad.box
Params: width/depth/height (mm), fillet, hole_diameter
Outputs: STEP (B-rep), STL (preview mesh), SVG projection, JSON report
"""
from __future__ import annotations

import base64
import json
import math
import sys
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import cadquery as cq


def _f(params, key, default, lo, hi):
    try:
        value = float(params.get(key, default))
    except Exception:
        value = default
    if not math.isfinite(value) or value < lo or value > hi:
        raise ValueError(key + " out of range")
    return value


def build_box(params: dict) -> dict:
    w = _f(params, "width", 40, 1, 2000)
    d = _f(params, "depth", 25, 1, 2000)
    h = _f(params, "height", 10, 1, 2000)
    radius = _f(params, "fillet", 0, 0, min(w, d, h) / 4.0)
    hole = _f(params, "hole_diameter", 0, 0, min(w, d) * 0.9)
    wp = cq.Workplane("XY").box(w, d, h)
    if radius > 0:
        wp = wp.edges("|Z").fillet(radius)
    if hole > 0:
        wp = wp.faces(">Z").workplane().hole(hole)
    shape = wp.val()
    box = shape.BoundingBox()
    report = {
        "ok": True,
        "part": "parametric_box",
        "params": {"width": w, "depth": d, "height": h,
                   "fillet": radius, "hole_diameter": hole},
        "volume_mm3": round(float(shape.Volume()), 3),
        "bbox_mm": {"xmin": round(box.xmin, 3), "xmax": round(box.xmax, 3),
                    "ymin": round(box.ymin, 3), "ymax": round(box.ymax, 3),
                    "zmin": round(box.zmin, 3), "zmax": round(box.zmax, 3)},
    }
    with tempfile.TemporaryDirectory(prefix="sases-cad-") as tmp:
        out = Path(tmp)
        step = out / "part.step"
        stl = out / "part.stl"
        svg = out / "preview.svg"
        cq.exporters.export(wp, str(step))
        cq.exporters.export(wp, str(stl))
        preview_ok = True
        try:
            cq.exporters.export(wp, str(svg))
        except Exception as exc:
            preview_ok = False
            report["preview_error"] = str(exc)[:200]
        artifacts = [
            {"name": step.name, "kind": "cad", "format": "step",
             "content_base64": base64.b64encode(step.read_bytes()).decode("ascii")},
            {"name": stl.name, "kind": "model", "format": "stl",
             "content_base64": base64.b64encode(stl.read_bytes()).decode("ascii")},
        ]
        if preview_ok and svg.is_file():
            artifacts.append({"name": svg.name, "kind": "image", "format": "svg",
                              "content_base64": base64.b64encode(svg.read_bytes()).decode("ascii")})
        report_bytes = json.dumps(report, ensure_ascii=False, indent=2).encode("utf-8")
        artifacts.append({"name": "report.json", "kind": "code", "format": "json",
                          "content_base64": base64.b64encode(report_bytes).decode("ascii")})
    return {"ok": True, "result": report, "artifacts": artifacts}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        return

    def _send(self, code, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path in ("/", "/health", "/manifest"):
            self._send(200, {"ok": True, "worker": "cadquery-cad",
                             "capabilities": ["sases.cad.box"], "cadquery": cq.__version__})
            return
        self._send(404, {"ok": False, "error": "not found"})

    def do_POST(self):
        if self.path != "/run":
            self._send(404, {"ok": False, "error": "not found"})
            return
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
            cap = str(body.get("capability_id") or "")
            if cap != "sases.cad.box":
                raise ValueError("unsupported capability: " + cap)
            self._send(200, build_box(body.get("params") or {}))
        except Exception as exc:
            self._send(200, {"ok": False, "error": str(exc)[:500]})


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8791
    print("CAD_WORKER_READY", cq.__version__, flush=True)
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
