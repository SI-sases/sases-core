// WisdomItem —— 智维空间统一 item schema 与纯函数适配器（阶段 0：基线固化，只加不改）
// 只描述「这是什么」，不描述「长什么样」；不触碰 DOM，不接入任何现有渲染路径。
// 计划来源：docs/wisdom-scene-chat-refactor-plan.md §2.1

export const WISDOM_ITEM_KINDS = Object.freeze([
  'task',
  'user',
  'facility',
  'scene_object',
  'manifest',
  'node',
]);

// 预留 kind：当前无数据源，只定义 schema 与类型守卫，不接渲染
export const RESERVED_KINDS = Object.freeze(['facility', 'manifest']);

const KIND_SET = new Set(WISDOM_ITEM_KINDS);

function isPlainObject(v) {
  return !!v && typeof v === 'object' && !Array.isArray(v);
}

function str(v) {
  return v === null || v === undefined ? '' : String(v);
}

function firstNonEmpty() {
  for (let i = 0; i < arguments.length; i++) {
    const s = str(arguments[i]);
    if (s) return s;
  }
  return '';
}

/**
 * 构造一个 WisdomItem（纯函数，不修改入参）。
 * @param {object} spec
 * @returns {object} WisdomItem
 */
export function createWisdomItem(spec) {
  const s = isPlainObject(spec) ? spec : {};
  const kind = KIND_SET.has(s.kind) ? s.kind : 'node';
  const id = str(s.id);
  const item = {
    kind,
    id,
    slotKey: firstNonEmpty(s.slotKey, id),
    title: str(s.title),
    raw: isPlainObject(s.raw) || Array.isArray(s.raw) ? s.raw : (s.raw === undefined ? null : s.raw),
  };
  if (s.subtitle !== undefined && s.subtitle !== null) item.subtitle = str(s.subtitle);
  if (s.icon !== undefined && s.icon !== null) item.icon = str(s.icon);
  if (s.status !== undefined && s.status !== null) item.status = str(s.status);
  if (isPlainObject(s.meta)) item.meta = s.meta;
  if (Array.isArray(s.actions)) item.actions = s.actions.map(str).filter(Boolean);
  return item;
}

/** 类型守卫：是否为合法 WisdomItem */
export function isWisdomItem(v) {
  return isPlainObject(v)
    && KIND_SET.has(v.kind)
    && typeof v.id === 'string'
    && typeof v.slotKey === 'string'
    && typeof v.title === 'string'
    && 'raw' in v;
}

/** 类型守卫：是否为预留 kind（facility / manifest） */
export function isReservedKind(kind) {
  return RESERVED_KINDS.indexOf(kind) !== -1;
}

/** 类型守卫：是否为 facility / manifest 占位 item */
export function isReservedItem(v) {
  return isWisdomItem(v) && isReservedKind(v.kind);
}

// ---- 适配器（纯函数，无 DOM） ----

/** 场景对象 -> WisdomItem（kind: scene_object） */
export function fromSceneObject(o, idx, total) {
  const src = isPlainObject(o) ? o : {};
  const id = firstNonEmpty(src.node_uid, src.node_id, src.id, src.sceneIndex, idx);
  return createWisdomItem({
    kind: 'scene_object',
    id,
    slotKey: id,
    title: firstNonEmpty(src.title, src.name, src.label, id),
    subtitle: firstNonEmpty(src.subtitle, src.desc, src.description),
    icon: firstNonEmpty(src.icon, src.emoji),
    status: firstNonEmpty(src.status, src.state),
    meta: { index: idx, total: total },
    actions: ['open', 'menu'],
    raw: o,
  });
}

/** 任务 -> WisdomItem（kind: task） */
export function fromTask(t, idx, total) {
  const src = isPlainObject(t) ? t : {};
  const id = firstNonEmpty(src.id, src.task_id, src.taskId, idx);
  return createWisdomItem({
    kind: 'task',
    id,
    slotKey: id,
    title: firstNonEmpty(src.title, src.name, src.label, id),
    subtitle: firstNonEmpty(src.subtitle, src.desc, src.description),
    icon: firstNonEmpty(src.icon, src.emoji),
    status: firstNonEmpty(src.status, src.state),
    meta: { index: idx, total: total },
    actions: ['open'],
    raw: t,
  });
}

/** 用户/演示节点 -> WisdomItem（kind: user） */
export function fromUserOrDemo(item, i, total) {
  const src = isPlainObject(item) ? item : {};
  const id = firstNonEmpty(src.id, src.uid, src.label, src.name, i);
  return createWisdomItem({
    kind: 'user',
    id,
    slotKey: id,
    title: firstNonEmpty(src.label, src.name, src.title, id),
    subtitle: firstNonEmpty(src.subtitle, src.desc, src.description),
    icon: firstNonEmpty(src.icon, src.avatar, src.emoji),
    status: firstNonEmpty(src.status, src.state),
    meta: { index: i, total: total },
    actions: ['open'],
    raw: item,
  });
}

/** 图节点 -> WisdomItem（kind: node） */
export function fromNode(m, i, total) {
  const src = isPlainObject(m) ? m : {};
  const id = firstNonEmpty(src.node_uid, src.node_id, src.id, src.title, i);
  return createWisdomItem({
    kind: 'node',
    id,
    slotKey: id,
    title: firstNonEmpty(src.title, src.name, src.label, id),
    subtitle: firstNonEmpty(src.subtitle, src.desc, src.description),
    icon: firstNonEmpty(src.icon, src.emoji),
    status: firstNonEmpty(src.status, src.state),
    meta: { index: i, total: total },
    actions: ['open', 'menu'],
    raw: m,
  });
}

// ---- 预留占位（facility / manifest）：当前无数据源，只做占位与类型守卫 ----

/** facility 占位适配器：不接渲染，仅返回带 kind 的占位 item */
export function fromFacility(f, idx, total) {
  const src = isPlainObject(f) ? f : {};
  const id = firstNonEmpty(src.id, src.facility_id, src.facilityType, idx);
  return createWisdomItem({
    kind: 'facility',
    id,
    slotKey: id,
    title: firstNonEmpty(src.title, src.name, src.label, id),
    subtitle: firstNonEmpty(src.subtitle, src.desc, src.description),
    icon: firstNonEmpty(src.icon, src.emoji),
    status: firstNonEmpty(src.status, src.state),
    meta: { index: idx, total: total, placeholder: true },
    actions: [],
    raw: f,
  });
}

/** manifest 占位适配器：不接渲染，仅返回带 kind 的占位 item */
export function fromManifest(mf, idx, total) {
  const src = isPlainObject(mf) ? mf : {};
  const id = firstNonEmpty(src.id, src.manifest_id, src.node_uid, idx);
  return createWisdomItem({
    kind: 'manifest',
    id,
    slotKey: id,
    title: firstNonEmpty(src.title, src.name, src.label, id),
    subtitle: firstNonEmpty(src.subtitle, src.desc, src.description),
    icon: firstNonEmpty(src.icon, src.emoji),
    status: firstNonEmpty(src.status, src.state),
    meta: { index: idx, total: total, placeholder: true },
    actions: [],
    raw: mf,
  });
}

export const WisdomItem = Object.freeze({
  KINDS: WISDOM_ITEM_KINDS,
  RESERVED_KINDS,
  create: createWisdomItem,
  isWisdomItem,
  isReservedKind,
  isReservedItem,
  fromSceneObject,
  fromTask,
  fromUserOrDemo,
  fromNode,
  fromFacility,
  fromManifest,
});

export default WisdomItem;
