/* SASES 节点编辑器 · 通用图层面板 (B1)
 * 经典 script，加载于页面所有原有脚本之后。
 * 只做 DOM 注入 + 包装 render/apply，不改动原有节点编辑/图片合成图层逻辑。
 */
(function () {
  'use strict';

  if (window.__sasesLayersUI) return;
  window.__sasesLayersUI = true;

  // ---------- 小工具 ----------
  function safeSay(msg) {
    try {
      if (typeof say === 'function') say(msg);
      else if (typeof toast === 'function') toast(msg, 'info');
    } catch (e) { /* 静默 */ }
  }

  function safeToast(msg, type) {
    try {
      if (typeof toast === 'function') toast(msg, type || 'info');
      else safeSay(msg);
    } catch (e) { /* 静默 */ }
  }

  function getGraph() {
    try {
      // 顶层 let graph 是全局词法绑定，直接引用，不用 window.graph
      if (typeof graph === 'undefined' || !graph) return null;
      return graph;
    } catch (e) { return null; }
  }

  function getLayers() {
    const g = getGraph();
    if (!g || !g.graph) return null;
    if (!Array.isArray(g.graph.layers)) return null;
    return g.graph.layers;
  }

  function ensureLayers() {
    const g = getGraph();
    if (!g) return null;
    if (!g.graph) g.graph = {};
    if (!Array.isArray(g.graph.layers)) g.graph.layers = [];
    return g.graph.layers;
  }

  function getNodes() {
    const g = getGraph();
    if (!g || !g.graph) return [];
    return Array.isArray(g.graph.nodes) ? g.graph.nodes : [];
  }

  function findLayer(id) {
    const layers = getLayers();
    if (!layers) return null;
    for (let i = 0; i < layers.length; i++) {
      if (layers[i] && layers[i].id === id) return layers[i];
    }
    return null;
  }

  function genId() {
    let id = 'layer_' + Date.now().toString(36) + '_' + Math.random().toString(36).slice(2, 8);
    let guard = 0;
    while (findLayer(id) && guard++ < 50) {
      id = 'layer_' + Date.now().toString(36) + '_' + Math.random().toString(36).slice(2, 8);
    }
    return id;
  }

  // ---------- 当前图层 ----------
  let currentLayerId = null;

  function syncCurrentLayer() {
    const layers = getLayers();
    if (!layers || layers.length === 0) { currentLayerId = null; return; }
    if (currentLayerId != null && findLayer(currentLayerId)) return;
    currentLayerId = layers[0] && layers[0].id != null ? layers[0].id : null;
  }

  function getCurrentLayerId() {
    syncCurrentLayer();
    return currentLayerId;
  }

  // ---------- 变更提交 ----------
  async function commit() {
    try {
      void 0; // pushHistory 由面板点击捕获阶段统一记录
    } catch (e) { /* 静默 */ }
    try {
      if (typeof persist === 'function') await persist();
    } catch (e) {
      safeSay('图层保存失败：' + (e && e.message ? e.message : e));
    }
    try {
      if (typeof render === 'function') render();
    } catch (e) { /* 静默 */ }
    refreshPanel(true);
  }

  // ---------- 面板 DOM ----------
  let panelEl = null;
  let listEl = null;
  let panelOpen = false;
  let lastSignature = '';

  const CSS = `
  #sasesLayersPanel {
    position: fixed; top: 56px; right: 16px; z-index: 9999;
    width: 320px; max-width: calc(100vw - 24px);
    max-height: calc(100vh - 80px); overflow: auto;
    background: #14171c; color: #e6e9ef;
    border: 1px solid #2a2f3a; border-radius: 10px;
    box-shadow: 0 12px 32px rgba(0,0,0,.5);
    font: 13px/1.45 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "PingFang SC", "Microsoft YaHei", sans-serif;
    padding: 10px 10px 12px;
    display: none;
  }
  #sasesLayersPanel.open { display: block; }
  #sasesLayersPanel .lt-head {
    display: flex; align-items: center; gap: 8px; margin-bottom: 8px;
  }
  #sasesLayersPanel .lt-title { font-weight: 600; font-size: 13px; flex: 1; }
  #sasesLayersPanel button {
    background: #222833; color: #e6e9ef; border: 1px solid #333b49;
    border-radius: 6px; padding: 4px 8px; font-size: 12px; cursor: pointer;
    line-height: 1.2;
  }
  #sasesLayersPanel button:hover { background: #2c3442; }
  #sasesLayersPanel button.lt-primary { background: #2b5cff; border-color: #2b5cff; color: #fff; }
  #sasesLayersPanel button.lt-primary:hover { background: #3c6bff; }
  #sasesLayersPanel .lt-row {
    display: flex; align-items: center; gap: 6px;
    padding: 6px 6px; border-radius: 8px; border: 1px solid transparent;
    margin-bottom: 4px; background: #1a1f27;
  }
  #sasesLayersPanel .lt-row.current { border-color: #2b5cff; background: #1d2534; }
  #sasesLayersPanel .lt-dot {
    width: 8px; height: 8px; border-radius: 50%; flex: 0 0 8px;
    background: #3a4250;
  }
  #sasesLayersPanel .lt-row.current .lt-dot { background: #2b5cff; box-shadow: 0 0 0 3px rgba(43,92,255,.25); }
  #sasesLayersPanel .lt-name {
    flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
    cursor: pointer;
  }
  #sasesLayersPanel .lt-row.hidden .lt-name { opacity: .5; text-decoration: line-through; }
  #sasesLayersPanel .lt-actions { display: flex; gap: 3px; flex-wrap: wrap; justify-content: flex-end; }
  #sasesLayersPanel .lt-actions button { padding: 2px 5px; font-size: 11px; }
  #sasesLayersPanel .lt-empty {
    color: #8b93a3; padding: 14px 6px; text-align: center; font-size: 12px;
  }
  #sasesLayersPanel .lt-hint { color: #8b93a3; font-size: 11px; margin-top: 6px; }
  @media (max-width: 640px) {
    #sasesLayersPanel { top: auto; bottom: 12px; right: 8px; left: 8px; width: auto; max-height: 60vh; }
  }
  `;

  function injectStyle() {
    if (document.getElementById('sasesLayersStyle')) return;
    const st = document.createElement('style');
    st.id = 'sasesLayersStyle';
    st.textContent = CSS;
    document.head.appendChild(st);
  }

  function buildPanel() {
    if (panelEl) return panelEl;
    panelEl = document.createElement('div');
    panelEl.id = 'sasesLayersPanel';
    panelEl.setAttribute('role', 'dialog');
    panelEl.setAttribute('aria-label', '图层面板');

    const head = document.createElement('div');
    head.className = 'lt-head';

    const title = document.createElement('div');
    title.className = 'lt-title';
    title.textContent = '图层';

    const btnNew = document.createElement('button');
    btnNew.className = 'lt-primary';
    btnNew.textContent = '新建图层';
    btnNew.addEventListener('click', onNewLayer);

    const btnClose = document.createElement('button');
    btnClose.textContent = '关闭';
    btnClose.addEventListener('click', function () { togglePanel(false); });

    head.appendChild(title);
    head.appendChild(btnNew);
    head.appendChild(btnClose);

    listEl = document.createElement('div');
    listEl.className = 'lt-list';

    const hint = document.createElement('div');
    hint.className = 'lt-hint';
    hint.textContent = '点击图层行设为当前层（新节点归入该层）。';

    panelEl.appendChild(head);
    panelEl.appendChild(listEl);
    panelEl.appendChild(hint);
    document.body.appendChild(panelEl);
    return panelEl;
  }

  function togglePanel(force) {
    buildPanel();
    panelOpen = (typeof force === 'boolean') ? force : !panelOpen;
    panelEl.classList.toggle('open', panelOpen);
    if (panelOpen) refreshPanel(true);
  }

  // ---------- 图层操作 ----------
  async function onNewLayer() {
    const layers = ensureLayers();
    if (!layers) { safeSay('图尚未加载，无法新建图层'); return; }
    let name = null;
    try { name = window.prompt('图层名称', '图层 ' + (layers.length + 1)); } catch (e) { name = null; }
    if (name == null) return;
    name = String(name).trim() || ('图层 ' + (layers.length + 1));
    const layer = { id: genId(), name: name, visible: true, locked: false };
    layers.push(layer);
    currentLayerId = layer.id;
    await commit();
    safeToast('已新建图层：' + name, 'success');
  }

  async function onRename(layerId) {
    const layer = findLayer(layerId);
    if (!layer) return;
    let name = null;
    try { name = window.prompt('重命名图层', layer.name || ''); } catch (e) { name = null; }
    if (name == null) return;
    name = String(name).trim();
    if (!name) return;
    layer.name = name;
    await commit();
  }

  async function onToggleVisible(layerId) {
    const layer = findLayer(layerId);
    if (!layer) return;
    layer.visible = (layer.visible === false) ? true : false;
    await commit();
  }

  async function onToggleLock(layerId) {
    const layer = findLayer(layerId);
    if (!layer) return;
    layer.locked = !layer.locked;
    await commit();
  }

  async function onMove(layerId, dir) {
    const layers = getLayers();
    if (!layers) return;
    const i = layers.findIndex(function (l) { return l && l.id === layerId; });
    if (i < 0) return;
    const j = i + dir;
    if (j < 0 || j >= layers.length) return;
    const tmp = layers[i];
    layers[i] = layers[j];
    layers[j] = tmp;
    await commit();
  }

  async function onDelete(layerId) {
    const layers = getLayers();
    if (!layers) return;
    const layer = findLayer(layerId);
    if (!layer) return;
    let ok = false;
    try { ok = window.confirm('删除图层「' + (layer.name || layerId) + '」？该层节点将变为未分层。'); } catch (e) { ok = false; }
    if (!ok) return;
    const idx = layers.findIndex(function (l) { return l && l.id === layerId; });
    if (idx >= 0) layers.splice(idx, 1);
    // 清理节点引用
    const nodes = getNodes();
    for (let i = 0; i < nodes.length; i++) {
      if (nodes[i] && nodes[i].layer_id === layerId) {
        try { delete nodes[i].layer_id; } catch (e) { nodes[i].layer_id = undefined; }
      }
    }
    if (currentLayerId === layerId) {
      currentLayerId = layers.length ? (layers[0] && layers[0].id != null ? layers[0].id : null) : null;
    }
    await commit();
    safeToast('已删除图层', 'info');
  }

  async function onAssignSelected(layerId) {
    const layer = findLayer(layerId);
    if (!layer) return;
    let ids = [];
    try {
      if (typeof selectedIds !== 'undefined' && selectedIds && typeof selectedIds.forEach === 'function') {
        selectedIds.forEach(function (v) { ids.push(v); });
      }
      if (typeof selectedId !== 'undefined' && selectedId && ids.indexOf(selectedId) < 0) ids.push(selectedId);
    } catch (e) { ids = []; }
    if (!ids.length) { safeSay('请先选中节点'); return; }
    const nodes = getNodes();
    let changed = 0;
    for (let i = 0; i < nodes.length; i++) {
      const n = nodes[i];
      if (n && ids.indexOf(n.id) >= 0) { n.layer_id = layerId; changed++; }
    }
    if (!changed) { safeSay('选中的节点未找到'); return; }
    await commit();
    safeToast('已将 ' + changed + ' 个节点归入「' + (layer.name || layerId) + '」', 'success');
  }

  // ---------- 面板渲染 ----------
  function computeSignature() {
    const layers = getLayers() || [];
    let sel = '';
    try {
      if (typeof selectedId !== 'undefined' && selectedId) sel += selectedId;
      if (typeof selectedIds !== 'undefined' && selectedIds && typeof selectedIds.forEach === 'function') {
        const arr = [];
        selectedIds.forEach(function (v) { arr.push(v); });
        arr.sort();
        sel += '|' + arr.join(',');
      }
    } catch (e) { /* 静默 */ }
    const parts = layers.map(function (l) {
      return l ? [l.id, l.name, l.visible === false ? 0 : 1, l.locked ? 1 : 0].join(':') : '';
    });
    return parts.join(';') + '#' + (currentLayerId || '') + '#' + sel;
  }

  function refreshPanel(force) {
    if (!panelEl || !panelOpen) return;
    const sig = computeSignature();
    if (!force && sig === lastSignature) return;
    lastSignature = sig;
    renderList();
  }

  function renderList() {
    if (!listEl) return;
    listEl.innerHTML = '';
    const layers = getLayers();
    if (!layers || layers.length === 0) {
      const empty = document.createElement('div');
      empty.className = 'lt-empty';
      empty.textContent = '还没有图层，点「新建图层」开始。';
      listEl.appendChild(empty);
      return;
    }
    syncCurrentLayer();
    layers.forEach(function (layer, idx) {
      if (!layer) return;
      const row = document.createElement('div');
      row.className = 'lt-row';
      if (layer.id === currentLayerId) row.classList.add('current');
      if (layer.visible === false) row.classList.add('hidden');

      const dot = document.createElement('span');
      dot.className = 'lt-dot';

      const name = document.createElement('span');
      name.className = 'lt-name';
      name.textContent = layer.name || layer.id || '(未命名)';
      name.title = '设为当前图层';
      name.addEventListener('click', function () {
        currentLayerId = layer.id;
        refreshPanel(true);
      });

      const actions = document.createElement('span');
      actions.className = 'lt-actions';

      function mkBtn(label, title, fn) {
        const b = document.createElement('button');
        b.textContent = label;
        b.title = title;
        b.addEventListener('click', function (ev) {
          ev.stopPropagation();
          fn();
        });
        return b;
      }

      actions.appendChild(mkBtn('↑', '上移', function () { onMove(layer.id, -1); }));
      actions.appendChild(mkBtn('↓', '下移', function () { onMove(layer.id, 1); }));
      actions.appendChild(mkBtn(layer.visible === false ? '显示' : '隐藏', '切换显隐', function () { onToggleVisible(layer.id); }));
      actions.appendChild(mkBtn(layer.locked ? '解锁' : '锁定', '切换锁定', function () { onToggleLock(layer.id); }));
      actions.appendChild(mkBtn('改名', '重命名', function () { onRename(layer.id); }));
      actions.appendChild(mkBtn('归入', '把选中节点归入此层', function () { onAssignSelected(layer.id); }));
      actions.appendChild(mkBtn('删', '删除图层', function () { onDelete(layer.id); }));

      row.appendChild(dot);
      row.appendChild(name);
      row.appendChild(actions);
      listEl.appendChild(row);
    });
  }

  // ---------- 画布可见性 / 锁定 ----------
  function applyLayerVisibility() {
    try {
      const camera = document.getElementById('camera');
      if (!camera) return;
      const nodes = getNodes();
      const nodeById = {};
      for (let i = 0; i < nodes.length; i++) {
        if (nodes[i] && nodes[i].id != null) nodeById[nodes[i].id] = nodes[i];
      }

      // 节点元素
      const els = camera.querySelectorAll('g[data-node-id]');
      for (let i = 0; i < els.length; i++) {
        const el = els[i];
        const nid = el.getAttribute('data-node-id');
        const node = nodeById[nid];
        const layer = node && node.layer_id != null ? findLayer(node.layer_id) : null;
        if (layer && layer.visible === false) {
          el.style.display = 'none';
        } else {
          if (el.style.display === 'none') el.style.display = '';
        }
        if (layer && layer.locked === true) {
          el.style.pointerEvents = 'none';
          el.style.opacity = '0.45';
        } else {
          if (el.style.pointerEvents === 'none') el.style.pointerEvents = '';
          if (el.style.opacity === '0.45') el.style.opacity = '';
        }
      }

      // 连线
      if (typeof edgeLines !== 'undefined' && Array.isArray(edgeLines)) {
        for (let i = 0; i < edgeLines.length; i++) {
          const item = edgeLines[i];
          if (!item || !item.line) continue;
          const e = item.e || {};
          const fromNode = nodeById[e.from];
          const toNode = nodeById[e.to];
          const fromLayer = fromNode && fromNode.layer_id != null ? findLayer(fromNode.layer_id) : null;
          const toLayer = toNode && toNode.layer_id != null ? findLayer(toNode.layer_id) : null;
          const hidden = (fromLayer && fromLayer.visible === false) || (toLayer && toLayer.visible === false);
          if (hidden) {
            item.line.style.display = 'none';
          } else if (item.line.style.display === 'none') {
            item.line.style.display = '';
          }
        }
      }
    } catch (e) { /* 静默，不影响原渲染 */ }
  }

  // ---------- 包装 render / apply ----------
  if (typeof render === 'function') {
    const _origRender = render;
    render = function () {
      const r = _origRender.apply(this, arguments);
      applyLayerVisibility();
      refreshPanel(false);
      return r;
    };
  }

  if (typeof apply === 'function') {
    const _origApply = apply;
    apply = function (ops) {
      try {
        if (Array.isArray(ops)) {
          const cur = getCurrentLayerId();
          if (cur != null) {
            for (let i = 0; i < ops.length; i++) {
              const op = ops[i];
              if (op && op.op === 'add_node' && (op.layer_id == null || op.layer_id === '')) {
                op.layer_id = cur;
              }
            }
          }
        }
      } catch (e) { /* 静默 */ }
      return _origApply.apply(this, arguments);
    };
  }

  // ---------- header 按钮 ----------
  function addHeaderButton() {
    const header = document.querySelector('header');
    if (!header) return false;
    if (document.getElementById('sasesLayersBtn')) return true;
    const btn = document.createElement('button');
    btn.id = 'sasesLayersBtn';
    btn.className = 'ghost';
    btn.type = 'button';
    btn.textContent = '图层';
    btn.title = '图层面板';
    btn.addEventListener('click', function () { togglePanel(); });
    header.appendChild(btn);
    return true;
  }

  function init() {
    injectStyle();
    buildPanel();
    try { panelEl.addEventListener('click', function () { if (typeof pushHistory === 'function') pushHistory(); }, true); } catch (e) {}
    if (!addHeaderButton()) {
      // header 可能稍后才出现，重试几次
      let tries = 0;
      const t = setInterval(function () {
        if (addHeaderButton() || ++tries > 20) clearInterval(t);
      }, 150);
    }
    syncCurrentLayer();
    applyLayerVisibility();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
