"""Artifact kind registry: extensions, MIME types and viewer hints."""
from __future__ import annotations

from pathlib import Path

KIND_EXTS = {
    "image": (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".svg"),
    "video": (".mp4", ".webm", ".mov", ".m4v", ".mkv", ".avi"),
    "audio": (".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"),
    "model": (".stl", ".glb", ".gltf", ".obj"),
    "cad": (".step", ".stp", ".iges", ".igs", ".dxf", ".dwg", ".brep"),
    "game": (".pck", ".uproject", ".unity", ".tscn", ".scn", ".prefab"),
    "eda": (".gds", ".gdsii", ".oas", ".lef", ".def", ".sdc", ".spef",
            ".v", ".sv", ".vh", ".vhd", ".vcd", ".asc", ".pcf", ".bin"),
    "document": (".pdf", ".txt", ".md", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".rtf"),
    "code": (".json", ".yaml", ".yml", ".py", ".js", ".jsx", ".ts", ".tsx", ".html", ".htm", ".css", ".xml", ".csv"),
    "midi": (".mid", ".midi"),
    "archive": (".zip", ".rar", ".7z", ".tar", ".gz", ".tgz", ".sasespack"),
}

TEXT_EXTS = {
    ".txt", ".md", ".json", ".yaml", ".yml", ".py", ".js", ".jsx", ".ts", ".tsx",
    ".html", ".htm", ".css", ".xml", ".csv",
}

KIND_VIEWER = {
    "image": "image",
    "video": "video",
    "audio": "audio",
    "model": "model",
    "cad": "download",
    "game": "download",
    "eda": "download",
    "document": "download",
    "code": "text",
    "midi": "download",
    "archive": "download",
}

MIME_BY_EXT = {
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp",
    ".gif": "image/gif", ".bmp": "image/bmp", ".svg": "image/svg+xml",
    ".mp4": "video/mp4", ".webm": "video/webm", ".mov": "video/quicktime",
    ".m4v": "video/x-m4v", ".mkv": "video/x-matroska", ".avi": "video/x-msvideo",
    ".mp3": "audio/mpeg", ".wav": "audio/wav", ".m4a": "audio/mp4",
    ".aac": "audio/aac", ".ogg": "audio/ogg", ".flac": "audio/flac", ".mid": "audio/midi", ".midi": "audio/midi",
    ".stl": "model/stl", ".glb": "model/gltf-binary", ".gltf": "model/gltf+json", ".obj": "model/obj",
    ".step": "model/step", ".stp": "model/step", ".iges": "model/iges", ".igs": "model/iges",
    ".dxf": "image/vnd.dxf", ".dwg": "image/vnd.dwg", ".brep": "application/octet-stream",
    ".pck": "application/octet-stream", ".uproject": "application/json", ".unity": "text/plain",
    ".tscn": "text/plain", ".scn": "text/plain", ".prefab": "text/plain",
    ".gds": "application/octet-stream", ".gdsii": "application/octet-stream",
    ".oas": "application/octet-stream", ".lef": "text/plain", ".def": "text/plain",
    ".sdc": "text/plain", ".spef": "text/plain", ".v": "text/x-verilog",
    ".sv": "text/x-systemverilog", ".vh": "text/x-verilog", ".vhd": "text/x-vhdl",
    ".vcd": "text/plain",
    ".pdf": "application/pdf",
    ".doc": "application/msword", ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xls": "application/vnd.ms-excel", ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".ppt": "application/vnd.ms-powerpoint", ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".txt": "text/plain", ".md": "text/markdown", ".rtf": "application/rtf",
    ".json": "application/json", ".yaml": "application/yaml", ".yml": "application/yaml",
    ".py": "text/x-python", ".js": "text/javascript", ".jsx": "text/javascript",
    ".ts": "text/typescript", ".tsx": "text/typescript", ".html": "text/html", ".htm": "text/html",
    ".css": "text/css", ".xml": "application/xml", ".csv": "text/csv",
    ".zip": "application/zip", ".rar": "application/vnd.rar", ".7z": "application/x-7z-compressed",
    ".tar": "application/x-tar", ".gz": "application/gzip", ".tgz": "application/gzip",
    ".sasespack": "application/zip",
}

KIND_PRESENTATION = {
    "image": "image", "video": "video", "audio": "audio", "model": "3d",
    "cad": "download", "game": "download", "eda": "download",
    "document": "document", "code": "code", "midi": "download",
    "archive": "download",
}

KIND_RUNTIME = {
    "image": "browser-media", "video": "browser-media", "audio": "browser-media",
    "model": "webgl", "document": "text", "code": "text",
    "game": "download", "cad": "download", "eda": "download",
    "midi": "browser-media", "archive": "download",
}

KIND_MIME = {
    "image": "image/jpeg", "video": "video/mp4", "audio": "audio/mpeg",
    "model": "model/stl", "cad": "application/octet-stream", "game": "application/octet-stream",
    "eda": "application/octet-stream", "document": "application/octet-stream",
    "code": "text/plain", "midi": "audio/midi", "archive": "application/zip",
}


def kind_for(path: str, default: str = "") -> str:
    ext = Path(str(path or "")).suffix.lower()
    for kind, exts in KIND_EXTS.items():
        if ext in exts:
            return kind
    return default


def mime_for(path: str, kind: str = "") -> str:
    ext = Path(str(path or "")).suffix.lower()
    return MIME_BY_EXT.get(ext) or KIND_MIME.get(kind, "application/octet-stream")


def presentation_for(kind: str, viewer: str = "") -> str:
    """Presentation contract consumed by Wisdom/content_view, not a file type."""
    if viewer == "model" or kind == "model":
        return "3d"
    if viewer == "text":
        return "code" if kind == "code" else "document"
    if viewer == "vcd":
        return "waveform"
    return KIND_PRESENTATION.get(kind, "download")


def runtime_for(kind: str, viewer: str = "") -> str:
    """Declared consumer runtime; not an arbitrary code execution permission."""
    if viewer == "model" or kind == "model":
        return "webgl"
    if viewer == "vcd":
        return "waveform"
    if viewer == "text":
        return "text"
    return KIND_RUNTIME.get(kind, "download")


def viewer_for(path: str, kind: str = "") -> str:
    kind = kind or kind_for(path)
    ext = Path(str(path or "")).suffix.lower()
    if ext == ".vcd":
        return "vcd"
    if kind == "model":
        return "model"
    if ext == ".pdf":
        return "pdf"
    if kind in ("document", "code") and ext in TEXT_EXTS:
        return "text"
    return KIND_VIEWER.get(kind, "download")
