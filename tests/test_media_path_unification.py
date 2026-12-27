import os

from core.services import media_service, upload_service


def test_resolve_media_path_handles_uploads():
    resolved = media_service.resolve_media_path("/uploads/clip.png")
    assert resolved == os.path.join(upload_service.UPLOAD_DIR, "clip.png")


def test_resolve_media_path_keeps_local_paths():
    assert media_service.resolve_media_path("data/artifacts/a.png") == "data/artifacts/a.png"
