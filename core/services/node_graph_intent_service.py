"""Turn a natural-language edit request into a graph patch proposal."""
from __future__ import annotations

import asyncio
import json
import re

from core.services import chat_service, node_catalog_service, node_graph_service, node_graph_context_service, image_ocr_service, capability_service
from .file_reference_service import reference_instruction, normalize_file_references

PROMPT = """你是 SASES 节点编辑器的白盒图规划器。
只输出 JSON，不要解释。
格式：{"ops":[ ... ]}
只允许这些 op：add_node, move, update_node, remove, connect, disconnect。
add_node 必须有 id, node_type, x, y, z, config。
connect 必须带 from, to，并使用可用节点 ports 中的 from_port/to_port。
只能使用给出的 node_type，不能编造节点类型。

必须完成完整链路，不要只生成孤立节点：
- 用户给图片：创建 si.image.load，config.path 填附件 url/file_id，输出 image。
- 图片建模：si.image.load -> si.3d.image（image 端口）-> si.3d.transform（可选，geometry）。
- 3D 视频：si.3d.render（geometry 输入，输出 video），MP4 最终输出。
- 视频和音频：si.media.video.load（video）、si.media.audio.load（audio）分别接入
  si.media.video.mux_audio 的 video/audio 端口，再输出 video。加载节点的
  config.path 必须填真实附件 url/file_id；缺少 path 时不要生成可运行流程，
  应在用户补充附件后再连线。
- 多音频/多视频：多个相同类型节点接入 si.media.audio.concat 或
  si.media.video.concat 的同一输入端口（支持多条边）。
- 最终结果必须接入 si.output（any），并保留完整节点/连线，让用户看到白盒。
- si.capability.run 的 config.capability_id 必须严格来自下方“可用能力”列表，不能编造不存在的能力 ID；字段名必须是 capability_id，不要使用 capability、name 或 title。并在 config.params 中填写所需参数。缺少 capability_id 或使用不存在的能力无法运行。
- 不要用 si.user / si.agent / si.task 冒充媒体或 3D 执行链。
- 没有输入附件时，不能凭空生成需要真实输入文件的流程；可以生成合法参数化节点并明确所需配置。
- 对不需要外部文件、可以用合法默认参数生成内容的节点（例如音乐乐谱与合成），必须生成实际可运行的默认配置，不要写“需要填写/待配置”等占位文本。
- 音乐乐谱示例：si.music.score.config.score 必须是对象 {"tempo":120,"tracks":[{"instrument":"sine","notes":[{"pitch":69,"start":0,"duration":1,"velocity":0.8}]}]}，不能是字符串或空对象。si.music.synth 接收 score 输入，输出 audio。
- 节点端口以 catalog 的 ports 为准；不要使用节点不存在的端口。
- 服务端只提供相关节点的详细端口；若需要的节点在下方索引中但不在详细候选，先只返回 {"ops": [], "need_nodes": ["关键词"]}，服务端会补充该节点详情后重新调用。不要猜测未提供端口的节点配置。
- 可用节点总数可能持续增长；不要要求把所有节点全文塞进上下文。

用户需求：{request}
当前图：{graph}
可用节点（详细候选）：{catalog}
全部节点索引（node_type=标题）：
{catalog_index}
可用能力（只能使用这些 id 作为 si.capability.run.config.capability_id）：
{capabilities}
"""


def _extract_json(text: str) -> dict:
    text = (text or "").strip()
    try:
        return json.loads(text)
    except Exception:
        pass
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("model did not return JSON")
    return json.loads(m.group(0))


_CJK_RE = re.compile(r"[\u4e00-\u9fff]+")
_WORD_RE = re.compile(r"[a-zA-Z0-9_]{2,}")
_STOP_TERMS = {"当前", "这个", "一个", "请把", "帮我", "可以", "需要", "使用", "节点", "一下", "以及", "然后", "如果", "的时"}
_NODE_ALIASES = {
    "ppt": ("pptx", "文档", "docx", "演示"),
    "幻灯片": ("pptx", "文档", "演示"),
    "剪辑": ("视频", "裁剪", "拼接", "转码", "音频"),
    "混音": ("mux", "音频", "video"),
    "配乐": ("音乐", "music", "audio"),
    "角色": ("character", "云宠角色"),
    "站房": ("station", "基地站房"),
    "主题": ("palette", "颜色", "色板"),
    "音乐": ("music", "音频", "game.audio"),
}
_BASE_NODE_TYPES = (
    "si.output", "si.color.palette", "si.game.root", "si.game.layout",
    "si.game.text", "si.game.audio",
)


def _query_terms(text: str) -> set[str]:
    s = str(text or "").lower()
    terms = set(_WORD_RE.findall(s))
    for seq in _CJK_RE.findall(s):
        if len(seq) <= 8:
            terms.add(seq)
        for i in range(max(0, len(seq) - 1)):
            terms.add(seq[i:i + 2])
    for key, aliases in _NODE_ALIASES.items():
        if key in s:
            terms.update(aliases)
    return {t for t in terms if t and t not in _STOP_TERMS}


def _node_score(node: dict, terms: set[str], raw_query: str) -> int:
    uid = str(node.get("node_type") or "").lower()
    title = str(node.get("title") or "").lower()
    desc = str(node.get("description") or "").lower()
    score = 0
    for term in terms:
        if term in title:
            score += 7
        elif term in desc:
            score += 4
        elif term in uid:
            score += 3
    if raw_query and raw_query.lower() in (title + " " + desc + " " + uid):
        score += 10
    return score


def _select_nodes(allowed: list[dict], request: str, graph: dict, limit: int = 28,
                  extra_terms: list[str] | None = None) -> list[dict]:
    """Bounded planner context: current-graph types + base tools + retrieved nodes."""
    query = (str(request or "") + " " + " ".join(str(x) for x in (extra_terms or []))).strip()
    terms = _query_terms(query)
    current = []
    for n in (graph or {}).get("nodes") or []:
        uid = str((n or {}).get("node_type") or "")
        if uid and uid not in current:
            current.append(uid)
    by_uid = {str(n.get("node_type")): n for n in allowed}
    selected: list[dict] = []
    seen: set[str] = set()

    def add(node: dict | None) -> None:
        if not node:
            return
        uid = str(node.get("node_type") or "")
        if uid and uid not in seen and len(selected) < limit:
            selected.append(node)
            seen.add(uid)

    for uid in current[:10]:
        add(by_uid.get(uid))
    for uid in _BASE_NODE_TYPES:
        add(by_uid.get(uid))
    ranked = sorted(allowed, key=lambda n: (_node_score(n, terms, query), str(n.get("title") or "")), reverse=True)
    for node in ranked:
        add(node)
        if len(selected) >= limit:
            break
    return selected


async def propose(user_id: int, owner_sases_id: str, graph_uid: str, request: str, attachments: list | None = None, references: list | None = None, agent_id: str = "") -> dict:
    g = node_graph_service.get_graph(owner_sases_id, graph_uid)
    if not g:
        raise KeyError("graph not found")
    catalog = node_catalog_service.list_nodes(owner_sases_id)
    from core.services import node_spec_service
    from core.services.node_catalog_service import OFFICIAL
    _descriptions = {str(uid): str(desc) for uid, _title, desc in OFFICIAL}
    allowed = [{"node_type": n["node_uid"], "title": n.get("title", ""), "scope": n.get("scope", ""),
                "description": _descriptions.get(str(n["node_uid"]), n.get("description") or ""),
                "ports": node_spec_service.ports_for(str(n["node_uid"])),
                "config_fields": n.get("config_fields") or []} for n in catalog]
    extra = ""
    if attachments:
        details = []
        for a in attachments[:3]:
            if not isinstance(a, dict):
                continue
            details.append("附件：" + str(a.get("name") or "") + " url=" + str(a.get("url") or "") + " file_id=" + str(a.get("file_id") or ""))
            desc = await asyncio.to_thread(image_ocr_service.describe_attachment, user_id, a)
            name = desc.get("name") or a.get("name") or ""
            text = (desc.get("text") or "").strip()
            if text.startswith("[OCR unavailable"):
                text = ""
            if text:
                details.append(f"图片 {name} 的文字：\n{text}")
            else:
                details.append(f"图片 {name}（{desc.get('width',0)}x{desc.get('height',0)}，未识别到文字）")
        if details:
            extra = "\n用户附带图片，已做本地 OCR：\n" + "\n".join(details)
    references = normalize_file_references(references)
    if references:
        try:
            extra += "\n用户引用文件/节点：\n" + json.dumps(references[:6], ensure_ascii=False)[:6000]
            extra += reference_instruction(references)
        except Exception:
            pass
    caps = capability_service.list_capabilities()
    cap_list = [{"id": c.get("id"), "title": c.get("title"), "inputs": c.get("inputs") or [],
                 "params": c.get("params") or []} for c in caps]
    selected = _select_nodes(allowed, request, g.get("graph") or {}, limit=28)
    catalog_index = "; ".join(
        str(n.get("node_type") or "") + "=" + str(n.get("title") or "") for n in allowed)

    def _planner_prompt(nodes: list[dict]) -> str:
        return (PROMPT.replace("{request}", (request + extra)[:12000])
                .replace("{graph}", node_graph_context_service.build(
                    g.get("graph") or {}, text=request, max_chars=12000))
                .replace("{catalog}", json.dumps(nodes, ensure_ascii=False))
                .replace("{catalog_index}", catalog_index)
                .replace("{capabilities}", json.dumps(cap_list, ensure_ascii=False)[:6000]))

    last_exc = None
    data = None
    usage = {}
    text = ""
    for _attempt in range(3):
        prompt = _planner_prompt(selected)
        try:
            if agent_id:
                text = await chat_service.call_agent_chat(user_id, str(agent_id), prompt)
                usage = {}
            else:
                result = await chat_service.call_default_agent_chat(user_id, prompt, return_usage=True)
                if isinstance(result, tuple):
                    text, usage = result
                else:
                    text, usage = result, {}
            data = _extract_json(text)
        except Exception as exc:
            last_exc = exc
            if _attempt < 2:
                await asyncio.sleep(0.6)
            continue
        need_nodes = data.get("need_nodes")
        ops_now = data.get("ops")
        if isinstance(need_nodes, list) and need_nodes and (not isinstance(ops_now, list) or not ops_now):
            terms = [str(x).strip() for x in need_nodes[:8] if str(x).strip()]
            selected = _select_nodes(allowed, request, g.get("graph") or {}, limit=28, extra_terms=terms)
            if _attempt < 2:
                await asyncio.sleep(0.2)
                continue
        if isinstance(ops_now, list):
            break
        last_exc = ValueError("missing ops")
        if _attempt < 2:
            await asyncio.sleep(0.6)
    if data is None or not isinstance(data.get("ops"), list):
        raise last_exc or ValueError("model did not return ops")
    ops = data.get("ops")
    if not isinstance(ops, list):
        raise ValueError("missing ops")
    for op in ops:
        if not isinstance(op, dict) or str(op.get("op")) != "add_node":
            continue
        if str(op.get("node_type") or "") != "si.capability.run":
            continue
        cfg = op.get("config")
        if not isinstance(cfg, dict) or cfg.get("capability_id"):
            continue
        for alt in ("capability", "capability_name"):
            value = str(cfg.get(alt) or "").strip()
            if value and capability_service.get_capability(value):
                cfg["capability_id"] = value
                cfg.pop(alt, None)
                break
    existing = {str(n.get("id")) for n in (g.get("graph") or {}).get("nodes") or []}
    used = set(existing)
    mapping = {}
    import secrets
    for op in ops:
        if not isinstance(op, dict):
            continue
        if str(op.get("op")) == "add_node":
            oid = str(op.get("id") or "")
            if not oid or oid in used:
                new_id = (oid or "node") + "_" + secrets.token_hex(2)
                while new_id in used:
                    new_id = (oid or "node") + "_" + secrets.token_hex(2)
                mapping[oid] = new_id
                op["id"] = new_id
                used.add(new_id)
    for op in ops:
        for key in ("id", "from", "to"):
            if isinstance(op, dict) and str(op.get(key) or "") in mapping:
                op[key] = mapping[str(op[key])]
    # A connect to an occupied input replaces the old edge instead of failing 400.
    edges = (g.get("graph") or {}).get("edges") or []
    extra = []
    seen = set()
    for op in ops:
        if not isinstance(op, dict) or str(op.get("op")) != "connect":
            continue
        to_id = str(op.get("to") or "")
        from_id = str(op.get("from") or "")
        for e in edges:
            if str(e.get("to") or "") != to_id:
                continue
            if str(e.get("from") or "") == from_id:
                continue
            key = (str(e.get("from") or ""), to_id)
            if key in seen:
                continue
            seen.add(key)
            extra.append({"op": "disconnect", "from": e.get("from"), "to": e.get("to"),
                          "from_port": e.get("from_slot") or e.get("from_port"),
                          "to_port": e.get("to_slot") or e.get("to_port")})
    if extra:
        ops = extra + ops
    return {"graph_uid": graph_uid, "base_version": g.get("version"), "ops": ops, "reply": text[:1000], "usage": usage}
