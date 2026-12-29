"""Mobile chat attachment context (offline agent_loop path).

Text files are read locally. Images are sent to the user's primary
OpenAI-compatible provider as vision input. If the provider cannot process
images, a visible marker is returned instead of silently dropping the image.
"""
from __future__ import annotations

import base64
import os
from pathlib import Path
from typing import Any


_MAX_IMAGES = 12


def _upload_path(url: str) -> Path:
    base = Path(os.environ.get("SASES_UPLOAD_DIR") or "uploads")
    name = str(url or "").split("?", 1)[0].rstrip("/").split("/")[-1]
    return base / name


def _vision_describe(data_uri: str, name: str) -> str:
    from .swarm.llm_parser import client

    resp = client.chat.completions.create(
        messages=[{
            "role": "user",
            "content": [
                {"type": "text", "text": "直接描述图片内容、文字、场景，100字以内。只输出描述，不要分析过程。"},
                {"type": "image_url", "image_url": {"url": data_uri}},
            ],
        }],
        max_tokens=300,
    )
    msg = resp.choices[0].message
    text = str(getattr(msg, "content", "") or "").strip()
    if not text:
        return "[视觉模型未返回描述]"
    return text[:500]


def attachments_ai_context(attachments: Any) -> str:
    if not isinstance(attachments, list):
        return ""
    parts = []
    for att in attachments[:_MAX_IMAGES]:
        if not isinstance(att, dict):
            continue
        url = str(att.get("url") or att.get("path") or "").strip()
        name = str(att.get("name") or att.get("original_name") or url.split("/")[-1] or "attachment")
        kind = str(att.get("type") or att.get("kind") or "").lower()
        mime = str(att.get("mime_type") or "").lower()
        low = url.lower()
        is_image = kind == "image" or mime.startswith("image/") or low.endswith(
            (".png", ".jpg", ".jpeg", ".jpe", ".jfif", ".gif", ".webp", ".bmp"))
        if not url:
            parts.append("[附件 %s 缺少路径]" % name)
            continue
        path = _upload_path(url)
        if not path.is_file():
            parts.append("[附件 %s 不存在]" % name)
            continue
        try:
            if is_image:
                raw = path.read_bytes()
                if len(raw) > 4 * 1024 * 1024:
                    parts.append("[图片 %s 过大，未发送视觉模型]" % name)
                    continue
                ext = path.suffix.lower()
                mime_type = "image/png"
                if ext in (".jpg", ".jpeg", ".jpe", ".jfif"):
                    mime_type = "image/jpeg"
                elif ext == ".gif":
                    mime_type = "image/gif"
                elif ext == ".webp":
                    mime_type = "image/webp"
                data_uri = "data:" + mime_type + ";base64," + base64.b64encode(raw).decode()
                try:
                    desc = _vision_describe(data_uri, name)
                    parts.append("[用户发了一张图片 %s] 图片描述：%s" % (name, desc))
                except Exception as exc:
                    parts.append("[图片 %s 视觉描述失败：%s]" % (name, str(exc)[:120]))
            else:
                text = path.read_text(encoding="utf-8", errors="replace")[:5000]
                parts.append("[用户发了一个文件 %s] 内容：\n%s" % (name, text))
        except Exception as exc:
            parts.append("[附件 %s 读取失败：%s]" % (name, str(exc)[:120]))
    return "\n\n".join(parts)
