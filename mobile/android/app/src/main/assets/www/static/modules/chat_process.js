// static/modules/chat_process.js
// Chat 过程 UI：消费后端 SSE 事件流，在 #chat-messages 内渲染紧凑的 DSH 过程卡片。
// 仅前端 MVP：不改后端、不改其他模块。
// 对外：window.SASES.chatProcess = { start, stop, clear }

(function () {
  if (typeof window === 'undefined' || typeof document === 'undefined') return;
  if (window.__sasesChatProcessInstalled) return;
  window.__sasesChatProcessInstalled = true;

  const MAX_LINES = 12;
  const POLL_MS = 1000;
  const STREAM_TIMEOUT = 570;
  const LS_PREFIX = 'sases_chat_process_lastseq:';

  let _cid = null;          // 当前会话 id
  let _lastSeq = 0;         // 当前会话已消费的最大 seq
  let _abort = null;        // 当前 fetch 的 AbortController
  let _stopped = false;     // final 后停止流
  let _timer = null;        // 每秒检查会话变化
  let _lines = [];          // 卡片行数据
  let _card = null;         // 卡片 DOM
  let _list = null;         // 行容器 DOM
  let _detail = null;       // 详情面板 DOM
  let _styleInjected = false;

  function _token() {
    try {
      return (localStorage.getItem('sases_token') || sessionStorage.getItem('sases_token')) || '';
    } catch (e) {
      return '';
    }
  }

  function _seqKey(cid) {
    return LS_PREFIX + cid;
  }

  function _loadSeq(cid) {
    try {
      const v = parseInt(localStorage.getItem(_seqKey(cid)) || '0', 10);
      return Number.isFinite(v) && v > 0 ? v : 0;
    } catch (e) {
      return 0;
    }
  }

  function _saveSeq(cid, seq) {
    try {
      localStorage.setItem(_seqKey(cid), String(seq));
    } catch (e) { /* ignore quota */ }
  }

  function _injectStyle() {
    if (_styleInjected || document.getElementById('chat-process-style')) {
      _styleInjected = true;
      return;
    }
    const css = `
#chat-process-card{margin:6px 12px;padding:6px 10px;border-radius:10px;background:rgba(0,0,0,.03);
  border:1px solid rgba(0,0,0,.06);font-family:system-ui,-apple-system,sans-serif;font-size:12px;
  color:#555;line-height:1.5;max-width:100%;box-sizing:border-box}
#chat-process-card .cp-head{display:flex;align-items:center;gap:6px;color:#888;font-size:11px;
  margin-bottom:2px;user-select:none}
#chat-process-card .cp-dot{width:6px;height:6px;border-radius:50%;background:#0a84ff;flex:0 0 auto}
#chat-process-card .cp-list{display:flex;flex-direction:column;gap:1px}
#chat-process-card .cp-row{cursor:pointer;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;
  padding:1px 4px;border-radius:6px}
#chat-process-card .cp-row:hover{background:rgba(0,0,0,.05)}
#chat-process-card .cp-row.cp-sel{background:rgba(0,122,255,.10);color:#0a84ff}
#chat-process-card .cp-detail{margin-top:4px;padding:4px 6px;border-radius:6px;background:rgba(0,0,0,.04);
  color:#666;font-size:11px;white-space:pre-wrap;word-break:break-word;display:none}
#chat-process-card .cp-detail.open{display:block}
`;
    const st = document.createElement('style');
    st.id = 'chat-process-style';
    st.textContent = css;
    (document.head || document.documentElement).appendChild(st);
    _styleInjected = true;
  }

  function _ensureCard() {
    _injectStyle();
    if (_card && document.body.contains(_card)) return _card;
    const host = document.getElementById('chat-messages');
    if (!host) return null;
    const card = document.createElement('div');
    card.id = 'chat-process-card';
    card.style.display = 'none';
    const head = document.createElement('div');
    head.className = 'cp-head';
    const dot = document.createElement('span');
    dot.className = 'cp-dot';
    const title = document.createElement('span');
    title.textContent = '过程';
    head.appendChild(dot);
    head.appendChild(title);
    const list = document.createElement('div');
    list.className = 'cp-list';
    const detail = document.createElement('div');
    detail.className = 'cp-detail';
    card.appendChild(head);
    card.appendChild(list);
    card.appendChild(detail);
    // 放在聊天消息容器内，尽量不打断现有滚动：插到末尾
    host.appendChild(card);
    _card = card;
    _list = list;
    _detail = detail;
    return card;
  }

  function _clearCard() {
    _lines = [];
    if (_list) _list.innerHTML = '';
    if (_detail) {
      _detail.textContent = '';
      _detail.classList.remove('open');
    }
    if (_card) _card.style.display = 'none';
  }

  function _describe(ev) {
    const kind = ev && (ev.type || ev.kind) ? String(ev.type || ev.kind) : '';
    const p = (ev && ev.payload) || {};
    if (kind === 'context_injection') {
      const t = p.title || '';
      const tok = p.approx_tokens != null ? p.approx_tokens : '';
      return '上下文注入 · ' + t + '（约 ' + tok + ' tokens）';
    }
    if (kind === 'compaction') {
      return '上下文已压缩';
    }
    if (kind === 'compaction_completed') {
      if (p.title) return String(p.title);
      const cnt = p.count != null ? p.count : '';
      const after = p.approx_tokens_after != null ? p.approx_tokens_after : '';
      return '已压缩 ' + cnt + ' 条历史记录（约 ' + after + ' tokens）';
    }
    if (kind === 'final') {
      return '已完成';
    }
    return kind || '事件';
  }

  function _detailText(ev) {
    const p = (ev && ev.payload) || {};
    const src = p.source != null ? p.source : (ev && ev.source != null ? ev.source : '');
    const kind = ev && (ev.type || ev.kind) != null ? (ev.type || ev.kind) : '';
    const chars = p.chars != null ? p.chars : (p.approx_tokens != null ? p.approx_tokens : '');
    return 'source: ' + src + '\nkind: ' + kind + '\nchars: ' + chars;
  }

  function _render() {
    const card = _ensureCard();
    if (!card) return;
    if (!_lines.length) {
      card.style.display = 'none';
      return;
    }
    card.style.display = '';
    const shown = _lines.slice(-MAX_LINES);
    _list.innerHTML = '';
    shown.forEach(function (item) {
      const row = document.createElement('div');
      row.className = 'cp-row';
      row.textContent = item.text;
      row.title = item.text;
      row.addEventListener('click', function () {
        if (!_detail) return;
        const isSame = _detail.classList.contains('open') && _detail.dataset.seq === String(item.seq);
        if (isSame) {
          _detail.classList.remove('open');
          _detail.dataset.seq = '';
          return;
        }
        _detail.textContent = item.detail;
        _detail.dataset.seq = String(item.seq);
        _detail.classList.add('open');
      });
      _list.appendChild(row);
    });
  }

  function _pushEvent(ev) {
    const seq = ev && ev.seq != null ? Number(ev.seq) : null;
    if (seq != null && Number.isFinite(seq)) {
      if (seq <= _lastSeq) return; // 去重
      _lastSeq = seq;
      if (_cid) _saveSeq(_cid, _lastSeq);
    }
    if (ev && (ev.type === 'final' || ev.kind === 'final' ||
               ev.type === 'error' || ev.kind === 'error')) {
      _closeStream();
      return;
    }
    _lines.push({
      seq: seq != null ? seq : _lines.length,
      text: _describe(ev),
      detail: _detailText(ev),
    });
    if (_lines.length > MAX_LINES) _lines = _lines.slice(-MAX_LINES);
    _render();
  }

  function _closeStream() {
    if (_abort) {
      try { _abort.abort(); } catch (e) { /* ignore */ }
      _abort = null;
    }
  }

  function _handleFrame(raw) {
    // 一个 SSE 事件块，可能含多行 data:
    const lines = String(raw).split(/\r?\n/);
    const dataLines = [];
    for (let i = 0; i < lines.length; i++) {
      const ln = lines[i];
      if (ln.indexOf('data:') === 0) {
        dataLines.push(ln.slice(5).replace(/^ /, ''));
      }
    }
    if (!dataLines.length) return;
    const payload = dataLines.join('\n').trim();
    if (!payload || payload === '[DONE]') return;
    let ev;
    try {
      ev = JSON.parse(payload);
    } catch (e) {
      return;
    }
    if (Array.isArray(ev)) {
      ev.forEach(_pushEvent);
    } else {
      _pushEvent(ev);
    }
  }

  async function _consume(cid) {
    if (_stopped) return;
    const token = _token();
    const url = '/messages/' + encodeURIComponent(cid) +
      '/events/stream?after_seq=' + encodeURIComponent(String(_lastSeq)) +
      '&timeout=' + STREAM_TIMEOUT;
    const ctrl = new AbortController();
    _abort = ctrl;
    try {
      const resp = await fetch(url, {
        method: 'GET',
        headers: {
          'Authorization': 'Bearer ' + token,
          'Accept': 'text/event-stream',
        },
        signal: ctrl.signal,
      });
      if (!resp.ok || !resp.body) {
        throw new Error('HTTP ' + resp.status);
      }
      const reader = resp.body.getReader();
      const decoder = new TextDecoder('utf-8');
      let buf = '';
      while (true) {
        const chunk = await reader.read();
        if (chunk.done) break;
        buf += decoder.decode(chunk.value, { stream: true });
        // SSE 事件以空行分隔
        let idx;
        while ((idx = buf.indexOf('\n\n')) !== -1) {
          const frame = buf.slice(0, idx);
          buf = buf.slice(idx + 2);
          _handleFrame(frame);
          if (_stopped) break;
        }
        if (_stopped) break;
      }
      if (buf.trim()) _handleFrame(buf);
    } catch (e) {
      // 连接中断/超时：稍后由会话检查循环重连
    } finally {
      if (_abort === ctrl) _abort = null;
    }
  }

  function _connect(cid) {
    _closeStream();
    _stopped = false;
    _lastSeq = _loadSeq(cid);
    _clearCard();
    _consume(cid);
  }

  function _tick() {
    const state = window.chatState || {};
    const cid = state.conversationId || null;
    if (cid !== _cid) {
      // 会话变化：关闭旧连接并清空卡片
      _closeStream();
      _cid = cid;
      _clearCard();
      if (cid) {
        _connect(cid);
      } else {
        _stopped = true;
      }
      return;
    }
    if (!cid) return;
    // 同一会话：若流已结束（final 或断开）且未 final，则重连
    if (!_abort && !_stopped) {
      _consume(cid);
    }
    if (_lines.length && (!_card || !document.body.contains(_card))) {
      _render();
    }
  }

  function start() {
    if (_timer) return;
    _timer = setInterval(_tick, POLL_MS);
    _tick();
  }

  function stop() {
    if (_timer) {
      clearInterval(_timer);
      _timer = null;
    }
    _closeStream();
    _stopped = true;
  }

  function clear() {
    _clearCard();
  }

  window.SASES = window.SASES || {};
  window.SASES.chatProcess = { start: start, stop: stop, clear: clear };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', start);
  } else {
    start();
  }
})();
