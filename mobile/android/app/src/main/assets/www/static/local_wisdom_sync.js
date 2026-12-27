(function () {
  var API = '/wisdom-space/sync';
  var HZ_API = '/remote-hz';

  function esc(value) {
    return String(value == null ? '' : value)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  async function request(path, options) {
    options = options || {};
    var response = await fetch(path, options);
    var text = await response.text();
    var data = {};
    try { data = text ? JSON.parse(text) : {}; } catch (e) { data = { error: text }; }
    if (!response.ok) throw new Error(data.error || text || ('HTTP ' + response.status));
    return data;
  }

  function statusHtml(status) {
    if (!status || !status.configured) return '<div style="color:#888">未配置同步源</div>';
    var result = status.last_result ? JSON.stringify(status.last_result) : '';
    return '<div style="line-height:1.8;font-size:13px;word-break:break-all">' +
      '<div><b>状态：</b>' + (status.enabled ? '已启用' : '已停用') + '</div>' +
      '<div><b>URL：</b>' + esc(status.url) + '</div>' +
      '<div><b>owner：</b>' + esc(status.owner_sases_id || '-') + '</div>' +
      '<div><b>推送回调：</b>' + esc(status.push_url || '-') + '</div>' +
      '<div><b>间隔：</b>' + esc(status.interval_seconds) + ' 秒</div>' +
      '<div><b>Token：</b>' + (status.token_present ? '已配置' : '未配置') + '</div>' +
      '<div><b>最近同步：</b>' + esc(status.last_sync_at || '-') + '</div>' +
      '<div><b>最近状态：</b>' + esc(status.last_status || '-') + '</div>' +
      '<div><b>错误：</b>' + esc(status.last_error || '-') + '</div>' +
      (result ? '<div><b>结果：</b>' + esc(result) + '</div>' : '') +
      '</div>';
  }

  function setStatus(status) {
    var box = document.getElementById('lws-status');
    if (box) box.innerHTML = statusHtml(status);
  }

  async function refresh() {
    try {
      var status = await request(API + '/status');
      setStatus(status);
      return status;
    } catch (e) {
      setStatus({ configured: false });
      var box = document.getElementById('lws-status');
      if (box) box.innerHTML += '<div style="color:#ff3b30">读取状态失败：' + esc(e.message) + '</div>';
      return null;
    }
  }

  function hzStatusHtml(status) {
    if (!status || !status.configured) return '<div style="color:#888">未配置 HZ 只读数据源</div>';
    return '<div style="line-height:1.8;font-size:13px;word-break:break-all">' +
      '<div><b>状态：</b>' + (status.enabled ? '已启用' : '已停用') + '</div>' +
      '<div><b>HZ URL：</b>' + esc(status.url) + '</div>' +
      '<div><b>Token：</b>' + (status.token_present ? '已配置' : '未配置') + '</div>' +
      '<div><b>最近读取：</b>' + esc(status.last_read_at || '-') + '</div>' +
      '<div><b>错误：</b>' + esc(status.last_error || '-') + '</div>' +
      '</div>';
  }

  function setHzStatus(status) {
    var box = document.getElementById('lhz-status');
    if (box) box.innerHTML = hzStatusHtml(status);
  }

  async function refreshHz() {
    try {
      var status = await request(HZ_API + '/status');
      setHzStatus(status);
      return status;
    } catch (e) {
      setHzStatus({ configured: false });
      var box = document.getElementById('lhz-status');
      if (box) box.innerHTML += '<div style="color:#ff3b30">读取 HZ 状态失败：' + esc(e.message) + '</div>';
      return null;
    }
  }

  async function open() {
    var status = await refresh().catch(function () { return null; });
    var html = '' +
      '<div style="padding:14px 16px 24px">' +
      '<div id="lws-status" style="background:#fff;border:1px solid #e5e7eb;border-radius:12px;padding:14px;margin-bottom:14px"></div>' +
      '<div style="background:#fff;border:1px solid #e5e7eb;border-radius:12px;padding:14px">' +
      '<label style="display:block;font-size:13px;color:#555;margin-bottom:4px">桌面同步 URL</label>' +
      '<input id="lws-url" type="url" placeholder="http://192.168.x.x:8001/wisdom-space/snapshot/sync?owner=sases_..." style="width:100%;box-sizing:border-box;padding:10px;border:1px solid #ddd;border-radius:8px;margin-bottom:10px">' +
      '<label style="display:block;font-size:13px;color:#555;margin-bottom:4px">同步 Token（已配置可留空）</label>' +
      '<input id="lws-token" type="password" placeholder="留空保持现有 Token" style="width:100%;box-sizing:border-box;padding:10px;border:1px solid #ddd;border-radius:8px;margin-bottom:10px">' +
      '<label style="display:block;font-size:13px;color:#555;margin-bottom:4px">owner sases_id</label>' +
      '<input id="lws-owner" type="text" placeholder="sases_..." style="width:100%;box-sizing:border-box;padding:10px;border:1px solid #ddd;border-radius:8px;margin-bottom:10px">' +
      '<label style="display:block;font-size:13px;color:#555;margin-bottom:4px">本机 Hive 接收 URL（可选，用于桌面主动推送）</label>' +
      '<input id="lws-push-url" type="url" placeholder="http://<手机IP>:8766" style="width:100%;box-sizing:border-box;padding:10px;border:1px solid #ddd;border-radius:8px;margin-bottom:10px">' +
      '<label style="display:block;font-size:13px;color:#555;margin-bottom:4px">同步间隔（秒）</label>' +
      '<input id="lws-interval" type="number" min="5" max="3600" value="30" style="width:100%;box-sizing:border-box;padding:10px;border:1px solid #ddd;border-radius:8px;margin-bottom:14px">' +
      '<div style="display:flex;gap:10px;flex-wrap:wrap">' +
      '<button id="lws-save" style="flex:1;min-width:110px;padding:11px;border:0;border-radius:8px;background:#007aff;color:#fff">保存并启用</button>' +
      '<button id="lws-run" style="flex:1;min-width:110px;padding:11px;border:0;border-radius:8px;background:#34c759;color:#fff">立即同步</button>' +
      '<button id="lws-disable" style="flex:1;min-width:110px;padding:11px;border:0;border-radius:8px;background:#ff9500;color:#fff">停用</button>' +
      '<button id="lws-clear" style="flex:1;min-width:110px;padding:11px;border:0;border-radius:8px;background:#8e8e93;color:#fff">清除配置</button>' +
      '<button id="lws-reset-trust" style="flex:1;min-width:110px;padding:11px;border:0;border-radius:8px;background:#ff3b30;color:#fff">重置信任节点</button>' +
      '</div></div>' +
      '<div id="lhz-status" style="background:#fff;border:1px solid #e5e7eb;border-radius:12px;padding:14px;margin-top:14px;margin-bottom:14px"></div>' +
      '<div style="background:#fff;border:1px solid #e5e7eb;border-radius:12px;padding:14px">' +
      '<div style="font-weight:600;margin-bottom:10px">HZ 只读数据（任务/设施/宠物/积分）</div>' +
      '<label style="display:block;font-size:13px;color:#555;margin-bottom:4px">HZ URL</label>' +
      '<input id="lhz-url" type="url" placeholder="https://hz.example.com" style="width:100%;box-sizing:border-box;padding:10px;border:1px solid #ddd;border-radius:8px;margin-bottom:10px">' +
      '<label style="display:block;font-size:13px;color:#555;margin-bottom:4px">HZ 只读 Token（已配置可留空）</label>' +
      '<input id="lhz-token" type="password" placeholder="留空保持现有 Token" style="width:100%;box-sizing:border-box;padding:10px;border:1px solid #ddd;border-radius:8px;margin-bottom:10px">' +
      '<label style="display:block;font-size:13px;color:#555;margin-bottom:10px"><input id="lhz-enabled" type="checkbox"> 启用 HZ 只读</label>' +
      '<div style="display:flex;gap:10px;flex-wrap:wrap">' +
      '<button id="lhz-save" style="flex:1;min-width:110px;padding:11px;border:0;border-radius:8px;background:#007aff;color:#fff">保存 HZ 设置</button>' +
      '<button id="lhz-clear" style="flex:1;min-width:110px;padding:11px;border:0;border-radius:8px;background:#8e8e93;color:#fff">清除 HZ 设置</button>' +
      '</div></div></div>';
    window.openSubpage('智维同步', html, { showMore: false, returnAction: function () { try { window.closeSubpage(); } catch (e) {} } });
    setTimeout(async function () {
      var current = status || await refresh();
      setStatus(current);
      var url = document.getElementById('lws-url');
      var owner = document.getElementById('lws-owner');
      var pushUrl = document.getElementById('lws-push-url');
      var interval = document.getElementById('lws-interval');
      if (url) url.value = current.url || '';
      if (owner) owner.value = current.owner_sases_id || '';
      if (pushUrl) pushUrl.value = current.push_url || '';
      if (interval) interval.value = current.interval_seconds || 30;
      var hz = await refreshHz();
      var hzUrl = document.getElementById('lhz-url');
      var hzToken = document.getElementById('lhz-token');
      var hzEnabled = document.getElementById('lhz-enabled');
      if (hzUrl) hzUrl.value = (hz && hz.url) || '';
      if (hzEnabled) hzEnabled.checked = !!(hz && hz.enabled);
      var hzSave = document.getElementById('lhz-save');
      if (hzSave) hzSave.onclick = async function () {
        try {
          var body = {
            url: (document.getElementById('lhz-url') || {}).value || '',
            token: (document.getElementById('lhz-token') || {}).value || '',
            enabled: !!(document.getElementById('lhz-enabled') || {}).checked,
          };
          var saved = await request(HZ_API + '/config', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
          setHzStatus(saved);
          if (hzToken) hzToken.value = '';
        } catch (e) { alert('HZ 设置保存失败：' + e.message); }
      };
      var hzClear = document.getElementById('lhz-clear');
      if (hzClear) hzClear.onclick = async function () {
        if (!confirm('清除手机端 HZ 只读设置？')) return;
        try {
          var cleared = await request(HZ_API + '/clear', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
          setHzStatus(cleared);
          if (hzUrl) hzUrl.value = '';
          if (hzToken) hzToken.value = '';
          if (hzEnabled) hzEnabled.checked = false;
        } catch (e) { alert('HZ 设置清除失败：' + e.message); }
      };
      var save = document.getElementById('lws-save');
      if (save) save.onclick = async function () {
        try {
          var body = {
            url: (document.getElementById('lws-url') || {}).value || '',
            token: (document.getElementById('lws-token') || {}).value || '',
            owner: (document.getElementById('lws-owner') || {}).value || '',
            push_url: (document.getElementById('lws-push-url') || {}).value || '',
            interval_seconds: Number((document.getElementById('lws-interval') || {}).value || 30),
            enabled: true,
          };
          var saved = await request(API + '/source', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
          setStatus(saved);
          if (saved.push_registration && saved.push_registration.ok === false && !saved.push_registration.skipped) {
            alert('同步源已保存，但桌面推送注册失败：' + (saved.push_registration.error || 'unknown'));
          }
        } catch (e) { alert('保存失败：' + e.message); }
      };
      var run = document.getElementById('lws-run');
      if (run) run.onclick = async function () {
        try {
          var result = await request(API + '/run', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
          if (!result.ok) alert('同步失败：' + (result.error || 'unknown'));
          await refresh();
        } catch (e) { alert('同步失败：' + e.message); }
      };
      var disable = document.getElementById('lws-disable');
      if (disable) disable.onclick = async function () {
        try {
          var current = await request(API + '/status');
          await request(API + '/source', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({
            url: current.url || '', token: '', owner: current.owner_sases_id || '',
            interval_seconds: current.interval_seconds || 30, enabled: false,
          }) });
          await refresh();
        } catch (e) { alert('停用失败：' + e.message); }
      };
      var clear = document.getElementById('lws-clear');
      if (clear) clear.onclick = async function () {
        if (!confirm('清除手机端同步源配置？')) return;
        try {
          await request(API + '/source/clear', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
          await refresh();
          ['lws-url', 'lws-token', 'lws-owner', 'lws-push-url'].forEach(function (id) {
            var el = document.getElementById(id); if (el) el.value = '';
          });
        } catch (e) { alert('清除失败：' + e.message); }
      };
      var reset = document.getElementById('lws-reset-trust');
      if (reset) reset.onclick = async function () {
        if (!confirm('重置信任节点？下一次同步会重新固定来源节点。')) return;
        try {
          await request(API + '/trust/reset', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
          alert('已重置信任节点');
          await refresh();
        } catch (e) { alert('重置失败：' + e.message); }
      };
    }, 80);
  }

  window.__openLocalWisdomSync = open;

  function injectSettingsEntry() {
    if (document.getElementById('local-wisdom-sync-item')) return;
    var anchor = document.getElementById('set-restart');
    if (!anchor || !anchor.parentNode) return;
    var item = document.createElement('div');
    item.className = 'me-menu-item';
    item.id = 'local-wisdom-sync-item';
    item.innerHTML = '<span class="menu-label">智维同步</span><span class="menu-value" id="local-wisdom-sync-state">配置</span><span class="menu-arrow">›</span>';
    item.onclick = open;
    anchor.parentNode.insertBefore(item, anchor);
  }

  new MutationObserver(injectSettingsEntry).observe(document.documentElement, { childList: true, subtree: true });
  document.addEventListener('DOMContentLoaded', injectSettingsEntry);
  if (window.location.hash === '#local-wisdom-sync') {
    setTimeout(open, 1000);
  }
})();
