"""Godot 4 headless game project worker for SASES.

Capability: sases.game.godot2d
Params: title, coins, player_speed
Outputs: game.pck, project.zip, report.json
"""
from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

GODOT = Path(os.environ.get("GODOT_EXE") or r"D:\SASES-Tools\godot\Godot_v4.8-stable_win64.exe")


def _clean_title(value) -> str:
    text = re.sub(r"[^A-Za-z0-9 _-]+", "", str(value or "SASES Coin Quest")).strip()
    return text[:64] or "SASES Coin Quest"


def _clean_int(value, default, lo, hi):
    try:
        n = int(value)
    except Exception:
        n = default
    return max(lo, min(hi, n))


def _write(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


def _run(args, timeout=120):
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                          encoding="utf-8", errors="replace")


def build_game(params: dict) -> dict:
    title = _clean_title(params.get("title"))
    coin_count = _clean_int(params.get("coins"), 5, 1, 20)
    speed = _clean_int(params.get("player_speed"), 320, 80, 900)
    rows = []
    per = (coin_count + 2) // 3
    for i in range(coin_count):
        col = i % 3
        row = i // 3
        rows.append("Vector2(%d, %d)" % (180 + col * 270, 150 + row * 130))
    coin_literal = ", ".join(rows)
    script = f'''extends Node2D

var player_pos := Vector2(480, 270)
var speed := {speed}.0
var coins := [{coin_literal}]
var total := coins.size()
var collected := 0
var won := false

func _ready() -> void:
\tprint("SASES_GAME_READY coins=", total)

func _process(delta: float) -> void:
\tif not won:
\t\tif Input.is_action_pressed("ui_right"):
\t\t\tplayer_pos.x += speed * delta
\t\tif Input.is_action_pressed("ui_left"):
\t\t\tplayer_pos.x -= speed * delta
\t\tif Input.is_action_pressed("ui_up"):
\t\t\tplayer_pos.y -= speed * delta
\t\tif Input.is_action_pressed("ui_down"):
\t\t\tplayer_pos.y += speed * delta
\t\tplayer_pos.x = clamp(player_pos.x, 24.0, 936.0)
\t\tplayer_pos.y = clamp(player_pos.y, 24.0, 500.0)
\t\tfor i in range(coins.size() - 1, -1, -1):
\t\t\tif player_pos.distance_to(coins[i]) < 30.0:
\t\t\t\tcoins.remove_at(i)
\t\t\t\tcollected += 1
\t\tif collected >= total:
\t\t\twon = true
\t\t\tprint("SASES_GAME_WON coins=", collected)
\tqueue_redraw()

func _draw() -> void:
\tdraw_rect(Rect2(0, 0, 960, 540), Color("#101828"))
\tfor c in coins:
\t\tdraw_circle(c, 12.0, Color("#ffd60a"))
\tdraw_circle(player_pos, 18.0, Color("#4da3ff"))
\tdraw_string(ThemeDB.fallback_font, Vector2(20, 40), "Coins: %d / %d" % [collected, total], HORIZONTAL_ALIGNMENT_LEFT, -1, 22, Color.WHITE)
\tif won:
\t\tdraw_string(ThemeDB.fallback_font, Vector2(320, 300), "CLEAR!", HORIZONTAL_ALIGNMENT_LEFT, -1, 42, Color("#34c759"))
'''
    with tempfile.TemporaryDirectory(prefix="sases-godot-") as tmp:
        root = Path(tmp) / "project"
        root.mkdir(parents=True, exist_ok=True)
        (root / "build").mkdir(exist_ok=True)
        _write(root / "project.godot", f'''; Engine configuration file.
config_version=5

[application]
config/name="{title}"
run/main_scene="res://main.tscn"
config/features=PackedStringArray("4.8")

[display]
window/size/viewport_width=960
window/size/viewport_height=540
window/stretch/mode="canvas_items"
''')
        _write(root / "main.tscn", '''[gd_scene load_steps=2 format=3]

[ext_resource type="Script" path="res://main.gd" id="1"]

[node name="Main" type="Node2D"]
script = ExtResource("1")
''')
        _write(root / "main.gd", script)
        _write(root / "export_presets.cfg", '''[preset.0]
name="Windows Desktop"
platform="Windows Desktop"
runnable=true
export_filter="all_resources"
include_filter=""
exclude_filter=""
export_path="build/game.exe"

[preset.0.options]
binary_format/embed_pck=true
''')
        if not GODOT.is_file():
            raise FileNotFoundError("Godot executable not found: " + str(GODOT))
        imported = _run([str(GODOT), "--headless", "--path", str(root), "--import", "--quit"])
        if imported.returncode != 0:
            raise RuntimeError("Godot import failed: " + (imported.stdout + imported.stderr)[-500:])
        ran = _run([str(GODOT), "--headless", "--path", str(root), "--quit-after", "5"])
        combined = ran.stdout + ran.stderr
        if ran.returncode != 0 or "SASES_GAME_READY" not in combined:
            raise RuntimeError("Godot run validation failed: " + combined[-500:])
        pack = root / "build" / "game.pck"
        exported = _run([str(GODOT), "--headless", "--path", str(root),
                         "--export-pack", "Windows Desktop", str(pack)])
        if exported.returncode != 0 or not pack.is_file():
            raise RuntimeError("Godot pack export failed: " + (exported.stdout + exported.stderr)[-500:])
        pack_run = _run([str(GODOT), "--headless", "--main-pack", str(pack), "--quit-after", "5"])
        pack_output = pack_run.stdout + pack_run.stderr
        if pack_run.returncode != 0 or "SASES_GAME_READY" not in pack_output:
            raise RuntimeError("Godot PCK run validation failed: " + pack_output[-500:])
        report = {"ok": True, "engine": "godot", "title": title,
                  "coins": coin_count, "player_speed": speed,
                  "import_ok": True, "run_ok": True, "pack_ok": True,
                  "pack_run_ok": True, "pack_bytes": pack.stat().st_size}
        project_zip = Path(tmp) / "project.zip"
        with zipfile.ZipFile(project_zip, "w", zipfile.ZIP_DEFLATED) as z:
            for name in ("project.godot", "main.tscn", "main.gd", "export_presets.cfg"):
                z.write(root / name, arcname="game/" + name)
            z.write(pack, arcname="game/build/game.pck")
        report_bytes = json.dumps(report, ensure_ascii=False, indent=2).encode("utf-8")
        artifacts = [
            {"name": "game.pck", "kind": "game", "format": "pck",
             "content_base64": base64.b64encode(pack.read_bytes()).decode("ascii")},
            {"name": "project.zip", "kind": "archive", "format": "zip",
             "content_base64": base64.b64encode(project_zip.read_bytes()).decode("ascii")},
            {"name": "report.json", "kind": "code", "format": "json",
             "content_base64": base64.b64encode(report_bytes).decode("ascii")},
        ]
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
            self._send(200, {"ok": True, "worker": "godot2d", "godot": "4.8-stable",
                             "capabilities": ["sases.game.godot2d"]})
            return
        self._send(404, {"ok": False, "error": "not found"})

    def do_POST(self):
        if self.path != "/run":
            self._send(404, {"ok": False, "error": "not found"})
            return
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
            if str(body.get("capability_id") or "") != "sases.game.godot2d":
                raise ValueError("unsupported capability")
            self._send(200, build_game(body.get("params") or {}))
        except Exception as exc:
            self._send(200, {"ok": False, "error": str(exc)[:500]})


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8792
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
