import math
import shutil
import tempfile
from pathlib import Path

from core.services import geometry_service


def render_stl_video(src, out, frames=36, fps=24, width=512, height=512):
    from PIL import Image, ImageDraw

    triangles = geometry_service._stl_triangles(Path(src))
    if not triangles:
        raise ValueError("no triangles in geometry")
    frames = max(2, min(120, int(frames or 36)))
    fps = max(1, min(60, int(fps or 24)))
    width = max(64, min(1280, int(width or 512)))
    height = max(64, min(1280, int(height or 512)))
    width -= width % 2
    height -= height % 2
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
        from com.sases.localprototype import LocalVideoEncoder
        LocalVideoEncoder.encodeFrames(str(tmp), str(out_path), int(fps))
        if not out_path.is_file() or out_path.stat().st_size == 0:
            raise ValueError("android video encoder did not create output")
        return {"output": str(out_path), "url": "/artifacts/" + out_path.name, "format": "mp4",
                "width": width, "height": height, "frames": frames, "fps": fps,
                "bytes": out_path.stat().st_size}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
