// static/modules/context_chips.js
// B1: 输入区上下文 chips（引用/附件/智能体/模型/权限）
import { t } from './i18n.js';
(function () {
  var lastSig = '';
  var _policyCid = null;
  var _policy = null;
  var _policyAt = 0;
  var _policyBusy = false;

  function authToken() { return localStorage.getItem('sases_token') || sessionStorage.getItem('sases_token') || ''; }

  function syncPolicy() {
    var st = window.chatState || {};
    var cid = st.conversationId;
    if (!cid) { _policyCid = null; _policy = null; return; }
    if (_policyCid !== cid) { _policyCid = cid; _policy = null; _policyAt = 0; lastSig = ''; }
    if (_policyBusy || Date.now() - _policyAt < 4000) return;
    _policyBusy = true;
    _policyAt = Date.now();
    fetch('/messages/' + encodeURIComponent(cid) + '/delegation-policy', {
      headers: { Authorization: 'Bearer ' + authToken() }
    }).then(function (r) { return r.ok ? r.json() : null; }).then(function (d) {
      if (!d) return;
      var changed = !_policy || _policy.policy !== d.policy;
      _policy = d;
      try { localStorage.setItem('sases_delegation_policy', d.policy || 'auto'); } catch (e) {}
      if (changed) { lastSig = ''; render(); }
      window.dispatchEvent(new CustomEvent('sases_delegation_policy', { detail: d }));
    }).catch(function () {}).finally(function () { _policyBusy = false; });
  }

  function css() {
    if (document.getElementById('context-chips-style')) return;
    var s = document.createElement('style');
    s.id = 'context-chips-style';
    s.textContent = [
      '#context-chips{display:flex;gap:6px;flex-wrap:wrap;padding:2px 12px 6px;background:var(--bg-card);}',
      '#context-chips:empty{display:none}',
      '#context-chips .ctx-chip{display:inline-flex;align-items:center;gap:4px;max-width:260px;',
      'padding:2px 8px;border-radius:10px;background:#eef4ff;color:#1a5fb4;font-size:11px;',
      'white-space:nowrap;overflow:hidden;text-overflow:ellipsis}',
      '#context-chips .ctx-chip.perm{background:#eef7ee;color:#2e7d32}',
      '#context-chips .ctx-chip.delegation{background:#f3eefc;color:#5b3b8c}',
      '#context-chips .ctx-chip .x{cursor:pointer;color:#888;font-weight:600}',
      '#context-chips .ctx-chip.clickable{cursor:pointer}'
    ].join('');
    document.head.appendChild(s);
  }

  function modelOf(agentId) {
    try {
      var m = window.__sasesModelsCache && window.__sasesModelsCache[agentId];
      if (m) return m.provider + (m.model_name ? ' · ' + m.model_name : '');
    } catch (e) {}
    return '';
  }

  function render() {
    var box = document.getElementById('context-chips');
    if (!box) return;
    var st = window.chatState || {};
    css();
    var _qb = document.getElementById('quote-bar');
    if (_qb && st.pendingQuote) _qb.style.display = 'none';
    var items = [];
    if (st.pendingQuote) {
      items.push({ id: 'quote', text: t('cc_quote_prefix') + String(st.pendingQuote).replace(/\s+/g, ' ').slice(0, 24), kind: 'quote' });
    }
    var atts = Array.isArray(st.pendingAttachments) ? st.pendingAttachments : [];
    atts.forEach(function (a, i) {
      items.push({ id: 'att' + i, text: t('cc_att_prefix') + (a.name || t('cc_file')), kind: 'att', index: i });
    });
    if (_policy && _policy.policy === 'prefer_self') {
      items.push({ id: 'delegation', text: '主 AGI 自行处理子 AGI 问题', kind: 'delegation' });
    }
    var aid = st.senderAgentId || st.agentId;
    // 智能体信息统一放在输入区切换按钮/标题，输入区不再重复渲染 🤖 provider
    var perms = {};
    try { perms = JSON.parse(localStorage.getItem('sases_perms_v1') || '{}'); } catch (e) {}
    var plist = [];
    if (perms.full_access) plist.push(t('cc_full'));
    if (perms.write) plist.push(t('cc_write'));
    if (perms.web) plist.push(t('cc_web'));
    if (plist.length) items.push({ id: 'perm', text: plist.join(' · '), kind: 'perm' });

    var sig = JSON.stringify(items.map(function (x) { return x.id + x.text; }));
    if (sig === lastSig) return;
    lastSig = sig;

    box.innerHTML = '';
    items.forEach(function (it) {
      var el = document.createElement('span');
      el.className = 'ctx-chip' + (it.kind === 'perm' ? ' perm clickable' : '') + (it.kind === 'delegation' ? ' delegation clickable' : '');
      el.textContent = it.text;
      if (it.kind === 'quote' || it.kind === 'att' || it.kind === 'delegation') {
        var x = document.createElement('span');
        x.className = 'x';
        x.textContent = '×';
        x.onclick = function (e) {
          e.stopPropagation();
          if (it.kind === 'quote') {
            st.pendingQuote = null;
            var qb = document.getElementById('quote-bar');
            if (qb) qb.style.display = 'none';
          } else if (it.kind === 'delegation') {
            var cid = st.conversationId;
            if (cid) {
              fetch('/messages/' + encodeURIComponent(cid) + '/delegation-policy', {
                method: 'DELETE', headers: { Authorization: 'Bearer ' + authToken() }
              }).then(function () {
                _policy = { policy: 'auto', active: false };
                try { localStorage.setItem('sases_delegation_policy', 'auto'); } catch (e) {}
                _policyAt = Date.now();
                lastSig = '';
                render();
              }).catch(function () {});
            }
            return;
          } else if (atts.length > it.index) {
            atts.splice(it.index, 1);
          }
          lastSig = '';
          render();
        };
        el.appendChild(x);
      }
      if (it.kind === 'perm') {
        el.style.cursor = 'pointer';
        el.onclick = function () {
          var p = document.getElementById('api-pill');
          if (p) p.click();
        };
      }
      box.appendChild(el);
    });
  }

  function boot() {
    css();
    if (!document.getElementById('context-chips')) {
      var bar = document.getElementById('param-bar');
      if (bar && bar.parentNode) {
        var d = document.createElement('div');
        d.id = 'context-chips';
        bar.parentNode.insertBefore(d, bar.nextSibling);
      }
    }
    render();
    syncPolicy();
    setInterval(render, 1200);
    setInterval(syncPolicy, 5000);
    window.addEventListener('sases_context_changed', function () { lastSig = ''; render(); });
    window.addEventListener('sases_delegation_policy', function () { lastSig = ''; render(); });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
