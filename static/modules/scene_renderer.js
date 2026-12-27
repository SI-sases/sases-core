// SceneRenderer —— 智维空间渲染统一（阶段 1：槽位 + 事件绑定）
// 计划来源：docs/wisdom-scene-chat-refactor-plan.md §3 阶段 1
// 边界：只接管「槽位计算 / 挂载 / 右键·长按·dataset.longpress 去重 / 全局关闭菜单」，
//       不接管 DOM 工厂（视觉）、菜单内容与业务动作（仍留在 discover.js），
//       不接管画布 wheel / 平移 / pinch 手势。
// 回滚：window.__SASES_SCENE_RENDERER__ === false 时 discover.js 走原内联分支。

export const SCENE_RENDERER_FLAG = '__SASES_SCENE_RENDERER__';

/** 开关默认开启；显式设为 false / 'false' 时回退旧内联分支。 */
export function isSceneRendererEnabled() {
  try {
    const v = window[SCENE_RENDERER_FLAG];
    return !(v === false || v === 'false');
  } catch (e) {
    return true;
  }
}

// 槽位 kind 映射：必须与迁移前 sceneSlot 调用完全一致（scene_object → 'scene'，node → 'node'，task → 'task'，user → 'user'）。
export const SLOT_KIND = Object.freeze({
  scene_object: 'scene',
  node: 'node',
  task: 'task',
  user: 'user',
});

/** 统一 item 归一化：只补齐 kind / id / slotKey / index / total，不改变业务字段。 */
export function normalize(kind, raw, index, total) {
  const src = raw && typeof raw === 'object' ? raw : {};
  const idx = Number(index) || 0;
  const count = Number(total) || 0;
  let id = '';
  if (kind === 'scene_object') id = src.node_uid || src.node_id || idx;
  else if (kind === 'node') id = src.node_uid || src.title || idx;
  else if (kind === 'user') id = src.id || src.label || idx;
  else id = src.id || src.node_uid || src.title || idx;
  return {
    kind: String(kind || ''),
    slotKind: SLOT_KIND[kind] || String(kind || ''),
    id: String(id),
    slotKey: String(id),
    index: idx,
    total: count,
    raw,
  };
}

/** 槽位布局：委托给调用方注入的 sceneSlot（保持算法与现状完全一致）。 */
export function layout(item, sceneSlotFn) {
  if (typeof sceneSlotFn !== 'function') return null;
  const it = item || {};
  return sceneSlotFn(it.slotKind || it.kind, it.slotKey, it.index, it.total);
}

/** 把槽位坐标写到元素上（与迁移前 el.style.left/top 写法一致）。 */
export function applySlot(el, slot) {
  if (!el || !slot) return;
  el.style.left = slot.left + 'px';
  el.style.top = slot.top + 'px';
}

/**
 * 挂载：归一化 → 布局 → 写坐标 → 交给调用方的 DOM 工厂 → 追加到容器。
 * @returns {HTMLElement|null}
 */
export function mount(container, kind, raw, index, total, opts) {
  const o = opts || {};
  if (!container || typeof o.render !== 'function') return null;
  const item = normalize(kind, raw, index, total);
  const slot = layout(item, o.sceneSlot);
  const el = o.render(item, slot);
  if (!el) return null;
  applySlot(el, slot);
  container.appendChild(el);
  return el;
}

/** 全局关闭菜单：pointerdown 落在菜单外即移除（与迁移前 setTimeout(0) 注册方式一致）。 */
export function bindGlobalClose(menu) {
  if (!menu) return;
  setTimeout(function () {
    document.addEventListener('pointerdown', function close(ev) {
      if (!menu.contains(ev.target)) {
        menu.remove();
        document.removeEventListener('pointerdown', close);
      }
    });
  }, 0);
}

/**
 * 交互绑定：右键 / 长按 650ms / dataset.longpress 去重 / 全局关闭。
 * 菜单内容与业务动作由调用方通过 openMenu(x, y) 提供。
 * @param {HTMLElement} el
 * @param {object} opts { openMenu(x,y), longpressMs?, onContextMenu?, onLongpress?, extraPointerMove? }
 */
export function bindInteractions(el, opts) {
  const o = opts || {};
  if (!el || typeof o.openMenu !== 'function') return;
  const delay = Number(o.longpressMs) > 0 ? Number(o.longpressMs) : 650;
  let holdTimer = null;

  el.oncontextmenu = function (ev) {
    ev.preventDefault();
    ev.stopPropagation();
    if (typeof o.onContextMenu === 'function') o.onContextMenu(ev);
    o.openMenu(ev.clientX, ev.clientY);
  };

  el.addEventListener('pointerdown', function (ev) {
    if (ev.pointerType === 'mouse') return;
    const x = ev.clientX;
    const y = ev.clientY;
    holdTimer = setTimeout(function () {
      el.dataset.longpress = '1';
      if (typeof o.onLongpress === 'function') o.onLongpress(x, y);
      o.openMenu(x, y);
    }, delay);
  });
  el.addEventListener('pointerup', function () { clearTimeout(holdTimer); });
  el.addEventListener('pointercancel', function () { clearTimeout(holdTimer); });
  if (o.extraPointerMove) {
    el.addEventListener('pointermove', function () { clearTimeout(holdTimer); });
  }
}

/** 长按后抬手不触发 click（dataset.longpress 去重）。返回 true 表示本次 click 应被吞掉。 */
export function consumeLongpress(el) {
  if (el && el.dataset && el.dataset.longpress === '1') {
    el.dataset.longpress = '';
    return true;
  }
  return false;
}

export const SceneRenderer = {
  FLAG: SCENE_RENDERER_FLAG,
  isEnabled: isSceneRendererEnabled,
  normalize,
  layout,
  applySlot,
  mount,
  bindInteractions,
  bindGlobalClose,
  consumeLongpress,
};

try {
  if (typeof window !== 'undefined') window.SceneRenderer = SceneRenderer;
} catch (e) {}

export default SceneRenderer;
