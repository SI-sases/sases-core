// static/modules/chat_process.js
// One turn-scoped process projection for the chat window.
// The UI no longer stitches trace/children/approval polls together itself.
(function () {
  if (typeof window === 'undefined' || typeof document === 'undefined') return;
  if (window.__sasesChatProcessInstalled) return;
  window.__sasesChatProcessInstalled = true;

  const POLL_MS = 1500;
  let _timer = null;
  let _cid = null;
  let _rootId = null;
  let _collapsed = true;
  let _manual = false;
  let _inflight = false;
  let _card = null;
  let _body = null;
  let _head = null;
  let _styleInjected = false;

  function _token() {
    try { return (localStorage.getItem('sases_token') || sessionStorage.getItem('sases_token')) || ''; }
    catch (e) { return ''; }
  }

  function _esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  function _injectStyle() {
    if (_styleInjected || document.getElementById('chat-process-style')) {
      _styleInjected = true;
      return;
    }
    const style = document.createElement('style');
    style.id = 'chat-process-style';
    style.textContent = `
#chat-process-card{margin:6px 12px;padding:5px 9px;border-radius:10px;background:rgba(0,0,0,.03);
  border:1px solid rgba(0,0,0,.06);font-family:system-ui,-apple-system,sans-serif;font-size:12px;
  color:#555;line-height:1.45;max-width:100%;box-sizing:border-box}
#chat-process-card .cp-head{display:flex;align-items:center;gap:6px;color:#777;font-size:11px;
  user-select:none;cursor:pointer}
#chat-process-card .cp-dot{width:6px;height:6px;border-radius:50%;background:#0a84ff;flex:0 0 auto}
#chat-process-card .cp-dot.done{background:#1a9c4a}
#chat-process-card .cp-dot.fail{background:#d93025}
#chat-process-card .cp-title{font-weight:600}
#chat-process-card .cp-meta{color:#999;flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#chat-process-card .cp-toggle{border:0;background:transparent;color:#888;cursor:pointer;font-size:11px;padding:2px 4px}
#chat-process-card .cp-body{margin-top:5px;border-top:1px solid rgba(0,0,0,.05);padding-top:4px}
#chat-process-card.cp-collapsed .cp-body{display:none}
#chat-process-card .cp-row{display:flex;gap:6px;align-items:flex-start;padding:2px 3px;border-radius:6px}
#chat-process-card .cp-row:hover{background:rgba(0,0,0,.04)}
#chat-process-card .cp-ico{flex:0 0 auto}
#chat-process-card .cp-txt{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#chat-process-card .cp-row.fail .cp-txt{color:#d93025}
#chat-process-card .cp-child{cursor:pointer}
#chat-process-card .cp-child .cp-txt{color:#4b5563}
#chat-process-card .cp-approval{color:#b45309}
#chat-process-card .cp-empty{color:#aaa;font-size:11px;padding:2px 3px}
#chat-process-card .cp-sub{color:#9ca3af;font-size:10px;margin:3px 0 1px 4px}
`;
    document.head.appendChild(style);
    _styleInjected = true;
  }

  function _ensureCard() {
    _injectStyle();
    const host = document.getElementById('chat-messages');
    if (!host) return null;
    if (_card && document.body.contains(_card)) return _card;
    const old = document.getElementById('chat-process-card');
    if (old) old.remove();
    const card = document.createElement('div');
    card.id = 'chat-process-card';
    card.className = 'cp-collapsed';
    card.style.display = 'none';
    const head = document.createElement('div');
    head.className = 'cp-head';
    head.innerHTML = '<span class="cp-dot"></span><span class="cp-title">过程</span>' +
      '<span class="cp-meta"></span><button type="button" class="cp-toggle" aria-label="展开或收起过程">展开</button>';
    const body = document.createElement('div');
    body.className = 'cp-body';
    card.appendChild(head);
    card.appendChild(body);
    head.onclick = function () { _toggle(); };
    host.appendChild(card);
    _card = card;
    _head = head;
    _body = body;
    return card;
  }

  function _toggle() {
    _collapsed = !_collapsed;
    _manual = true;
    _applyCollapsed();
  }

  function _applyCollapsed() {
    if (!_card || !_head) return;
    _card.classList.toggle('cp-collapsed', _collapsed);
    const btn = _head.querySelector('.cp-toggle');
    if (btn) btn.textContent = _collapsed ? '展开' : '收起';
    if (_head) _head.setAttribute('aria-expanded', String(!_collapsed));
  }

  function _clear() {
    if (_card) _card.remove();
    _card = null;
    _body = null;
    _head = null;
    _rootId = null;
    _cid = null;
  }

  function _statusDot(status) {
    const s = String(status || '');
    if (s === 'completed' || s === 'ok') return 'done';
    if (s === 'failed' || s === 'error' || s === 'cancelled') return 'fail';
    return '';
  }

  function _toolLabel(step) {
    const tool = step.tool || step.event_type || 'event';
    const status = String(step.status || '');
    let txt = tool;
    if (status && status !== 'running') txt += ' · ' + status;
    if (step.content) {
      let c = String(step.content).replace(/\s+/g, ' ').trim();
      if (c.length > 130) c = c.slice(0, 130) + '…';
      txt += ' · ' + c;
    }
    return txt;
  }

  function _childSummary(child) {
    let r = null;
    try { r = typeof child.result === 'string' ? JSON.parse(child.result) : child.result; } catch (e) {}
    const summary = (r && (r.summary || r.error)) || '';
    return '#' + child.id + ' · ' + (child.status || 'unknown') +
      (summary ? ' · ' + String(summary).replace(/\s+/g, ' ').slice(0, 120) : '');
  }

  function _render(data) {
    // When the SSE stream provides a per-turn process card, keep the old
    // conversation-wide polling card out of the way instead of showing two
    // copies of the same run in different places.
    if (document.querySelector('.sases-turn-process')) {
      const old = document.getElementById('chat-process-card');
      if (old) old.style.display = 'none';
      return;
    }
    const card = _ensureCard();
    if (!card || !data || !data.root) {
      if (card) card.style.display = 'none';
      return;
    }
    const root = data.root;
    const runId = root.id;
    const active = !!root.active;
    if (String(runId) !== String(_rootId)) {
      _rootId = runId;
      _manual = false;
      _collapsed = !active;
    } else if (!active && !_manual) {
      _collapsed = true;
    }
    const parts = Array.isArray(data.parts) ? data.parts : [];
    const steps = (parts.length ? parts.filter(function (p) { return p.kind === 'step'; })
      : (data.steps || [])).filter(function (s) {
      return s.tool || s.event_type === 'run_end';
    });
    const children = parts.length ? parts.filter(function (p) { return p.kind === 'child'; })
      .map(function (p) { return Object.assign({}, p, { id: p.run_id }); }) : (data.children || []);
    const approvals = parts.length ? parts.filter(function (p) { return p.kind === 'approval'; })
      : (data.approvals || []);
    const statusMap = {
      completed: '已完成', failed: '失败', cancelled: '已取消', interrupted: '已中断',
      partial: '部分完成', awaiting_approval: '等待审批', awaiting_user: '等待回复',
      running: '运行中', queued: '排队中'
    };
    const meta = (active ? '进行中' : (statusMap[root.status] || root.status || '已结束')) +
      ' · ' + steps.length + ' 步' +
      ' · ' + children.length + ' 子任务' +
      (approvals.length ? ' · ' + approvals.length + ' 待审批' : '');
    _head.querySelector('.cp-dot').className = 'cp-dot ' + _statusDot(active ? 'running' : root.status);
    _head.querySelector('.cp-meta').textContent = meta;
    _body.innerHTML = '';

    const shown = steps.slice(-8);
    if (!shown.length && !children.length && !approvals.length) {
      const empty = document.createElement('div');
      empty.className = 'cp-empty';
      empty.textContent = '本轮没有工具调用、子任务或待审批项';
      _body.appendChild(empty);
    }
    shown.forEach(function (s) {
      const row = document.createElement('div');
      row.className = 'cp-row' +
        ((s.status === 'failed' || s.status === 'error') ? ' fail' : '');
      row.innerHTML = '<span class="cp-ico">' + (s.status === 'running' ? '…' : '•') +
        '</span><span class="cp-txt"></span>';
      row.querySelector('.cp-txt').textContent = _toolLabel(s);
      row.title = _toolLabel(s);
      _body.appendChild(row);
    });
    if (children.length) {
      const sub = document.createElement('div');
      sub.className = 'cp-sub';
      sub.textContent = '子任务（点击打开子任务面板）';
      _body.appendChild(sub);
      children.forEach(function (child) {
        const row = document.createElement('div');
        row.className = 'cp-row cp-child';
        row.dataset.childId = child.id;
        row.innerHTML = '<span class="cp-ico">▣</span><span class="cp-txt"></span>';
        row.querySelector('.cp-txt').textContent = _childSummary(child);
        row.title = _childSummary(child);
        row.onclick = function (ev) {
          ev.stopPropagation();
          try { window.openChildWindow && window.openChildWindow('agents', child.id); } catch (e) {}
        };
        _body.appendChild(row);
      });
    }
    if (approvals.length) {
      const sub = document.createElement('div');
      sub.className = 'cp-sub';
      sub.textContent = '待审批';
      _body.appendChild(sub);
      approvals.slice(0, 3).forEach(function (a) {
        const row = document.createElement('div');
        row.className = 'cp-row cp-approval';
        row.innerHTML = '<span class="cp-ico">⚠</span><span class="cp-txt"></span>';
        row.querySelector('.cp-txt').textContent =
          'run #' + a.run_id + ' step ' + a.step_id + ' · ' + (a.tool_id || 'tool') +
          (a.target ? ' · ' + String(a.target).slice(0, 100) : '');
        _body.appendChild(row);
      });
    }
    card.style.display = '';
    _applyCollapsed();
  }

  async function _tick() {
    const cid = (window.chatState && window.chatState.conversationId) || null;
    if (!cid) {
      if (_cid !== null) _clear();
      return;
    }
    if (_cid !== null && String(_cid) !== String(cid)) _clear();
    _cid = cid;
    if (_inflight) return;
    _inflight = true;
    try {
      const r = await fetch('/messages/' + encodeURIComponent(cid) + '/process', {
        headers: { Authorization: 'Bearer ' + _token() }
      });
      if (!r.ok) return;
      _render(await r.json());
    } catch (e) {
      // Keep the last projection; a transient read failure should not blank it.
    } finally {
      _inflight = false;
    }
  }

  function start() {
    if (_timer) return;
    _timer = setInterval(_tick, POLL_MS);
    _tick();
  }

  function stop() {
    if (_timer) { clearInterval(_timer); _timer = null; }
  }

  function clear() {
    _clear();
  }

  window.SASES = window.SASES || {};
  window.SASES.chatProcess = { start: start, stop: stop, clear: clear };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
})();
