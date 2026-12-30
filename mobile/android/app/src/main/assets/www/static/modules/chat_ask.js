// static/modules/chat_ask.js
// ask_user: replace composer; sequential multi-question card; 1/2, skip, custom.
(function () {
  var active = null;

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c];
    });
  }

  function L(key, fallback) {
    try {
      if (typeof t === 'function') { var v = t(key); if (v && v !== key) return v; }
    } catch (e) {}
    return fallback;
  }

  function restore() {
    if (!active) return;
    try {
      if (active.panel && active.panel.parentNode) active.panel.parentNode.removeChild(active.panel);
      if (active.area) active.area.style.display = active.areaPrev || '';
      var input = document.getElementById('chat-input');
      if (input) input.focus();
    } catch (e) {}
    active = null;
  }

  function show(d) {
    if (!d) return;
    var qs = Array.isArray(d.questions) && d.questions.length
      ? d.questions
      : (d.question ? [{ question: d.question, options: d.options,
          allow_input: d.allow_input, multi_select: d.multi_select }] : []);
    qs = qs.filter(function (q) { return q && q.question; });
    if (!qs.length) return;
    var st = window.chatState || {};
    if (d.conversation_id && st.conversationId && String(d.conversation_id) !== String(st.conversationId)) return;
    var area = document.querySelector('.chat-input-area');
    var host = (area && area.parentNode) || document.getElementById('chat-messages') || document.body;
    if (active) restore();

    var panel = document.createElement('div');
    panel.id = 'sases-ask-composer';
    panel.className = 'sases-ask-composer';
    panel.style.cssText = 'margin:6px 12px 10px;background:#f5f8ff;border:1px solid #cfe0ff;border-radius:12px;' +
      'padding:10px 12px;font-family:system-ui;font-size:13px;color:#333;box-sizing:border-box;';
    if (area && area.parentNode) host.insertBefore(panel, area); else host.appendChild(panel);
    var areaPrev = area ? area.style.display : '';
    if (area) area.style.display = 'none';
    active = { panel: panel, area: area, areaPrev: areaPrev, d: d, qs: qs, idx: 0, answers: [], picked: {}, sending: false };
    render();
  }

  function render() {
    var st = active;
    if (!st) return;
    var q = st.qs[st.idx] || {};
    var opts = Array.isArray(q.options) ? q.options.filter(function (o) { return o && (o.label || o.value); }) : [];
    var allowInput = q.allow_input !== false;
    var multi = !!q.multi_select;
    var optsHtml = opts.map(function (o, i) {
      var rec = o.recommended ? 'border-color:#007aff;background:#eef5ff;' : 'border-color:#d1d5db;background:#fff;';
      var key = i < 9 ? '<span style="display:inline-block;min-width:18px;color:#6b7280;">' + (i + 1) + '.</span>' : '';
      return '<button type="button" class="ask-option" data-i="' + i + '" style="margin:4px 6px 4px 0;padding:8px 12px;border:1px solid;' +
        'border-radius:8px;' + rec + 'color:#1f2937;cursor:pointer;text-align:left">' +
        key + (o.recommended ? '推荐 · ' : '') + esc(o.label || o.value) + '</button>';
    }).join('');
    var counter = st.qs.length > 1 ? ' <span style="font-size:11px;color:#6b7280;font-weight:400">' + (st.idx + 1) + '/' + st.qs.length + '</span>' : '';
    st.panel.innerHTML =
      '<div style="font-weight:600;color:#1a5fb4;margin-bottom:4px">' + esc(L('ask_need_more', '还需要你确认')) + counter + '</div>' +
      '<div style="margin-bottom:8px;white-space:pre-wrap;line-height:1.5">' + esc(q.question) + '</div>' +
      (optsHtml ? '<div class="ask-options">' + optsHtml + '</div>' : '') +
      (allowInput ? '<div style="display:flex;gap:6px;margin-top:6px">' +
        '<input class="ask-input" style="flex:1;min-width:0;border:1px solid #ddd;border-radius:8px;padding:8px 10px;font-size:13px" placeholder="' + esc(L('ask_input_ph', '输入自定义答案')) + '">' +
        '<button type="button" class="ask-send" style="border:none;background:#007aff;color:#fff;border-radius:8px;padding:8px 12px;font-size:13px;cursor:pointer">' + (st.qs.length > 1 ? '下一题' : esc(L('ask_send', '发送'))) + '</button>' +
        '</div>' : '') +
      '<div style="display:flex;gap:8px;margin-top:8px;align-items:center">' +
        (multi ? '<button type="button" class="ask-multi-send" style="border:none;background:#007aff;color:#fff;border-radius:8px;padding:8px 12px;font-size:13px;cursor:pointer">' + (st.idx + 1 < st.qs.length ? '下一题' : '提交选择') + '</button>' : '') +
        '<button type="button" class="ask-skip" style="border:1px solid #d1d5db;background:#fff;color:#6b7280;border-radius:8px;padding:8px 12px;font-size:13px;cursor:pointer">跳过</button>' +
        '<span style="font-size:11px;color:#9ca3af">按 1/2 选择 · 0 跳过</span>' +
      '</div>';
    st.picked = {};
    var input = st.panel.querySelector('.ask-input');
    function advance(answer) {
      if (st.sending) return;
      st.answers.push({ question: q.question, answer: String(answer == null ? '' : answer) });
      st.idx += 1;
      if (st.idx < st.qs.length) { render(); return; }
      submit();
    }
    function pick(i) {
      var o = opts[i];
      if (!o) return;
      var value = o.value || o.label;
      if (multi) {
        if (st.picked[value]) { delete st.picked[value]; st.panel.querySelector('.ask-option[data-i="' + i + '"]').style.outline = ''; }
        else { st.picked[value] = true; st.panel.querySelector('.ask-option[data-i="' + i + '"]').style.outline = '2px solid #007aff'; }
        return;
      }
      advance(value);
    }
    st.panel.querySelectorAll('.ask-option').forEach(function (b) {
      b.onclick = function () { pick(Number(b.getAttribute('data-i'))); };
    });
    var multiBtn = st.panel.querySelector('.ask-multi-send');
    if (multiBtn) multiBtn.onclick = function () {
      var extra = input ? String(input.value || '').trim() : '';
      var vals = Object.keys(st.picked);
      if (extra) vals.push(extra);
      if (!vals.length) return;
      advance(vals.join('、'));
    };
    var skipBtn = st.panel.querySelector('.ask-skip');
    if (skipBtn) skipBtn.onclick = function () { advance('跳过'); };
    var sendBtn = st.panel.querySelector('.ask-send');
    if (sendBtn) sendBtn.onclick = function () { if (input && input.value.trim()) advance(input.value); };
    if (input) input.addEventListener('keydown', function (e) {
      if (e.key === 'Enter') { e.preventDefault(); if (input.value.trim()) advance(input.value); }
    });
  }

  function submit() {
    var st = active;
    if (!st || st.sending) return;
    var single = st.qs.length === 1;
    var text = single ? (st.answers[0] && st.answers[0].answer || '跳过') : JSON.stringify(st.answers);
    st.sending = true;
    st.panel.querySelectorAll('button,input').forEach(function (b) { b.disabled = true; });
    function fallbackSend() {
      restore();
      var chatInput = document.getElementById('chat-input');
      var sendBtn = document.getElementById('send-btn');
      if (!chatInput || !sendBtn) return;
      chatInput.value = text;
      chatInput.dispatchEvent(new Event('input', { bubbles: true }));
      sendBtn.click();
    }
    fetch('/agent/questions/' + encodeURIComponent(st.d.question_id) + '/answer', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'Authorization': 'Bearer ' + ((localStorage.getItem('sases_token') || sessionStorage.getItem('sases_token')) || '')
      },
      body: JSON.stringify({ answer: text })
    }).then(function (r) { return r.json(); }).then(function (j) {
      if (j && j.resumed) {
        restore();
        if (j.assistant_reply) {
          try { window.dispatchEvent(new CustomEvent('sases_answer_final', { detail: { content: j.assistant_reply } })); } catch (e) {}
        }
      } else fallbackSend();
    }).catch(function () { fallbackSend(); });
  }

  document.addEventListener('keydown', function (e) {
    if (!active || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey) return;
    var tag = String((e.target && e.target.tagName) || '').toLowerCase();
    if (tag === 'input' || tag === 'textarea' || (e.target && e.target.isContentEditable)) return;
    if (e.key === '0') { e.preventDefault(); var sk = active.panel.querySelector('.ask-skip'); if (sk) sk.click(); return; }
    if (/^[1-9]$/.test(e.key)) {
      var btn = active.panel.querySelector('.ask-option[data-i="' + (Number(e.key) - 1) + '"]');
      if (btn) { e.preventDefault(); btn.click(); }
    }
  });

  window.addEventListener('sases_ask_user', function (e) { show(e.detail || {}); });
})();
