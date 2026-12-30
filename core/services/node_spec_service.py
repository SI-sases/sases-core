"""Single source of truth for node port specifications."""
from __future__ import annotations

from core.services import game_character_library

PORT_TYPES = {
    "si.media.audio.load": {"in": [], "out": ["audio"]},
    "si.media.audio.trim": {"in": ["audio"], "out": ["audio"]},
    "si.media.video.load": {"in": [], "out": ["video"]},
    "si.media.video.export": {"in": ["video"], "out": []},
    "si.media.video.trim": {"in": ["video"], "out": ["video"]},
    "si.media.video.transcode": {"in": ["video"], "out": ["video"]},
    "si.media.video.thumbnail": {"in": ["video"], "out": ["image"]},
    "si.document.read": {"in": [], "out": ["text"]},
    "si.document.write": {"in": [], "out": ["document"]},
    "si.image.load": {"in": [], "out": ["image"]},
    "si.image.crop": {"in": ["image"], "out": ["image"]},
    "si.image.resize": {"in": ["image"], "out": ["image"]},
    "si.image.export": {"in": ["image"], "out": []},
    "si.image.mask": {"in": ["image"], "out": ["image"]},
    "si.image.composite": {"in": [], "out": ["image"]},
    "si.image.adjust": {"in": ["image"], "out": ["image"]},
    "si.media.audio.concat": {"in": ["audio"], "out": ["audio"]},
    "si.media.video.concat": {"in": ["video"], "out": ["video"]},
    "si.media.video.extract_audio": {"in": ["video"], "out": ["audio"]},
    "si.media.video.mux_audio": {"in": ["video", "audio"], "out": ["video"]},
    "si.media.audio_to_video": {"in": ["audio"], "out": ["video"]},
    "si.compose.video": {"in": ["image", "audio"], "out": ["video"]},
    "si.3d.box": {"in": [], "out": ["geometry"]},
    "si.3d.import": {"in": [], "out": ["geometry"]},
    "si.3d.image": {"in": ["image"], "out": ["geometry"]},
    "si.3d.transform": {"in": ["geometry"], "out": ["geometry"]},
    "si.3d.export": {"in": ["geometry"], "out": []},
    "si.3d.render": {"in": ["geometry"], "out": ["video"]},
    "si.midi.device.input": {"in": [], "out": ["midi"]},
    "si.midi.device.output": {"in": ["midi"], "out": []},
    "si.audio.device.input": {"in": [], "out": ["audio"]},
    "si.audio.device.output": {"in": ["audio"], "out": []},
    "si.music.project": {"in": [], "out": ["score"]},
    "si.music.score": {"in": [], "out": ["score"]},
    "si.music.synth": {"in": ["score"], "out": ["audio"]},
    "si.music.render": {"in": ["score"], "out": ["audio"]},
    "si.music.instrument": {"in": ["midi"], "out": ["audio"]},
    "si.music.midi.import": {"in": [], "out": ["score"]},
    "si.music.midi.export": {"in": ["score"], "out": ["midi"]},
    "si.music.audio.load": {"in": [], "out": ["audio"]},
    "si.music.audio.export": {"in": ["audio"], "out": []},
    "si.capability.run": {"in": ["any"], "out": ["any"]},
    "si.output": {"in": ["any"], "out": []},
    "si.group": {"in": ["any"], "out": ["any"]},
    "si.color.value": {"in": [], "out": ["color"]},
    "si.color.palette": {"in": [], "out": ["palette"]},
    "si.color.mix": {"in": ["color", "color"], "out": ["color"]},
    "si.game.root": {"in": ["palette", "layout", "nav", "audio"], "out": ["game"]},
    "si.game.layout": {"in": ["any"], "out": ["layout"]},
    "si.game.panel": {"in": ["any"], "out": ["panel"]},
    "si.game.text": {"in": [], "out": ["text"]},
    "si.game.image": {"in": [], "out": ["image"]},
    "si.game.button": {"in": [], "out": ["button"]},
    "si.game.nav": {"in": [], "out": ["nav"]},
    "si.game.station": {"in": [], "out": ["station"]},
    "si.game.audio": {"in": ["audio"], "out": ["audio"]},
}
for _character in game_character_library.CHARACTERS:
    PORT_TYPES[_character["node_uid"]] = {"in": [], "out": ["character"]}

PORTS = {
    uid: {
        "in": [{"name": t, "type": t} for t in spec.get("in", [])],
        "out": [{"name": t, "type": t} for t in spec.get("out", [])],
    }
    for uid, spec in PORT_TYPES.items()
}


PORTS["si.image.composite"] = {
    "in": [
        {"name": "base", "type": "image"},
        {"name": "overlay", "type": "image"},
        {"name": "mask", "type": "mask"},
    ],
    "out": [{"name": "image", "type": "image"}],
}
PORTS["si.image.mask"] = {
    "in": [{"name": "image", "type": "image"}, {"name": "mask", "type": "mask"}],
    "out": [{"name": "image", "type": "image"}],
}
PORTS["si.compose.video"] = {
    "in": [
        {"name": "images", "type": "image", "multiple": True},
        {"name": "audio", "type": "audio"},
    ],
    "out": [{"name": "video", "type": "video"}],
}
PORTS["si.capability.run"] = {
    "in": [{"name": "input", "type": "any"}],
    "out": [{"name": "output", "type": "any"}],
}
PORTS["si.color.mix"] = {
    "in": [{"name": "a", "type": "color"}, {"name": "b", "type": "color"}],
    "out": [{"name": "color", "type": "color"}],
}
PORTS["si.color.palette"] = {
    "in": [],
    "out": [{"name": "palette", "type": "palette"}],
}
PORTS["si.color.value"] = {
    "in": [],
    "out": [{"name": "color", "type": "color"}],
}
PORTS["si.game.root"] = {
    "in": [
        {"name": "theme", "type": "palette"},
        {"name": "layout", "type": "layout"},
        {"name": "nav", "type": "nav"},
        {"name": "audio", "type": "audio"},
    ],
    "out": [{"name": "game", "type": "game"}],
}
PORTS["si.game.layout"] = {
    "in": [{"name": "children", "type": "any", "multiple": True}],
    "out": [{"name": "layout", "type": "layout"}],
}
PORTS["si.game.panel"] = {
    "in": [{"name": "children", "type": "any", "multiple": True}],
    "out": [{"name": "panel", "type": "panel"}],
}
PORTS["si.game.nav"] = {
    "in": [],
    "out": [{"name": "nav", "type": "nav"}],
}
PORTS["si.game.station"] = {
    "in": [],
    "out": [{"name": "station", "type": "station"}],
}


def ports_for(node_type: str) -> dict:
    """Return named port definitions, with legacy type-only specs normalized."""
    spec = PORTS.get(node_type)
    if spec:
        return spec
    simple = PORT_TYPES.get(node_type) or {}
    return {
        "in": [{"name": t, "type": t} for t in simple.get("in", [])],
        "out": [{"name": t, "type": t} for t in simple.get("out", [])],
    }


CONFIG_FIELDS = {
    "si.media.video.load": [["path", "视频路径"]],
    "si.media.audio.load": [["path", "音频路径"]],
    "si.image.load": [["path", "图片路径"]],
    "si.media.video.trim": [["path", "源视频"], ["start", "开始"], ["end", "结束"], ["output", "输出路径（可选）"]],
    "si.media.video.transcode": [["path", "源视频"], ["width", "宽"], ["height", "高"], ["fps", "帧率"], ["bitrate", "码率"], ["output", "输出路径（可选）"]],
    "si.media.video.thumbnail": [["path", "源视频"], ["time", "时间点"], ["width", "宽"], ["output", "输出路径（可选）"]],
    "si.media.video.concat": [["inputs", "视频列表（每行一个）", True], ["output", "输出路径（可选）"]],
    "si.media.video.extract_audio": [["path", "源视频"], ["output", "输出路径（可选）"]],
    "si.media.video.mux_audio": [["video", "视频"], ["audio", "音频"], ["output", "输出路径（可选）"]],
    "si.media.audio_to_video": [["path", "音频路径"], ["width", "宽"], ["height", "高"], ["fps", "帧率"], ["output", "输出路径（可选）"]],
    "si.media.audio.concat": [["inputs", "音频列表（每行一个）", True], ["output", "输出路径（可选）"]],
    "si.media.audio.trim": [["path", "音频"], ["start", "开始"], ["end", "结束"], ["output", "输出路径（可选）"]],
    "si.media.video.export": [["path", "源视频"], ["format", "格式"], ["output", "输出路径（可选）"]],
    "si.music.midi.import": [["path", "MIDI 文件"]],
    "si.music.audio.load": [["path", "音乐音频文件"]],
    "si.music.audio.export": [["format", "格式 wav/mp3/flac/ogg/m4a"], ["bitrate", "码率（可选）"], ["sample_rate", "采样率（可选）"], ["output", "输出路径（可选）"]],
    "si.image.crop": [["x", "X"], ["y", "Y"], ["width", "宽度"], ["height", "高度"], ["output", "输出路径（可选）"]],
    "si.image.resize": [["width", "宽度"], ["height", "高度"], ["output", "输出路径（可选）"]],
    "si.image.adjust": [["brightness", "亮度"], ["contrast", "对比度"], ["saturation", "饱和度"], ["output", "输出路径（可选）"]],
    "si.image.mask": [["invert", "反转蒙版"], ["output", "输出路径（可选）"]],
    "si.image.composite": [["width", "画布宽度"], ["height", "画布高度"], ["x", "叠加 X"], ["y", "叠加 Y"], ["opacity", "叠加透明度"], ["blend", "混合模式"], ["output", "输出路径（可选）"]],
    "si.image.export": [["format", "格式 png/jpg/webp"], ["quality", "质量（1-100）"], ["output", "输出路径（可选）"]],
    "si.compose.video": [["width", "宽（0=按图片）"], ["height", "高（0=按图片）"], ["fps", "帧率"], ["fit", "缩放方式 contain/cover/stretch"], ["background", "背景色"], ["duration", "时长（秒，0=按音频/图片）"], ["image_duration", "每张图片时长"], ["audio_loop", "循环音频 true/false"], ["output", "输出路径（可选）"]],
    "si.game.audio": [["loop", "循环播放 true/false"], ["volume", "音量 0-1"]],
    "si.document.read": [["path", "文档路径"], ["max_chars", "最大字符"]],
    "si.document.write": [["format", "格式 docx/xlsx/pptx"], ["heading", "标题"], ["lines", "正文（每行一段）", True], ["slides", "PPT 标题（每行一页）", True], ["output", "输出路径（可选）"]],
    "si.3d.image": [["path", "图片路径"], ["width", "宽度"], ["depth", "深度"], ["relief", "浮雕高度"], ["resolution", "分辨率"]],
    "si.3d.export": [["format", "格式 stl/obj"]],
    "si.3d.render": [["frames", "帧数"], ["fps", "帧率"], ["width", "宽度"], ["height", "高度"]],
    "si.capability.run": [["capability_id", "能力 ID，例如 sases.artifact.inspect"], ["params", "参数 JSON（可选）", True]],
    "si.agent": [["agent_id", "智能体/模型 ID（留空使用主智能体）"], ["prompt", "提示词", True]],
    "si.subagent": [["agent_id", "智能体/模型 ID（留空使用主智能体）"], ["prompt", "提示词", True]],
}
