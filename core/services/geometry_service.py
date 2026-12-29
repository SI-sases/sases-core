"""Minimal local 3D geometry executor (Phase 0 spike)."""
from __future__ import annotations

import struct
import json
import subprocess
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
ARTIFACTS = ROOT / "data" / "artifacts"


def _tri(n, a, b, c) -> str:
    return ("facet normal %f %f %f\n  outer loop\n" % n + "    vertex %f %f %f\n" % a +
            "    vertex %f %f %f\n" % b + "    vertex %f %f %f\n" % c +
            "  endloop\nendfacet\n")


def _obj_from_triangles(triangles: list) -> bytes:
    index = {}
    verts = []
    faces = []
    for tri in triangles:
        ids = []
        for v in tri:
            key = (round(float(v[0]), 6), round(float(v[1]), 6), round(float(v[2]), 6))
            if key not in index:
                index[key] = len(verts) + 1
                verts.append(key)
            ids.append(index[key])
        faces.append(ids)
    lines = ["# SASES OBJ export", "o sases_mesh"]
    lines.extend("v %.6f %.6f %.6f" % v for v in verts)
    lines.extend("f %d %d %d" % (f[0], f[1], f[2]) for f in faces)
    return ("\n".join(lines) + "\n").encode("utf-8")


def _glb_from_triangles(triangles: list) -> bytes:
    positions = []
    normals = []
    for tri in triangles:
        if len(tri) != 3:
            continue
        a, b, c = [(float(v[0]), float(v[1]), float(v[2])) for v in tri]
        ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
        vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
        nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        length = (nx * nx + ny * ny + nz * nz) ** 0.5 or 1.0
        normal = (nx / length, ny / length, nz / length)
        for point in (a, b, c):
            positions.extend(point)
            normals.extend(normal)
    if not positions:
        raise ValueError("GLB export requires triangles")
    count = len(positions) // 3
    pos_bytes = struct.pack("<%df" % len(positions), *positions)
    nrm_bytes = struct.pack("<%df" % len(normals), *normals)
    bin_len = len(pos_bytes) + len(nrm_bytes)
    gltf = {
        "asset": {"version": "2.0", "generator": "SASES GLB exporter"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "NORMAL": 1}, "mode": 4}]}],
        "buffers": [{"byteLength": bin_len}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": len(pos_bytes), "target": 34962},
            {"buffer": 0, "byteOffset": len(pos_bytes), "byteLength": len(nrm_bytes), "target": 34962},
        ],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": count, "type": "VEC3",
             "min": [min(positions[0::3]), min(positions[1::3]), min(positions[2::3])],
             "max": [max(positions[0::3]), max(positions[1::3]), max(positions[2::3])]},
            {"bufferView": 1, "componentType": 5126, "count": count, "type": "VEC3"},
        ],
    }
    json_bytes = json.dumps(gltf, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    json_bytes += b" " * ((4 - len(json_bytes) % 4) % 4)
    bin_bytes = (pos_bytes + nrm_bytes)
    bin_bytes += b"\x00" * ((4 - len(bin_bytes) % 4) % 4)
    total = 12 + 8 + len(json_bytes) + 8 + len(bin_bytes)
    return (struct.pack("<III", 0x46546C67, 2, total)
            + struct.pack("<II", len(json_bytes), 0x4E4F534A) + json_bytes
            + struct.pack("<II", len(bin_bytes), 0x004E4942) + bin_bytes)


def box_stl(width: float = 20, depth: float = 20, height: float = 20) -> bytes:
    w, d, h = float(width) / 2, float(depth) / 2, float(height) / 2
    v = [(-w,-d,-h),(w,-d,-h),(w,d,-h),(-w,d,-h),(-w,-d,h),(w,-d,h),(w,d,h),(-w,d,h)]
    faces = [((0,0,-1),(0,1,2,3)),((0,0,1),(4,7,6,5)),((0,-1,0),(0,4,5,1)),
             ((0,1,0),(3,2,6,7)),((-1,0,0),(0,3,7,4)),((1,0,0),(1,5,6,2))]
    out = ["solid sases_box\n"]
    for n, (a,b,c,e) in faces:
        out.append(_tri(n, v[a], v[b], v[c])); out.append(_tri(n, v[a], v[c], v[e]))
    out.append("endsolid sases_box\n")
    return "".join(out).encode("utf-8")


def _obj_triangles(path: Path) -> list:
    verts = []
    triangles = []
    for raw in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        parts = raw.strip().split()
        if not parts:
            continue
        if parts[0] == "v" and len(parts) >= 4:
            verts.append((float(parts[1]), float(parts[2]), float(parts[3])))
        elif parts[0] == "f" and len(parts) >= 4:
            ids = []
            for token in parts[1:]:
                n = int(str(token).split("/")[0])
                n = len(verts) + n if n < 0 else n - 1
                if n < 0 or n >= len(verts):
                    raise ValueError("invalid OBJ face index")
                ids.append(n)
            for i in range(1, len(ids) - 1):
                triangles.append((verts[ids[0]], verts[ids[i]], verts[ids[i + 1]]))
    if not verts or not triangles:
        raise ValueError("invalid OBJ")
    return triangles


def _stl_from_triangles(triangles: list) -> bytes:
    out = ["solid sases_obj\n"]
    for a, b, c in triangles:
        ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
        vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
        nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        norm = (nx * nx + ny * ny + nz * nz) ** 0.5 or 1.0
        out.append(_tri((nx / norm, ny / norm, nz / norm), a, b, c))
    out.append("endsolid sases_obj\n")
    return "".join(out).encode("utf-8")


def _resolve_input(path: str) -> Path:
    p = str(path or "").strip()
    if p.startswith("/uploads/"):
        from core.services import upload_service
        return Path(upload_service.UPLOAD_DIR) / Path(p).name
    return Path(p)


def _image_stl(path: str, width: float = 50, depth: float = 50, relief: float = 5, res: int = 48) -> tuple[bytes, int]:
    from PIL import Image, ImageOps
    p = _resolve_input(path)
    if not p.is_file():
        raise ValueError("image not found")
    img = Image.open(p).convert("RGBA")
    res = max(8, min(96, int(res or 48)))
    img.thumbnail((res, res))
    w, h = img.size
    alpha = img.getchannel("A")
    use_alpha = alpha.getextrema()[0] < 250
    if use_alpha:
        mask = alpha
    else:
        mask = ImageOps.invert(img.convert("L"))
    px = mask.load()
    half_w, half_d = float(width) / 2, float(depth) / 2
    verts = []
    for y in range(h + 1):
        row = []
        for x in range(w + 1):
            vx = -half_w + width * x / w
            vy = -half_d + depth * y / h
            if x == w or y == h:
                z = 0.0
            else:
                z = relief * (px[min(x, w - 1), min(y, h - 1)] / 255.0)
            row.append((vx, vy, z))
        verts.append(row)
    out = ["solid sases_image\n"]
    for y in range(h):
        for x in range(w):
            a, b, c, d = verts[y][x], verts[y][x + 1], verts[y + 1][x + 1], verts[y + 1][x]
            out.append(_tri((0, 0, 1), a, b, c)); out.append(_tri((0, 0, 1), a, c, d))
    # bottom
    for y in range(h):
        for x in range(w):
            a, b, c, d = (verts[y][x][0], verts[y][x][1], 0), (verts[y][x + 1][0], verts[y][x + 1][1], 0), (verts[y + 1][x + 1][0], verts[y + 1][x + 1][1], 0), (verts[y + 1][x][0], verts[y + 1][x][1], 0)
            out.append(_tri((0, 0, -1), a, c, b)); out.append(_tri((0, 0, -1), a, d, c))
    # sides
    for x in range(w):
        a, b = verts[0][x], verts[0][x + 1]
        out.append(_tri((0, -1, 0), (a[0], a[1], 0), (b[0], b[1], 0), b)); out.append(_tri((0, -1, 0), (a[0], a[1], 0), b, a))
        a, b = verts[h][x], verts[h][x + 1]
        out.append(_tri((0, 1, 0), (a[0], a[1], 0), a, b)); out.append(_tri((0, 1, 0), (a[0], a[1], 0), b, (b[0], b[1], 0)))
    for y in range(h):
        a, b = verts[y][0], verts[y + 1][0]
        out.append(_tri((-1, 0, 0), (a[0], a[1], 0), a, b)); out.append(_tri((-1, 0, 0), (a[0], a[1], 0), b, (b[0], b[1], 0)))
        a, b = verts[y][w], verts[y + 1][w]
        out.append(_tri((1, 0, 0), (a[0], a[1], 0), (b[0], b[1], 0), b)); out.append(_tri((1, 0, 0), (a[0], a[1], 0), b, a))
    out.append("endsolid sases_image\n")
    return ("".join(out).encode("utf-8"), (w * h * 2 + w * h * 2 + w * 4 + h * 4))


def _transform_ascii_stl(text: str, sx: float, sy: float, sz: float, dx: float, dy: float, dz: float) -> bytes:
    import re as _re
    out = []
    for line in text.splitlines():
        m = _re.match(r"(\s*vertex\s+)([-0-9.eE]+)(\s+)([-0-9.eE]+)(\s+)([-0-9.eE]+)(.*)", line)
        if m:
            x, y, z = float(m.group(2)) * sx + dx, float(m.group(4)) * sy + dy, float(m.group(6)) * sz + dz
            out.append(m.group(1) + ("%.6f" % x) + m.group(3) + ("%.6f" % y) + m.group(5) + ("%.6f" % z) + m.group(7))
        else:
            out.append(line)
    return ("\n".join(out) + "\n").encode("utf-8")


def _stl_triangles(path: Path) -> list:
    data = path.read_bytes()
    triangles = []
    if data.lstrip().lower().startswith(b"solid") and b"facet" in data[:8192]:
        import re as _re
        text = data.decode("utf-8", errors="ignore")
        verts = []
        for m in _re.finditer(r"vertex\s+([-0-9.eE+]+)\s+([-0-9.eE+]+)\s+([-0-9.eE+]+)", text):
            verts.append((float(m.group(1)), float(m.group(2)), float(m.group(3))))
        for i in range(0, len(verts) - 2, 3):
            triangles.append((verts[i], verts[i + 1], verts[i + 2]))
        return triangles
    if len(data) < 84:
        raise ValueError("invalid STL")
    count = struct.unpack_from("<I", data, 80)[0]
    if count <= 0 or count > 2000000:
        raise ValueError("invalid STL triangle count")
    for i in range(count):
        off = 84 + i * 50
        if off + 48 > len(data):
            break
        vals = struct.unpack_from("<12f", data, off)
        triangles.append((vals[3:6], vals[6:9], vals[9:12]))
    return triangles


def _render_stl_video(src: str, out: str, frames: int, fps: int, width: int, height: int) -> dict:
    from PIL import Image, ImageDraw
    import math, tempfile
    from core.services import media_service
    triangles = _stl_triangles(Path(src))
    if not triangles:
        raise ValueError("no triangles in geometry")
    frames = max(2, min(120, int(frames or 36)))
    fps = max(1, min(60, int(fps or 24)))
    width = max(64, min(1280, int(width or 512)))
    height = max(64, min(1280, int(height or 512)))
    all_points = [p for tri in triangles for p in tri]
    center = [(min(p[i] for p in all_points) + max(p[i] for p in all_points)) / 2.0 for i in range(3)]
    radius = max(max(p[i] for p in all_points) - min(p[i] for p in all_points) for i in range(3)) / 2.0 or 1.0
    tmp = Path(tempfile.mkdtemp(prefix="sases_render_"))
    try:
        for fi in range(frames):
            angle = (2.0 * math.pi * fi / frames)
            ax = -0.38
            ca, sa, cx, sx = math.cos(angle), math.sin(angle), math.cos(ax), math.sin(ax)
            def transform(p):
                x, y, z = p[0] - center[0], p[1] - center[1], p[2] - center[2]
                y, z = y * cx - z * sx, y * sx + z * cx
                x, z = x * ca + z * sa, -x * sa + z * ca
                return (x, y, z)
            projected = []
            for tri in triangles:
                tv = [transform(p) for p in tri]
                a, b, c = tv
                u = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
                v = (c[0] - a[0], c[1] - a[1], c[2] - a[2])
                n = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
                nl = math.sqrt(sum(q * q for q in n)) or 1.0
                n = (n[0] / nl, n[1] / nl, n[2] / nl)
                light = max(0.15, min(1.0, 0.35 + 0.65 * abs(n[0] * 0.3 + n[1] * 0.5 + n[2] * 0.8)))
                pts = [(width / 2 + p[0] / radius * width * 0.40,
                        height / 2 - p[1] / radius * height * 0.40) for p in tv]
                projected.append((sum(p[2] for p in tv) / 3.0, pts, int(190 * light)))
            projected.sort(key=lambda item: item[0])
            image = Image.new("RGB", (width, height), (16, 20, 30))
            draw = ImageDraw.Draw(image)
            for _, pts, shade in projected:
                draw.polygon(pts, fill=(shade, shade + 8, min(255, shade + 20)), outline=(25, 30, 42))
            image.save(tmp / ("frame_%04d.png" % fi))
        out_path = Path(out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        p = subprocess.run(
            [media_service.ffmpeg(), "-y", "-framerate", str(fps), "-i", str(tmp / "frame_%04d.png"),
             "-c:v", "libx264", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out_path)],
            capture_output=True, text=True, timeout=240,
        )
        if p.returncode != 0 or not out_path.is_file():
            raise ValueError((p.stderr or "ffmpeg render failed")[-700:])
        return {"output": str(out_path), "url": "/artifacts/" + out_path.name, "format": "mp4",
                "width": width, "height": height, "frames": frames, "fps": fps, "bytes": out_path.stat().st_size}
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)


def run_node(ntype: str, cfg: dict, inputs: list | None = None) -> dict:
    if ntype == "si.3d.image":
        src = str(cfg.get("path") or "").strip()
        if not src:
            for item in (inputs or []):
                res = item.get("result") if isinstance(item, dict) else None
                if isinstance(res, dict) and res.get("output"):
                    src = str(res["output"]); break
        if not src:
            raise ValueError("si.3d.image requires an image path or upstream image")
        data, tris = _image_stl(src, float(cfg.get("width") or 50), float(cfg.get("depth") or 50), float(cfg.get("relief") or 5), int(cfg.get("resolution") or 48))
        ARTIFACTS.mkdir(parents=True, exist_ok=True)
        out = ARTIFACTS / ("image_" + uuid.uuid4().hex[:16] + ".stl")
        out.write_bytes(data)
        return {"output": str(out), "url": "/artifacts/" + out.name, "format": "stl", "triangles": tris, "bytes": out.stat().st_size}
    if ntype == "si.3d.import":
        src = str(cfg.get("path") or "").strip()
        if not src:
            raise ValueError("si.3d.import requires config.path")
        p = Path(src)
        if not p.is_file() or p.suffix.lower() not in (".stl", ".obj"):
            raise ValueError("si.3d.import requires an STL or OBJ file")
        ARTIFACTS.mkdir(parents=True, exist_ok=True)
        out = ARTIFACTS / ("import_" + uuid.uuid4().hex[:16] + ".stl")
        if p.suffix.lower() == ".obj":
            out.write_bytes(_stl_from_triangles(_obj_triangles(p)))
        else:
            out.write_bytes(p.read_bytes())
        return {"output": str(out), "url": "/artifacts/" + out.name, "format": "stl",
                "source": str(p), "source_format": p.suffix.lower().lstrip("."),
                "bytes": out.stat().st_size}
    if ntype == "si.3d.render":
        src = ""
        for item in (inputs or []):
            res = item.get("result") if isinstance(item, dict) else None
            if isinstance(res, dict) and res.get("output"):
                src = str(res["output"]); break
        if not src or not Path(src).is_file():
            raise ValueError("si.3d.render requires upstream geometry")
        ARTIFACTS.mkdir(parents=True, exist_ok=True)
        out = str(cfg.get("output") or (ARTIFACTS / ("render_" + uuid.uuid4().hex[:16] + ".mp4")))
        return _render_stl_video(src, out, int(cfg.get("frames") or 36), int(cfg.get("fps") or 24),
                                 int(cfg.get("width") or 512), int(cfg.get("height") or 512))
    if ntype == "si.3d.transform":
        src = ""
        for item in (inputs or []):
            res = item.get("result") if isinstance(item, dict) else None
            if isinstance(res, dict) and res.get("output"):
                src = str(res["output"]); break
        if not src or not Path(src).is_file():
            raise ValueError("si.3d.transform requires upstream geometry")
        text = Path(src).read_text(encoding="utf-8", errors="ignore")
        if not text.lstrip().startswith("solid"):
            raise ValueError("transform supports ASCII STL only")
        data = _transform_ascii_stl(text, float(cfg.get("sx") or 1), float(cfg.get("sy") or 1), float(cfg.get("sz") or 1),
                                     float(cfg.get("dx") or 0), float(cfg.get("dy") or 0), float(cfg.get("dz") or 0))
        ARTIFACTS.mkdir(parents=True, exist_ok=True)
        path = ARTIFACTS / ("xform_" + uuid.uuid4().hex[:16] + ".stl")
        path.write_bytes(data)
        return {"output": str(path), "url": "/artifacts/" + path.name, "format": "stl", "source": src, "bytes": path.stat().st_size}
    if ntype == "si.3d.export":
        src = ""
        for item in (inputs or []):
            res = item.get("result") if isinstance(item, dict) else None
            if isinstance(res, dict) and res.get("output"):
                src = str(res["output"]); break
        if not src or not Path(src).is_file():
            raise ValueError("si.3d.export requires an upstream geometry result")
        fmt = str(cfg.get("format") or "stl").lower()
        if fmt not in ("stl", "obj", "glb"):
            raise ValueError("si.3d.export format must be stl, obj or glb")
        src_path = Path(src)
        if fmt == "stl" and src_path.suffix.lower() != ".stl":
            raise ValueError("STL export requires an STL upstream")
        ARTIFACTS.mkdir(parents=True, exist_ok=True)
        path = ARTIFACTS / ("export_" + uuid.uuid4().hex[:16] + "." + fmt)
        if fmt == "obj":
            if src_path.suffix.lower() == ".obj":
                path.write_bytes(src_path.read_bytes())
            else:
                triangles = _stl_triangles(src_path)
                path.write_bytes(_obj_from_triangles(triangles))
        elif fmt == "glb":
            if src_path.suffix.lower() == ".glb":
                path.write_bytes(src_path.read_bytes())
            elif src_path.suffix.lower() == ".obj":
                path.write_bytes(_glb_from_triangles(_obj_triangles(src_path)))
            else:
                path.write_bytes(_glb_from_triangles(_stl_triangles(src_path)))
        else:
            path.write_bytes(src_path.read_bytes())
        return {"output": str(path), "url": "/artifacts/" + path.name, "format": fmt,
                "source": src, "bytes": path.stat().st_size}
    if ntype != "si.3d.box":
        raise ValueError("unsupported 3d node: " + ntype)
    w = float(cfg.get("width") or 20); d = float(cfg.get("depth") or 20); h = float(cfg.get("height") or 20)
    if not (0 < w <= 10000 and 0 < d <= 10000 and 0 < h <= 10000):
        raise ValueError("dimensions out of range")
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    name = "box_" + uuid.uuid4().hex[:16] + ".stl"
    path = ARTIFACTS / name
    path.write_bytes(box_stl(w, d, h))
    return {"output": str(path), "url": "/artifacts/" + name, "format": "stl",
            "triangles": 12, "width": w, "depth": d, "height": h, "bytes": path.stat().st_size,
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
