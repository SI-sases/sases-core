/* Read-only multi-device base configuration status. */
(function () {
  'use strict';
  var MODAL_ID = 'sases-sync-status-modal';

  function token() {
    try {
      return localStorage.getItem('sases_token') || sessionStorage.getItem('sases_token') || '';
    } catch (e) {
      return '';
    }
  }

  function esc(value) {
    return String(value == null ? '' : value).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  function sourceLabel(item, devicesById) {
    if (!item) return '';
    var parts = [];
    if (item.device_id) {
      var d = devicesById && devicesById[item.device_id];
      var state = d ? (d.online ? '在线' : '离线') : '';
      parts.push('来源设备 ' + item.device_id + (state ? ' · ' + state : ''));
    }
    if (item.variants && Number(item.variants) > 1) parts.push('合并 ' + item.variants + ' 份');
    return parts.join(' · ');
  }

  function row(title, detail, item, devicesById) {
    return '<div style="padding:8px 0;border-bottom:1px solid #eef2f7;">' +
      '<div style="font-size:13px;font-weight:600;color:#111827;">' + esc(title) + '</div>' +
      (detail ? '<div style="font-size:11px;color:#6b7280;margin-top:2px;">' + esc(detail) + '</div>' : '') +
      (sourceLabel(item, devicesById) ? '<div style="font-size:11px;color:#9ca3af;margin-top:2px;">' + esc(sourceLabel(item, devicesById)) + '</div>' : '') +
      '</div>';
  }

  function closeModal() {
    var el = document.getElementById(MODAL_ID);
    if (el) el.remove();
  }

  function render(data, deviceData) {
    var items = (data && data.items) || [];
    var devicesById = {};
    ((deviceData && deviceData.devices) || []).forEach(function (d) {
      if (d && d.device_id) devicesById[d.device_id] = d;
    });
    var groups = { profile: [], settings: [], models: [], agents: [], devices: [] };
    items.forEach(function (item) {
      if (groups[item.collection]) groups[item.collection].push(item);
    });
    var html = '';
    html += '<div style="display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:8px;">' +
      '<div><div style="font-size:16px;font-weight:700;color:#111827;">同步状态</div>' +
      '<div style="font-size:11px;color:#6b7280;margin-top:2px;">状态只读 · 模型试运行需手动触发</div></div>' +
      '<button data-sync-close="1" style="border:0;background:#f3f4f6;border-radius:10px;padding:6px 10px;font-size:13px;color:#374151;">关闭</button></div>';

    var labels = [
      ['profile', '账号资料'],
      ['settings', '设置'],
      ['models', '模型'],
      ['agents', '智能体'],
      ['devices', '设备']
    ];
    labels.forEach(function (pair) {
      var key = pair[0], title = pair[1], rows = groups[key];
      html += '<div style="margin-top:12px;"><div style="font-size:12px;font-weight:700;color:#374151;">' +
        title + ' <span style="font-weight:400;color:#9ca3af;">(' + rows.length + ')</span></div>';
      if (!rows.length) {
        html += '<div style="font-size:12px;color:#9ca3af;padding:6px 0;">暂无</div>';
      } else {
        rows.forEach(function (item) {
          var p = item.payload || {};
          var name = '';
          var detail = '';
          if (key === 'profile') {
            name = p.display_name || p.username || p.sases_id || '账号';
            detail = p.sases_id || '';
          } else if (key === 'settings') {
            name = p.label || p.mode || '设置';
            detail = p.mode || '';
          } else if (key === 'models') {
            name = p.name || p.model_name || p.id || '模型';
            detail = [p.model_type, p.provider, p.model_name].filter(Boolean).join(' · ');
          } else if (key === 'agents') {
            name = p.name || p.agent_id || item.key || '智能体';
            detail = p.agent_id || item.key || '';
          } else if (key === 'devices') {
            name = p.name || p.device_id || '设备';
            detail = [p.device_id, p.type || p.device_type].filter(Boolean).join(' · ');
          }
          html += row(name, detail, item, devicesById);
        });
      }
      html += '</div>';
    });
    var remoteModels = items.filter(function (item) {
      var p = item.payload || {};
      var d = devicesById[item.device_id];
      return item.collection === 'models' && p.model_type === 'local' && p.model_name && d && d.online;
    });
    if (remoteModels.length) {
      html += '<div data-sync-remote="1" style="margin-top:14px;padding-top:12px;border-top:1px solid #eef2f7;">' +
        '<div style="font-size:12px;font-weight:700;color:#374151;">远程模型试运行</div>' +
        '<div style="font-size:11px;color:#9ca3af;margin-top:2px;">只对在线设备的本地模型可用；主动点击后经 HZ 设备命令调用目标设备。</div>' +
        '<select data-sync-model="1" style="width:100%;margin-top:8px;padding:7px;border:1px solid #dbeafe;border-radius:8px;font-size:12px;">';
      remoteModels.forEach(function (item) {
        var p = item.payload || {};
        var val = esc(JSON.stringify({device_id: item.device_id, model: p.model_name}));
        var label = (p.name || p.model_name || '模型') + ' · 来源设备 ' + item.device_id;
        html += '<option value="' + val + '">' + esc(label) + '</option>';
      });
      html += '</select>' +
        '<textarea data-sync-prompt="1" rows="2" style="width:100%;box-sizing:border-box;margin-top:8px;padding:7px;border:1px solid #dbeafe;border-radius:8px;font-size:12px;">只回答 OK</textarea>' +
        '<button data-sync-run="1" style="margin-top:8px;border:0;background:#1d4ed8;color:#fff;border-radius:8px;padding:7px 12px;font-size:12px;font-weight:600;">运行远程模型</button>' +
        '<div data-sync-result="1" style="margin-top:8px;font-size:12px;color:#374151;white-space:pre-wrap;"></div>' +
        '</div>';
    }
    html += '<div style="margin-top:12px;font-size:11px;color:#9ca3af;">模型权重、API Key、积分和会话不在这个视图；远程试运行会把提示词提交给目标设备的本机模型。</div>';
    return html;
  }

  function openPanel() {
    if (!token()) return;
    closeModal();
    var overlay = document.createElement('div');
    overlay.id = MODAL_ID;
    overlay.style.cssText = 'position:fixed;inset:0;z-index:2147483647;background:rgba(15,23,42,.45);display:flex;align-items:flex-end;justify-content:center;padding:16px;';
    overlay.innerHTML = '<div style="background:#fff;border-radius:18px;box-shadow:0 20px 50px rgba(0,0,0,.25);padding:16px;width:min(520px,100%);max-height:82vh;overflow:auto;">' +
      '<div style="font-size:13px;color:#6b7280;">读取中…</div></div>';
    overlay.onclick = function (e) {
      if (e.target === overlay && !e.target.closest('[data-sync-close]')) closeModal();
    };
    document.body.appendChild(overlay);
    Promise.all([
      fetch('/sync/effective', { headers: { Authorization: 'Bearer ' + token() } })
        .then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); }),
      fetch('/devices', { headers: { Authorization: 'Bearer ' + token() } })
        .then(function (r) { return r.ok ? r.json() : { devices: [] }; })
        .catch(function () { return { devices: [] }; })
    ])
      .then(function (results) {
        var card = overlay.firstChild;
        card.innerHTML = render(results[0], results[1]);
        card.querySelectorAll('[data-sync-close]').forEach(function (btn) {
          btn.addEventListener('click', closeModal);
        });
        card.querySelectorAll('[data-sync-run]').forEach(function (btn) {
          btn.addEventListener('click', function () {
            var sec = btn.closest('[data-sync-remote]');
            if (!sec) return;
            var sel = sec.querySelector('[data-sync-model]');
            var input = sec.querySelector('[data-sync-prompt]');
            var out = sec.querySelector('[data-sync-result]');
            var data;
            try { data = JSON.parse(sel.value); } catch (e) { out.textContent = '模型参数无效'; return; }
            var prompt = (input.value || '').trim();
            if (!prompt) { out.textContent = '请输入测试内容'; return; }
            btn.disabled = true;
            out.textContent = '远程执行中，最多等待 90 秒...';
            fetch('/remote-models/chat', {
              method: 'POST',
              headers: { Authorization: 'Bearer ' + token(), 'Content-Type': 'application/json' },
              body: JSON.stringify({ device_id: data.device_id, model: data.model, prompt: prompt })
            }).then(function (r) {
              return r.json().then(function (body) { return { status: r.status, body: body }; });
            }).then(function (x) {
              var b = x.body || {};
              out.textContent = b.ok ? String(b.result || '') : ('失败：' + (b.detail || b.status || ('HTTP ' + x.status)));
            }).catch(function (e) {
              out.textContent = '请求失败：' + (e && e.message ? e.message : 'network');
            }).then(function () {
              btn.disabled = false;
            });
          });
        });
      })
      .catch(function () {
        var card = overlay.firstChild;
        card.innerHTML = '<div style="display:flex;align-items:center;justify-content:space-between;">' +
          '<div style="font-size:14px;font-weight:600;color:#111827;">同步状态不可用</div>' +
          '<button data-sync-close="1" style="border:0;background:#f3f4f6;border-radius:10px;padding:6px 10px;">关闭</button></div>' +
          '<div style="font-size:12px;color:#6b7280;margin-top:10px;">请确认已登录 HZ，且服务器提供 /sync/effective。</div>';
        card.querySelectorAll('[data-sync-close]').forEach(function (btn) {
          btn.addEventListener('click', closeModal);
        });
      });
  }

  function init() {
    if (!token()) return;
    // No floating status button. The panel is available only as an explicit
    // support/developer diagnostic (query parameter or SASES_SYNC_STATUS_OPEN).
    if (/[?&]sync_status=1(?:&|$)/.test(location.search)) {
      setTimeout(openPanel, 400);
    }
  }

  window.SASES_SYNC_STATUS_OPEN = openPanel;
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
