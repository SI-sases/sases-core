from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.services.message import attachments as attachments_mod


def test_multiple_images_are_all_preserved(monkeypatch):
    monkeypatch.setattr(attachments_mod, "_enrich_attachment", lambda content: content)
    items = [
        {"url": "/uploads/a.png", "type": "image", "name": "a.png"},
        {"url": "/uploads/b.jpg", "type": "image", "name": "b.jpg"},
        {"url": "/uploads/c.webp", "mime_type": "image/webp", "name": "c.webp"},
        {"url": "/uploads/d.pdf", "name": "d.pdf", "size": 42},
    ]
    context = attachments_mod.attachments_ai_context(items)
    assert "[IMAGE]:/uploads/a.png" in context
    assert "[IMAGE]:/uploads/b.jpg" in context
    assert "[IMAGE]:/uploads/c.webp" in context
    assert "[FILE]:/uploads/d.pdf" in context
