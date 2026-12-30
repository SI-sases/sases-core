// static/modules/me_settings.js
import { api } from './api.js';
import { t, setLang, getLang } from './i18n.js';
import { registerSubpageRoute } from './subpage.js';
import { setNodeBundle, clearNodeIdentity, getNodeId, getNodeProfile, refreshNodeManifest, applyCreator } from './node_identity_client.js';

// 语言选择用全局函数 + 内联 onclick，避免子页面重绘后事件监听丢失
// 注意：不要在这里 location.reload()。整页刷新会打断 openSettings 的 setTimeout 绑定、
// 丢失当前所在 tab 与子页栈，且 me.js 的 initialized 缓存会让文案不更新。
// 正确做法：setLang() 广播 langchange，由各模块监听后原地重绘。
window.__sasesToggleFloating = function () {
  const b = window.SASESNative;
  if (!b || typeof b.requestFloatingOverlay !== 'function') {
    alert('悬浮按钮仅在手机端可用');
    return;
  }
  try {
    if (b.isFloatingOverlayRunning && b.isFloatingOverlayRunning()) {
      b.stopFloatingOverlay();
      alert('悬浮按钮已关闭');
    } else {
      const started = b.requestFloatingOverlay();
      alert(started ? '悬浮按钮已启动' : '已打开系统悬浮窗授权页，请授权后返回');
    }
  } catch (e) {
    alert('悬浮按钮启动失败：' + (e && e.message ? e.message : e));
  }
};

window.__sasesPickLang = function (lang) {
  if (lang === getLang()) {
    if (typeof window.closeSubpage === 'function') window.closeSubpage();
    return;
  }
  setLang(lang);
  if (typeof window.closeSubpage === 'function') window.closeSubpage();
};
// ==================== 设置 ====================
export function openSettings() {
  const contentHtml = `
    <div class="me-menu">
      <div class="me-menu-item" id="set-account"><span class="menu-label">${t('account_security')}</span><span class="menu-arrow">›</span></div>
      <div class="me-menu-item" id="set-pollination"><span class="menu-label">${t('pollination_plan')}</span><span class="menu-arrow">›</span></div>
      <div class="me-menu-item" id="set-memory"><span class="menu-label">${t('memory_management')}</span><span class="menu-arrow">›</span></div>
      <div class="me-menu-item" id="set-notify"><span class="menu-label">${t('notification_settings')}</span><span class="menu-arrow">›</span></div>
      <div class="me-menu-item" id="set-privacy"><span class="menu-label">${t('privacy')}</span><span class="menu-arrow">›</span></div>
      <div class="me-menu-item" id="set-language"><span class="menu-label">${t('language_settings')}</span><span class="menu-arrow">›</span></div>
      <div class="me-menu-item" id="set-node" onclick="window.openNodeIdentity && window.openNodeIdentity()"><span class="menu-label">${t('node_identity')}</span><span class="menu-value">${getNodeProfile() || t('node_not_set')}</span><span class="menu-arrow">›</span></div>
      <div class="me-menu-item" id="set-cdk"><span class="menu-label">CDK 激活</span><span class="menu-arrow">›</span></div>
      <div class="me-menu-item" id="set-mobile-control" onclick="window.openMobileControl && window.openMobileControl()"><span class="menu-label">手机控制</span><span class="menu-value" id="set-mobile-control-state">关闭</span><span class="menu-arrow">›</span></div>
      <div class="me-menu-item" id="set-remote-devices" onclick="window.openRemoteDevices && window.openRemoteDevices()"><span class="menu-label">远程设备</span><span class="menu-value" id="set-remote-devices-state">手机</span><span class="menu-arrow">›</span></div>
      <div class="me-menu-item" id="set-restart"><span class="menu-label">${t('restart_service')}</span><span class="menu-arrow">›</span></div>
      <div class="me-menu-item" id="set-about"><span class="menu-label">${t('about_sases')}</span><span class="menu-arrow">›</span></div>
      <div class="me-menu-item" id="set-logout" style="justify-content:center;"><span class="menu-label" style="color:#ff3b30;">${t('logout')}</span></div>
    </div>
  `;
  window.openSubpage(t('settings'), contentHtml);

  setTimeout(() => {
    document.getElementById('set-account').onclick = openAccountSettings;
    document.getElementById('set-pollination').onclick = openPollinationPlan;
    document.getElementById('set-memory').onclick = () => {
      if (typeof window.openMemoryManager === 'function') window.openMemoryManager();
      else alert(t('memory_management') + ' - ' + t('coming_soon'));
    };
    document.getElementById('set-notify').onclick = openNotificationSettings;
    document.getElementById('set-privacy').onclick = openPrivacySettings;
    document.getElementById('set-language').onclick = openLanguageSettings;
    document.getElementById('set-node').onclick = openNodeIdentity;
    const _cdk = document.getElementById('set-cdk');
    if (_cdk) _cdk.onclick = async () => {
      const code = prompt('输入 CDK');
      if (!code) return;
      try {
        const r = await api.redeemCdk(code.trim());
        alert('已激活：' + (r.feature || ''));
        window.closeSubpage();
      } catch (e) { alert('激活失败：' + (e.message || e)); }
    };
    const _mc = document.getElementById('set-mobile-control');
    if (_mc) _mc.onclick = openMobileControl;
    const _rd = document.getElementById('set-remote-devices');
    if (_rd) _rd.onclick = openRemoteDevices;
    const _about = document.getElementById('set-about');
    if (_about) _about.onclick = openAboutPage;
    const _restart = document.getElementById('set-restart');
    if (_restart) _restart.onclick = async () => {
      if (!confirm(t('restart_confirm'))) return;
      try {
        await fetch('/system/restart', { method: 'POST', headers: { Authorization: 'Bearer ' + ((localStorage.getItem('sases_token') || sessionStorage.getItem('sases_token')) || '') } });
        alert(t('restart_started'));
        const _started = Date.now();
        const _wait = async () => {
          try {
            const r = await fetch('/health', { cache: 'no-store' });
            if (r.ok) { location.reload(); return; }
          } catch (e) {}
          if (Date.now() - _started < 60000) setTimeout(_wait, 2000);
        };
        setTimeout(_wait, 3000);
      } catch (e) { alert(e.message); }
    };
    document.getElementById('set-logout').onclick = () => {
      try {
        if (window.SASESNative && typeof window.SASESNative.stopBackground === 'function') {
          window.SASESNative.stopBackground();
        }
      } catch (e) {}
      ['sases_token','sases_username','sases_user_id','sases_sas_id','sases_credits_cache'].forEach((k) => {
        localStorage.removeItem(k);
        sessionStorage.removeItem(k);
      });
      window.location.href = '/static/login.html';
    };
  }, 100);
}

function openAccountSettings() {
  const username = (localStorage.getItem('sases_username') || sessionStorage.getItem('sases_username')) || t('mp_user');
  const sasesId = (localStorage.getItem('sases_sas_id') || sessionStorage.getItem('sases_sas_id')) || t('not_set');
  const contentHtml = `
    <div class="me-menu">
      <div class="me-menu-item"><span class="menu-label">${t('nickname')}</span><span class="menu-value">${username}</span></div>
      <div class="me-menu-item"><span class="menu-label">${t('sases_id')}</span><span class="menu-value">${sasesId}</span></div>
      <div class="me-menu-item" id="account-change-password"><span class="menu-label">${t('change_password')}</span><span class="menu-arrow">›</span></div>
      <div class="me-menu-item" id="account-logout-devices"><span class="menu-label">${t('device_management')}</span><span class="menu-arrow">›</span></div>
    </div>
  `;
  window.openSubpage(t('account_security'), contentHtml);
  setTimeout(() => {
    document.getElementById('account-change-password').onclick = openChangePasswordPage;
    document.getElementById('account-logout-devices').onclick = () => {
      if (typeof window.openMyDevices === 'function') {
        window.openMyDevices();
      } else {
        alert(t('device_management') + ' - ' + t('coming_soon'));
      }
    };
  }, 100);
}

function openChangePasswordPage() {
  const contentHtml = `
    <div style="padding:16px;">
      <div style="font-size:13px;color:#666;margin-bottom:4px;">${t('current_password')}</div>
      <input id="cp-current" type="password" autocomplete="current-password" style="width:100%;box-sizing:border-box;padding:12px;border:1px solid #eee;border-radius:8px;margin-bottom:14px;">
      <div style="font-size:13px;color:#666;margin-bottom:4px;">${t('new_password')}</div>
      <input id="cp-new" type="password" autocomplete="new-password" style="width:100%;box-sizing:border-box;padding:12px;border:1px solid #eee;border-radius:8px;margin-bottom:14px;">
      <div style="font-size:13px;color:#666;margin-bottom:4px;">${t('confirm_password')}</div>
      <input id="cp-confirm" type="password" autocomplete="new-password" style="width:100%;box-sizing:border-box;padding:12px;border:1px solid #eee;border-radius:8px;margin-bottom:18px;">
      <button id="cp-save" style="width:100%;padding:12px;border:none;border-radius:8px;background:#07c160;color:#fff;font-size:15px;">${t('change_password')}</button>
    </div>
  `;
  window.openSubpage(t('change_password'), contentHtml);
  setTimeout(() => {
    const btn = document.getElementById('cp-save');
    if (!btn) return;
    btn.onclick = async () => {
      const current = (document.getElementById('cp-current') || {}).value || '';
      const next = (document.getElementById('cp-new') || {}).value || '';
      const confirmValue = (document.getElementById('cp-confirm') || {}).value || '';
      if (!current || !next || !confirmValue) {
        alert(t('password_fields_required'));
        return;
      }
      if (next !== confirmValue) {
        alert(t('err_password_mismatch'));
        return;
      }
      const token = (localStorage.getItem('sases_token') || sessionStorage.getItem('sases_token')) || '';
      btn.disabled = true;
      try {
        const r = await fetch('/auth/change-password', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + token },
          body: JSON.stringify({ current_password: current, new_password: next }),
        });
        const data = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(data.detail || ('HTTP ' + r.status));
        alert(t('password_changed'));
        window.closeSubpage();
      } catch (e) {
        alert(t('change_password') + ' - ' + (e.message || e));
      } finally {
        btn.disabled = false;
      }
    };
  }, 100);
}

function openNotificationSettings() {
  const contentHtml = `
    <div class="me-menu">
      <div class="me-menu-item"><span class="menu-label">${t('receive_new_message')}</span><label class="switch"><input id="notify-new-message" data-notify-key="sases_notify_new_message" type="checkbox" checked><span class="slider"></span></label></div>
      <div class="me-menu-item"><span class="menu-label">${t('agent_dynamic')}</span><label class="switch"><input id="notify-agent-dynamic" data-notify-key="sases_notify_agent_dynamic" type="checkbox" checked><span class="slider"></span></label></div>
      <div class="me-menu-item"><span class="menu-label">${t('credit_change')}</span><label class="switch"><input id="notify-credit-change" data-notify-key="sases_notify_credit_change" type="checkbox" checked><span class="slider"></span></label></div>
      <div class="me-menu-item"><span class="menu-label">${t('bounty_task')}</span><label class="switch"><input id="notify-bounty-task" data-notify-key="sases_notify_bounty_task" type="checkbox"><span class="slider"></span></label></div>
    </div>
  `;
  window.openSubpage(t('notification_settings'), contentHtml);
  setTimeout(() => {
    document.querySelectorAll('[data-notify-key]').forEach((el) => {
      const key = el.getAttribute('data-notify-key');
      try {
        const saved = localStorage.getItem(key);
        if (saved !== null) el.checked = saved !== '0';
      } catch (e) {}
      el.addEventListener('change', () => {
        try { localStorage.setItem(key, el.checked ? '1' : '0'); } catch (e) {}
      });
    });
  }, 100);
}

function openPrivacySettings() {
  const contentHtml = `
    <div class="me-menu">
      <div class="me-menu-item"><span class="menu-label">${t('who_can_see_agents')}</span><span class="menu-value">${t('friends_only')}</span><span class="menu-arrow">›</span></div>
      <div class="me-menu-item"><span class="menu-label">${t('who_can_search_me')}</span><span class="menu-value">${t('everyone')}</span><span class="menu-arrow">›</span></div>
      <div class="me-menu-item" id="privacy-export-data"><span class="menu-label">${t('export_data')}</span><span class="menu-arrow">›</span></div>
      <div class="me-menu-item" id="privacy-delete-data"><span class="menu-label">${t('delete_cloud_data')}</span><span class="menu-arrow">›</span></div>
    </div>
  `;
  window.openSubpage(t('privacy'), contentHtml);
  setTimeout(() => {
    document.getElementById('privacy-export-data').onclick = async () => {
      try {
        const data = await api.exportUserData();
        const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url; a.download = 'sases_data.json'; a.click(); URL.revokeObjectURL(url);
        alert(t('export_data') + ' OK');
      } catch (e) { alert(t('save_failed') + ': ' + e.message); }
    };
    document.getElementById('privacy-delete-data').onclick = async () => {
      if (!confirm(t('delete_confirm') + '?')) return;
      try { await api.deleteUserCloudData(); alert(t('delete_cloud_data') + ' OK'); } catch (e) { alert(t('delete_failed') + ': ' + e.message); }
    };
  }, 100);
}

function openLanguageSettings() {
  const currentLang = getLang();
  const contentHtml = `
    <div class="me-menu">
      <div class="me-menu-item" id="lang-zh" data-lang-choice="zh" onclick="window.__sasesPickLang('zh')"><span class="menu-label">${t('ms_zh')}</span><span class="menu-check">${currentLang === 'zh' ? '✓' : ''}</span></div>
      <div class="me-menu-item" id="lang-en" data-lang-choice="en" onclick="window.__sasesPickLang('en')"><span class="menu-label">English</span><span class="menu-check">${currentLang === 'en' ? '✓' : ''}</span></div>
    </div>
  `;
  window.openSubpage(t('language_settings'), contentHtml);
}

function openAboutPage() {
  const contentHtml = '<div style="padding: 30px 20px; text-align: center; color: #333;">' +
    '<div style="font-size:50px; margin-bottom: 10px;">🌱</div>' +
    '<h2 style="color: #007aff; margin-bottom: 5px;">SASES</h2>' +
    '<p style="color: #888; font-size: 14px; margin-bottom: 30px;">v20261220.64</p>' +
    '<div style="text-align: left; background: #fff; padding: 15px; border-radius: 8px; line-height: 1.8; font-size: 14px; box-shadow: 0 1px 3px rgba(0,0,0,0.1);">' +
        '<p><strong>' + t('ms_license') + '</strong>AGPL-3.0-only</p>' +
        '<p><strong>' + t('ms_project_url') + '</strong><a href="https://github.com/SI-sases" target="_blank" style="color: #007aff; text-decoration: none;">github.com/SI-sases</a></p>' +
    '</div>' +
  '</div>';
  window.openSubpage(t('about_sases'), contentHtml);
}

// ==================== 授粉计划 ====================
function openPollinationPlan() {
  const contentHtml = `
    <div style="padding:20px 16px;background:#fff;border-radius:8px;margin-bottom:12px;">
      <h3 style="margin-bottom:8px;">🌱 ${t('pollination_plan')}</h3>
      <p style="color:#666;font-size:14px;line-height:1.6;">${t('ms_pollination_desc')}</p>
    </div>
    <div class="me-menu">
      <div class="me-menu-item"><span class="menu-label">${t('basic_value')}</span><span class="menu-value">+1</span></div>
      <div class="me-menu-item"><span class="menu-label">${t('professional_value')}</span><span class="menu-value">+2</span></div>
      <div class="me-menu-item"><span class="menu-label">${t('extreme_value')}</span><span class="menu-value">+3</span></div>
      <div class="me-menu-item"><span class="menu-label">${t('local_bonus')}</span><span class="menu-value">+2</span></div>
      <div class="me-menu-item"><span class="menu-label">${t('daily_personal_limit')}</span><span class="menu-value">100</span></div>
      <div class="me-menu-item"><span class="menu-label">${t('bad_fruit_reward')}</span><span class="menu-value">+5 / ${t('daily')}50</span></div>
    </div>
    <div style="margin-top:12px;background:#f5f5f5;border-radius:8px;padding:12px;font-size:13px;color:#888;">
      ${t('group_pollination_rule')}
    </div>
  `;
  window.openSubpage(t('pollination_plan'), contentHtml, { showMore: false });
}

// ==================== 节点身份 ====================
function openNodeIdentity() {
  const nodeId = getNodeId();
  const profile = getNodeProfile();
  const contentHtml = `
    <div class="me-menu">
      <div class="me-menu-item"><span class="menu-label">node_id</span><span class="menu-value">${nodeId || t('node_not_set')}</span></div>
      <div class="me-menu-item"><span class="menu-label">profile</span><span class="menu-value">${profile || t('node_not_set')}</span></div>
    </div>
    <div style="padding:12px;background:#f5f5f5;border-radius:8px;font-size:12px;color:#666;line-height:1.6;">
      ${t('node_import_hint')}
    </div>
    <div style="padding:12px 0;">
      <input type="file" id="node-bundle-file" accept=".json,application/json" style="width:100%;">
    </div>
    <button class="save-btn" id="node-import" style="width:100%;">${t('node_import')}</button>
  `;
  window.openSubpage(t('node_identity'), contentHtml, { showMore: false });
  setTimeout(() => {
    const importBtn = document.getElementById('node-import');
    if (importBtn) importBtn.onclick = async () => {
      const input = document.getElementById('node-bundle-file');
      const file = input && input.files && input.files[0];
      if (!file) { alert(t('node_import_failed')); return; }
      try {
        const bundle = JSON.parse(await file.text());
        setNodeBundle(bundle);
        await refreshNodeManifest((localStorage.getItem('sases_token') || sessionStorage.getItem('sases_token')));
        alert(t('node_import_ok'));
        window.closeSubpage();
        openSettings();
      } catch (e) {
        alert(t('node_import_failed') + ': ' + e.message);
      }
    };
    if (nodeId && importBtn && importBtn.parentNode) {
      const clearBtn = document.createElement('button');
      clearBtn.className = 'save-btn';
      clearBtn.style.cssText = 'width:100%;margin-top:8px;background:#ff3b30;';
      clearBtn.textContent = t('node_clear');
      clearBtn.onclick = () => {
        clearNodeIdentity();
        alert(t('node_clear_ok'));
        window.closeSubpage();
        openSettings();
      };
      if (importBtn.parentNode) importBtn.parentNode.appendChild(clearBtn);

      if (profile === 'edge') {
        const applyBtn = document.createElement('button');
        applyBtn.className = 'save-btn';
        applyBtn.style.cssText = 'width:100%;margin-top:8px;background:#34c759;';
        applyBtn.textContent = t('node_apply_creator');
        applyBtn.onclick = async () => {
          const note = prompt(t('node_apply_creator')) || '';
          const portfolio = prompt(t('node_apply_portfolio')) || '';
          try {
            await applyCreator(nodeId, note, portfolio);
            alert(t('node_apply_sent'));
          } catch (e) {
            alert(t('node_apply_failed') + ': ' + e.message);
          }
        };
        if (importBtn.parentNode) importBtn.parentNode.appendChild(applyBtn);
      }
    }
  }, 100);
}

// 挂载到全局
window.openNodeIdentity = openNodeIdentity;
window.openAboutPage = openAboutPage;
window.openSettings = openSettings;
registerSubpageRoute('settings', openSettings, { title: t('settings') });
registerSubpageRoute('about', openAboutPage, { title: t('about_sases') });

// ==================== 手机控制（P0-1B H5 设置面板） ====================
// 说明：本面板只做展示与本地状态占位。后端未接入时统一显示“不可用”，
// 不发起任何远程/网络请求，不伪造授权、白名单或历史数据。
// Android 本地只读桥（window.SASESNative）：
//   - 面板打开时若桥存在，调用 getAccessibilityStatus() 读取 enabled/connected 状态；
//   - 仅在用户点击“刷新/重试”时调用 getReadOnlyUiSnapshot() 读取只读 UI 快照；
//   - 不自动申请无障碍权限、不自动开启服务、不点击或输入。
const MOBILE_CONTROL_STATE = {
  connected: false,
  enabled: false,          // 默认关闭
  authStatus: 'unavailable',
  whitelist: [],
  history: [],
};

function _mcEsc(v) {
  return String(v == null ? '' : v).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function _mcUnavailable() {
  return '<div class="mc-empty">暂不可用：手机控制服务尚未接入</div>';
}

function _mcAuthLabel(st) {
  if (!st.connected) return '不可用（未接入）';
  if (st.authStatus === 'authorized') return '已授权';
  if (st.authStatus === 'revoked') return '已撤销';
  return '未授权';
}

// ---------- Android 本地只读桥 ----------
function _mcBridge() {
  try {
    const b = window.SASESNative;
    if (b && typeof b.getAccessibilityStatus === 'function') return b;
  } catch (e) {}
  return null;
}

function _mcParseJson(raw) {
  if (raw == null) return null;
  if (typeof raw === 'object') return raw;
  try {
    const v = JSON.parse(String(raw));
    return (v && typeof v === 'object') ? v : null;
  } catch (e) {
    return null;
  }
}

function _mcStatusLabel(status) {
  if (status === 'connected') return '已连接';
  if (status === 'enabled_not_connected') return '已启用（未连接）';
  if (status === 'not_enabled') return '未启用';
  if (status === 'not_connected') return '未连接';
  if (status === 'error') return '读取失败';
  return '不可用';
}

function _mcStatusBadge(status) {
  const ok = status === 'connected';
  return `<span class="mc-badge ${ok ? 'mc-badge-ok' : 'mc-badge-off'}" id="mc-bridge-badge">${_mcEsc(_mcStatusLabel(status))}</span>`;
}

function _mcBridgeHint(status) {
  if (status === 'connected') return '无障碍服务已启用并连接，可读取只读 UI 快照';
  if (status === 'enabled_not_connected') return '无障碍服务已启用但尚未连接，请稍后重试';
  if (status === 'not_enabled') return '无障碍服务未启用，请在系统设置中手动开启（本页不会自动申请权限）';
  if (status === 'not_connected') return '无障碍服务未连接，请稍后重试';
  if (status === 'error') return '读取无障碍状态失败';
  return '未检测到 Android 本地只读桥，当前环境不可用';
}

function _mcReadAccessibilityStatus() {
  const bridge = _mcBridge();
  if (!bridge) return { available: false, status: 'unavailable', enabled: false, connected: false, packageName: '', activityName: '' };
  let data = null;
  try {
    data = _mcParseJson(bridge.getAccessibilityStatus());
  } catch (e) {
    data = null;
  }
  if (!data) return { available: true, status: 'error', enabled: false, connected: false, packageName: '', activityName: '' };
  const enabled = !!data.enabled;
  const connected = !!data.connected;
  let status = String(data.status || '');
  if (!status) status = !enabled ? 'not_enabled' : (connected ? 'connected' : 'enabled_not_connected');
  return {
    available: true,
    status,
    enabled,
    connected,
    packageName: connected ? String(data.packageName || '') : '',
    activityName: connected ? String(data.activityName || '') : '',
  };
}

function _mcReadSnapshot() {
  const bridge = _mcBridge();
  if (!bridge || typeof bridge.getReadOnlyUiSnapshot !== 'function') {
    return { available: false, status: 'unavailable', nodes: [] };
  }
  let data = null;
  try {
    data = _mcParseJson(bridge.getReadOnlyUiSnapshot());
  } catch (e) {
    data = null;
  }
  if (!data) return { available: true, status: 'error', nodes: [] };
  const nodes = Array.isArray(data.nodes) ? data.nodes : [];
  return { available: true, status: String(data.status || 'error'), nodes };
}

function _mcReadScreenshotStatus() {
  const bridge = _mcBridge();
  if (!bridge || typeof bridge.getScreenshotStatus !== 'function') {
    return { available: false, authorized: false, status: 'unavailable' };
  }
  let data = null;
  try {
    data = _mcParseJson(bridge.getScreenshotStatus());
  } catch (e) {
    data = null;
  }
  if (!data) return { available: true, authorized: false, status: 'error' };
  return {
    available: true,
    authorized: !!data.authorized,
    status: String(data.status || (data.authorized ? 'authorized' : 'not_authorized')),
  };
}

function _mcReadControlStatus() {
  const bridge = _mcBridge();
  if (!bridge || typeof bridge.getControlStatus !== 'function') {
    return { available: false, enabled: false, status: 'unavailable' };
  }
  let data = null;
  try {
    data = _mcParseJson(bridge.getControlStatus());
  } catch (e) {
    data = null;
  }
  if (!data) return { available: true, enabled: false, status: 'error' };
  return {
    available: true,
    enabled: !!data.enabled,
    status: String(data.status || (data.enabled ? 'enabled' : 'disabled')),
  };
}

function _mcReadAuthorization() {
  const bridge = _mcBridge();
  if (!bridge || typeof bridge.getAuthorizationStatus !== 'function') {
    return { available: false, authorized: false, status: 'unavailable' };
  }
  let data = null;
  try {
    data = _mcParseJson(bridge.getAuthorizationStatus());
  } catch (e) {
    data = null;
  }
  if (!data) return { available: true, authorized: false, status: 'error' };
  const authorized = !!data.authorized;
  let status = String(data.status || '');
  if (!status) status = authorized ? 'authorized' : 'unauthorized';
  return { available: true, authorized, status };
}

function _mcReadWhitelist() {
  const bridge = _mcBridge();
  if (!bridge || typeof bridge.getWhitelist !== 'function') {
    return { available: false, devices: [] };
  }
  let data = null;
  try {
    data = _mcParseJson(bridge.getWhitelist());
  } catch (e) {
    data = null;
  }
  if (!data) return { available: true, devices: [] };
  return { available: true, devices: Array.isArray(data.devices) ? data.devices : [] };
}

function _mcReadHistory() {
  const bridge = _mcBridge();
  if (!bridge || typeof bridge.getControlHistory !== 'function') {
    return { available: false, history: [] };
  }
  let data = null;
  try {
    data = _mcParseJson(bridge.getControlHistory());
  } catch (e) {
    data = null;
  }
  if (!data) return { available: true, history: [] };
  return { available: true, history: Array.isArray(data.history) ? data.history : [] };
}

function _mcRenderBridgeCard(acc, shot) {
  const status = acc.status || 'unavailable';
  if (!shot) shot = { available: false, authorized: false, status: 'unavailable' };
  const shotLabel = shot.authorized ? '已授权' : (shot.available ? '未授权' : '不可用');
  const rows = [];
  rows.push(`<div class="mc-row mc-row-between"><span class="mc-row-main">无障碍服务</span>${_mcStatusBadge(status)}</div>`);
  rows.push(`<div class="mc-row mc-row-between"><span class="mc-row-main">enabled</span><span class="mc-row-sub" id="mc-bridge-enabled">${acc.enabled ? 'true' : 'false'}</span></div>`);
  rows.push(`<div class="mc-row mc-row-between"><span class="mc-row-main">connected</span><span class="mc-row-sub" id="mc-bridge-connected">${acc.connected ? 'true' : 'false'}</span></div>`);
  if (acc.connected && (acc.packageName || acc.activityName)) {
    rows.push(`<div class="mc-row mc-row-between"><span class="mc-row-main">前台应用</span><span class="mc-row-sub">${_mcEsc(acc.packageName)}${acc.activityName ? ' / ' + _mcEsc(acc.activityName) : ''}</span></div>`);
  }
  return `
      <div class="mc-card" id="mc-bridge-card">
        <div class="mc-card-title">Android 本地只读桥</div>
        ${rows.join('')}
        <div class="mc-hint" id="mc-bridge-hint">${_mcEsc(_mcBridgeHint(status))}</div>
        <div class="mc-card-actions" style="margin-top:10px;">
          <button class="mc-btn mc-btn-primary" id="mc-snapshot-btn" ${acc.available ? '' : 'disabled'}>刷新只读 UI 快照</button>
        </div>
        <div class="mc-hint" id="mc-snapshot-hint">仅在点击刷新时读取只读 UI 快照，不会点击或输入</div>
        <div id="mc-snapshot-result"></div>
        <div class="mc-row mc-row-between" style="margin-top:8px;">
          <span class="mc-row-main">截图权限</span>
          <span class="mc-badge ${shot.authorized ? 'mc-badge-ok' : 'mc-badge-off'}" id="mc-screenshot-badge">${shotLabel}</span>
        </div>
        <div class="mc-card-actions" style="margin-top:8px;">
          <button class="mc-btn mc-btn-primary" id="mc-screenshot-btn" ${shot.available ? '' : 'disabled'}>申请截图权限</button>
        </div>
        <div class="mc-hint" id="mc-screenshot-hint">必须通过系统 MediaProjection 弹窗手动同意；本页不会自动申请</div>
      </div>
  `;
}

function _mcRenderSnapshotResult(snap) {
  const box = document.getElementById('mc-snapshot-result');
  const hint = document.getElementById('mc-snapshot-hint');
  if (!box) return;
  if (!snap.available) {
    box.innerHTML = '<div class="mc-empty">暂不可用：未检测到 Android 本地只读桥</div>';
    if (hint) hint.textContent = '当前环境不可用，无法读取只读 UI 快照';
    return;
  }
  if (snap.status !== 'ok') {
    box.innerHTML = `<div class="mc-empty">${_mcEsc(_mcStatusLabel(snap.status))}：无法读取只读 UI 快照</div>`;
    if (hint) hint.textContent = _mcBridgeHint(snap.status);
    return;
  }
  if (!snap.nodes.length) {
    box.innerHTML = '<div class="mc-empty">只读 UI 快照为空</div>';
    if (hint) hint.textContent = '已读取只读 UI 快照（0 个节点）';
    return;
  }
  const items = snap.nodes.slice(0, 50).map((n) => {
    if (n && typeof n === 'object') {
      const label = n.text || n.contentDescription || n.className || n.id || '';
      const cls = n.className || '';
      return `<div class="mc-row"><span class="mc-row-main">${_mcEsc(label)}</span><span class="mc-row-sub">${_mcEsc(cls)}</span></div>`;
    }
    return `<div class="mc-row"><span class="mc-row-main">${_mcEsc(n)}</span></div>`;
  }).join('');
  box.innerHTML = items;
  if (hint) hint.textContent = `已读取只读 UI 快照（${snap.nodes.length} 个节点）`;
}

function _mcReadControllerAllowlist() {
  try {
    const raw = localStorage.getItem('sases_controller_allowlist');
    if (raw === null) return null;
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed.map(String) : null;
  } catch (e) {
    return null;
  }
}

function _mcSaveControllerAllowlist(list) {
  const normalized = list === null ? null : Array.from(new Set((list || []).map(String)));
  try {
    if (normalized === null) localStorage.removeItem('sases_controller_allowlist');
    else localStorage.setItem('sases_controller_allowlist', JSON.stringify(normalized));
  } catch (e) {}
  try {
    const bridge = window.SASESNative;
    if (bridge && typeof bridge.setControllerAllowlist === 'function') {
      bridge.setControllerAllowlist(normalized === null ? '' : JSON.stringify(normalized));
    }
  } catch (e) {}
}

async function _mcLoadControllers() {
  const box = document.getElementById('mc-controller-list');
  const hint = document.getElementById('mc-controller-hint');
  if (!box) return;
  box.innerHTML = '<div class="mc-empty">加载中...</div>';
  try {
    const response = await fetch('/devices/controllers', { headers: _rdHeaders(), cache: 'no-store' });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || ('HTTP ' + response.status));
    const all = Array.isArray(data.controllers) ? data.controllers : [];
    const active = all.filter((c) => String(c.status || '') === 'active');
    if (!active.length) {
      box.innerHTML = '<div class="mc-empty">暂无可用 controller</div>';
      if (hint) hint.textContent = '没有服务端 controller；请先在远程设备页发送一次操作完成注册';
      return;
    }
    const raw = _mcReadControllerAllowlist();
    let selected = raw === null ? null : new Set(raw.filter((id) => active.some((c) => String(c.controller_id || '') === id)));
    if (raw !== null && selected.size === active.length) selected = null;
    box.innerHTML = active.map((c) => {
      const id = String(c.controller_id || '');
      const checked = selected === null || selected.has(id);
      const name = _mcEsc(String(c.name || 'controller'));
      return `<label class="mc-row" style="gap:8px;align-items:center;">
        <input type="checkbox" data-mc-ctrl="${_mcEsc(id)}" ${checked ? 'checked' : ''}>
        <span style="flex:1;min-width:0;">
          <span class="mc-row-main">${name}</span>
          <span class="mc-row-sub">${_mcEsc(id)}</span>
        </span>
      </label>`;
    }).join('');
    box.querySelectorAll('input[data-mc-ctrl]').forEach((checkbox) => {
      checkbox.onchange = () => {
        const id = String(checkbox.dataset.mcCtrl || '');
        let next;
        if (selected === null) {
          next = active.map((c) => String(c.controller_id || '')).filter((x) => x !== id || checkbox.checked);
        } else {
          next = Array.from(selected);
          if (checkbox.checked) {
            if (!next.includes(id)) next.push(id);
          } else {
            next = next.filter((x) => x !== id);
          }
        }
        const allActive = next.length === active.length;
        _mcSaveControllerAllowlist(allActive ? null : next);
        selected = allActive ? null : new Set(next);
        if (hint) hint.textContent = selected === null
          ? '未配置限制：允许服务端白名单内全部 active controller'
          : ('仅允许选中 ' + selected.size + ' / ' + active.length + ' 个 controller');
      };
    });
    if (hint) hint.textContent = selected === null
      ? '未配置限制：允许服务端白名单内全部 active controller'
      : ('仅允许选中 ' + selected.size + ' / ' + active.length + ' 个 controller');
  } catch (e) {
    box.innerHTML = '<div class="mc-empty">控制器加载失败：' + _mcEsc(String(e && e.message ? e.message : e)) + '</div>';
  }
}

function openFloatingOverlaySettings() {
  const bridge = _mcBridge();
  const available = !!(bridge && typeof bridge.requestFloatingOverlay === 'function');
  let running = false;
  try {
    running = !!(available && bridge.isFloatingOverlayRunning && bridge.isFloatingOverlayRunning());
  } catch (e) {}
  const contentHtml = `
    <div class="mc-panel">
      <div class="mc-card" id="set-floating-card">
        <div class="mc-card-title">悬浮按钮</div>
        <div class="mc-row mc-row-between">
          <span class="mc-row-main">SASES 悬浮 logo</span>
          <span class="mc-badge ${running ? 'mc-badge-ok' : 'mc-badge-off'}" id="set-floating-badge">${!available ? '不可用' : (running ? '开启' : '关闭')}</span>
        </div>
        <div class="mc-hint" id="set-floating-hint">需在系统设置中手动授权“显示在其他应用上层”；本页不会自动授权。悬浮按钮可拖动，轻点展开“打开/×”，× 关闭悬浮服务。</div>
        <div class="mc-hint" id="set-floating-audit"></div>
        <div class="mc-card-actions" style="margin-top:10px;">
          <button class="mc-btn mc-btn-primary" id="set-floating-toggle" ${available ? '' : 'disabled'}>${running ? '关闭悬浮按钮' : '开启悬浮按钮'}</button>
        </div>
      </div>
    </div>
  `;
  window.openSubpage('悬浮按钮', contentHtml);
  setTimeout(() => {
    const btn = document.getElementById('set-floating-toggle');
    const badge = document.getElementById('set-floating-badge');
    const audit = document.getElementById('set-floating-audit');
    const fmt = (ms) => {
      if (!ms) return '—';
      try { return new Date(ms).toLocaleString(); } catch (e) { return String(ms); }
    };
    const refreshAudit = () => {
      if (!audit) return;
      const b = _mcBridge();
      if (!b || typeof b.getFloatingOverlayStatus !== 'function') {
        audit.textContent = '当前页面未接入 Android 本地状态桥；无法读取悬浮审计。';
        return;
      }
      try {
        const st = JSON.parse(b.getFloatingOverlayStatus() || '{}');
        audit.textContent = '状态审计：最近启动 ' + fmt(st.started_at) +
          ' · 最近停止 ' + fmt(st.stopped_at) +
          ' · 最近敏感页隐藏 ' + fmt(st.sensitive_hidden_at);
      } catch (e) {
        audit.textContent = '悬浮审计读取失败。';
      }
    };
    if (btn) {
      btn.onclick = () => {
        const b = _mcBridge();
        if (!b || typeof b.requestFloatingOverlay !== 'function') return;
        try {
          if (b.isFloatingOverlayRunning && b.isFloatingOverlayRunning()) {
            b.stopFloatingOverlay();
          } else {
            b.requestFloatingOverlay();
          }
        } catch (e) {}
        setTimeout(() => {
          let on = false;
          try { on = !!(b.isFloatingOverlayRunning && b.isFloatingOverlayRunning()); } catch (e) {}
          if (badge) {
            badge.textContent = on ? '开启' : '关闭';
            badge.className = 'mc-badge ' + (on ? 'mc-badge-ok' : 'mc-badge-off');
          }
          btn.textContent = on ? '关闭悬浮按钮' : '开启悬浮按钮';
          refreshAudit();
        }, 500);
      };
    }
    refreshAudit();
  }, 0);
}

export function openMobileControl() {
  const acc = _mcReadAccessibilityStatus();
  const shot = _mcReadScreenshotStatus();
  const control = _mcReadControlStatus();
  const auth = _mcReadAuthorization();
  const whitelist = _mcReadWhitelist();
  const history = _mcReadHistory();
  const st = MOBILE_CONTROL_STATE;
  const connected = !!acc.available && !!auth.available;
  st.connected = connected;
  st.authStatus = auth.available ? auth.status : 'unavailable';
  st.whitelist = whitelist.devices || [];
  st.history = history.history || [];
  const toggleDisabled = (control.available && auth.authorized) ? '' : 'disabled';
  const toggleChecked = (control.available && control.enabled && auth.authorized) ? 'checked' : '';
  const authText = _mcAuthLabel(st);
  const authOk = connected && st.authStatus === 'authorized';
  const whitelistHtml = st.whitelist.length
    ? st.whitelist.map((d) => `<div class="mc-row"><span class="mc-row-main">${_mcEsc(d.name || d.id || '')}</span><span class="mc-row-sub">${_mcEsc(d.id || '')}</span></div>`).join('')
    : (connected ? '<div class="mc-empty">暂无白名单设备</div>' : _mcUnavailable());
  const historyHtml = st.history.length
    ? st.history.map((h) => `<div class="mc-row"><span class="mc-row-main">${_mcEsc(h.action || '')}</span><span class="mc-row-sub">${_mcEsc(h.time || '')}</span></div>`).join('')
    : (connected ? '<div class="mc-empty">暂无控制历史</div>' : _mcUnavailable());
  const _ovBridge = _mcBridge();
  const overlayAvailable = !!(_ovBridge && typeof _ovBridge.requestFloatingOverlay === 'function');
  let overlayOn = false;
  try {
    overlayOn = !!(overlayAvailable && _ovBridge.isFloatingOverlayRunning &&
      _ovBridge.isFloatingOverlayRunning());
  } catch (e) {}

  const contentHtml = `
    <div class="mc-panel">
      ${_mcRenderBridgeCard(acc, shot)}

      <div class="mc-card" id="mc-overlay-card">
        <div class="mc-card-title">悬浮按钮</div>
        <div class="mc-row mc-row-between">
          <span class="mc-row-main">悬浮 SASES logo</span>
          <span class="mc-badge ${overlayOn ? 'mc-badge-ok' : 'mc-badge-off'}" id="mc-overlay-badge">${overlayOn ? '开启' : (overlayAvailable ? '关闭' : '不可用')}</span>
        </div>
        <div class="mc-hint">需在系统设置中手动授权“显示在其他应用上层”；本页不会自动授权。悬浮按钮可拖动，点开显示打开/关闭。</div>
        <div class="mc-hint" id="mc-overlay-audit"></div>
        <div class="mc-card-actions" style="margin-top:8px;">
          <button class="mc-btn mc-btn-primary" id="mc-overlay-toggle" ${overlayAvailable ? '' : 'disabled'}>${overlayOn ? '关闭悬浮按钮' : '开启悬浮按钮'}</button>
        </div>
      </div>

      <div class="mc-card">
        <div class="mc-card-title">总开关</div>
        <div class="mc-row mc-row-between">
          <span class="mc-row-main">允许手机控制本设备</span>
          <label class="mc-switch">
            <input type="checkbox" id="mc-toggle" ${toggleChecked} ${toggleDisabled}>
            <span class="mc-switch-slider"></span>
          </label>
        </div>
        <div class="mc-hint">${!auth.authorized ? '请先授权本机控制；未授权时总开关不可用' : (control.available ? (control.enabled ? 'P1 本机控制已开启；关闭后立即禁止点击' : 'P1 本机控制默认关闭；开启后才允许点击') : '未接入手机控制服务，开关不可用（默认关闭）')}</div>
      </div>

      <div class="mc-card">
        <div class="mc-card-title">授权状态</div>
        <div class="mc-row mc-row-between">
          <span class="mc-row-main">当前授权</span>
          <span class="mc-badge ${authOk ? 'mc-badge-ok' : 'mc-badge-off'}" id="mc-auth-badge">${authText}</span>
        </div>
        <div class="mc-hint">${connected ? '由 Android 本地授权策略管理' : '未接入手机控制服务，无法读取授权状态'}</div>
        <div class="mc-card-actions" style="margin-top:8px;">
          <button class="mc-btn mc-btn-primary" id="mc-auth-grant" ${connected && !auth.authorized ? '' : 'disabled'}>授权本机控制</button>
          <button class="mc-btn mc-btn-danger" id="mc-auth-revoke" ${connected && auth.authorized ? '' : 'disabled'}>撤销授权</button>
        </div>
      </div>

      <div class="mc-card">
        <div class="mc-card-title">白名单设备</div>
        ${whitelistHtml}
      </div>

      <div class="mc-card">
        <div class="mc-card-title">控制器本地允许列表</div>
        <div class="mc-hint" id="mc-controller-hint">正在加载服务端 controller…</div>
        <div id="mc-controller-list"></div>
        <div class="mc-card-actions" style="margin-top:8px;">
          <button class="mc-btn mc-btn-primary" id="mc-controller-refresh">刷新控制器</button>
        </div>
      </div>

      <div class="mc-card">
        <div class="mc-card-title">控制历史摘要</div>
        ${historyHtml}
      </div>

      <div class="mc-card mc-card-actions">
        <button class="mc-btn mc-btn-danger" id="mc-stop" ${connected ? '' : 'disabled'}>停止并撤销授权</button>
        <div class="mc-hint">${connected ? '将立即终止当前手机控制会话' : '未接入手机控制服务，停止/撤销不可用'}</div>
      </div>
    </div>
  `;

  window.openSubpage('手机控制', contentHtml);

  setTimeout(() => {
    const controllerRefresh = document.getElementById('mc-controller-refresh');
    if (controllerRefresh) controllerRefresh.onclick = _mcLoadControllers;
    _mcLoadControllers();
    const overlayBtn = document.getElementById('mc-overlay-toggle');
    if (overlayBtn) {
      overlayBtn.onclick = () => {
        const bridge = _mcBridge();
        if (!bridge || typeof bridge.requestFloatingOverlay !== 'function') return;
        try {
          if (bridge.isFloatingOverlayRunning && bridge.isFloatingOverlayRunning()) {
            bridge.stopFloatingOverlay();
          } else {
            bridge.requestFloatingOverlay();
          }
        } catch (e) {}
        setTimeout(openMobileControl, 400);
      };
    }
    const overlayAudit = document.getElementById('mc-overlay-audit');
    const refreshOverlayAudit = () => {
      if (!overlayAudit) return;
      const b = _mcBridge();
      const fmt = (ms) => {
        if (!ms) return '—';
        try { return new Date(ms).toLocaleString(); } catch (e) { return String(ms); }
      };
      if (!b || typeof b.getFloatingOverlayStatus !== 'function') {
        overlayAudit.textContent = '当前页面未接入 Android 本地状态桥；无法读取悬浮审计。';
        return;
      }
      try {
        const st = JSON.parse(b.getFloatingOverlayStatus() || '{}');
        overlayAudit.textContent = '状态审计：最近启动 ' + fmt(st.started_at) +
          ' · 最近停止 ' + fmt(st.stopped_at) +
          ' · 最近敏感页隐藏 ' + fmt(st.sensitive_hidden_at);
      } catch (e) {
        overlayAudit.textContent = '悬浮审计读取失败。';
      }
    };
    refreshOverlayAudit();
    const toggle = document.getElementById('mc-toggle');
    if (toggle && control.available) {
      toggle.onchange = () => {
        const bridge = _mcBridge();
        if (!bridge || typeof bridge.setControlEnabled !== 'function') return;
        try {
          bridge.setControlEnabled(!!toggle.checked);
          MOBILE_CONTROL_STATE.enabled = !!toggle.checked;
        } catch (e) {}
      };
    }
    const grant = document.getElementById('mc-auth-grant');
    if (grant) {
      grant.onclick = () => {
        const bridge = _mcBridge();
        if (bridge && typeof bridge.grantAuthorization === 'function') {
          try { bridge.grantAuthorization(); } catch (e) {}
          setTimeout(openMobileControl, 150);
        }
      };
    }
    const revoke = document.getElementById('mc-auth-revoke');
    if (revoke) {
      revoke.onclick = () => {
        const bridge = _mcBridge();
        if (bridge && typeof bridge.revokeAuthorization === 'function') {
          try { bridge.revokeAuthorization(); } catch (e) {}
          setTimeout(openMobileControl, 150);
        }
      };
    }
    const stop = document.getElementById('mc-stop');
    if (stop && connected) {
      stop.onclick = () => {
        const bridge = _mcBridge();
        if (bridge && typeof bridge.revokeAuthorization === 'function') {
          try { bridge.revokeAuthorization(); } catch (e) {}
        } else if (bridge && typeof bridge.setControlEnabled === 'function') {
          try { bridge.setControlEnabled(false); } catch (e) {}
        }
        MOBILE_CONTROL_STATE.enabled = false;
        MOBILE_CONTROL_STATE.authStatus = 'revoked';
        if (toggle) toggle.checked = false;
        setTimeout(openMobileControl, 150);
      };
    }
    // 仅在用户点击“刷新只读 UI 快照”时调用 getReadOnlyUiSnapshot
    const snapBtn = document.getElementById('mc-snapshot-btn');
    if (snapBtn && acc.available) {
      snapBtn.onclick = () => {
        const snap = _mcReadSnapshot();
        _mcRenderSnapshotResult(snap);
      };
    }
    const shotBtn = document.getElementById('mc-screenshot-btn');
    if (shotBtn && shot.available) {
      shotBtn.onclick = () => {
        const bridge = _mcBridge();
        if (!bridge || typeof bridge.requestScreenshotPermission !== 'function') return;
        try { bridge.requestScreenshotPermission(); } catch (e) {}
        setTimeout(() => {
          const now = _mcReadScreenshotStatus();
          const badge = document.getElementById('mc-screenshot-badge');
          const hint = document.getElementById('mc-screenshot-hint');
          if (badge) {
            badge.textContent = now.authorized ? '已授权' : '未授权';
            badge.className = 'mc-badge ' + (now.authorized ? 'mc-badge-ok' : 'mc-badge-off');
          }
          if (hint) hint.textContent = now.authorized ? '截图权限已授权；仍需系统弹窗由用户手动确认' : '请在弹出的系统 MediaProjection 弹窗中手动同意';
        }, 1200);
      };
    }
  }, 0);
}

function _rdToken() {
  try {
    return localStorage.getItem('sases_token') || sessionStorage.getItem('sases_token') || '';
  } catch (e) {
    return '';
  }
}

function _rdHeaders(extra) {
  return Object.assign({
    Authorization: 'Bearer ' + _rdToken(),
    Accept: 'application/json'
  }, extra || {});
}

function _rdClearControllerIdentity() {
  try {
    localStorage.removeItem('sases_controller_token');
    localStorage.removeItem('sases_controller_id');
  } catch (e) {}
  const hint = document.getElementById('rd-controller-hint');
  if (hint) hint.textContent = '控制器身份：首次发送操作时自动注册';
}

async function _rdLoadControllers() {
  const box = document.getElementById('rd-controllers');
  if (!box) return;
  box.innerHTML = '<div class="mc-empty">加载中...</div>';
  try {
    const response = await fetch('/devices/controllers', { headers: _rdHeaders(), cache: 'no-store' });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || ('HTTP ' + response.status));
    const rows = Array.isArray(data.controllers) ? data.controllers : [];
    const current = localStorage.getItem('sases_controller_id') || '';
    if (!rows.length) {
      box.innerHTML = '<div class="mc-empty">暂无控制器；发送一次操作后自动注册</div>';
      return;
    }
    box.innerHTML = rows.map((c) => {
      const id = _mcEsc(String(c.controller_id || ''));
      const name = _mcEsc(String(c.name || 'SASES Web Controller'));
      const active = String(c.status || '') === 'active';
      const isCurrent = id === _mcEsc(current);
      return `<div class="mc-row" style="align-items:flex-start;gap:8px;">
        <div style="flex:1;min-width:0;">
          <div class="mc-row-main">${name}${isCurrent ? '（当前浏览器）' : ''}</div>
          <div class="mc-row-sub">${id} · ${active ? 'active' : _mcEsc(String(c.status || ''))}</div>
        </div>
        ${active ? `<button class="mc-btn" data-rd-revoke="${id}">撤销</button>` : ''}
      </div>`;
    }).join('');
    box.querySelectorAll('[data-rd-revoke]').forEach((button) => {
      button.onclick = async () => {
        const id = button.dataset.rdRevoke || '';
        if (!id) return;
        try {
          const revoke = await fetch('/devices/controllers/' + encodeURIComponent(id) + '/revoke', {
            method: 'POST', headers: _rdHeaders()
          });
          const revokeData = await revoke.json().catch(() => ({}));
          if (!revoke.ok) throw new Error(revokeData.detail || ('HTTP ' + revoke.status));
          if (id === localStorage.getItem('sases_controller_id')) _rdClearControllerIdentity();
          await _rdLoadControllers();
        } catch (e) {
          box.insertAdjacentHTML('beforeend', '<div class="mc-empty">撤销失败：' + _mcEsc(String(e && e.message ? e.message : e)) + '</div>');
        }
      };
    });
  } catch (e) {
    box.innerHTML = '<div class="mc-empty">控制器加载失败：' + _mcEsc(String(e && e.message ? e.message : e)) + '</div>';
  }
}

async function _rdEnsureController() {
  try {
    const existing = localStorage.getItem('sases_controller_token') || '';
    if (existing) {
      const hint = document.getElementById('rd-controller-hint');
      const cid = localStorage.getItem('sases_controller_id') || '';
      if (hint && cid) hint.textContent = '控制器身份：' + cid;
      return existing;
    }
    const response = await fetch('/devices/controllers', {
      method: 'POST',
      headers: _rdHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify({ name: 'SASES Web Controller' })
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || ('HTTP ' + response.status));
    if (!data.token) throw new Error('控制器注册未返回 token');
    localStorage.setItem('sases_controller_token', data.token);
    localStorage.setItem('sases_controller_id', data.controller_id || '');
    const hint = document.getElementById('rd-controller-hint');
    if (hint) hint.textContent = '控制器身份：' + (data.controller_id || '');
    return data.token;
  } catch (e) {
    throw new Error('控制器身份注册失败：' + (e && e.message ? e.message : e));
  }
}

async function _rdSend(deviceId, action, extra) {
  const output = document.getElementById('rd-result');
  const card = document.getElementById('rd-result-card');
  if (!output || !card) return;
  card.style.display = '';
  output.textContent = '正在发送命令...';
  try {
    const controllerToken = await _rdEnsureController();
    const response = await fetch('/devices/commands', {
      method: 'POST',
      headers: _rdHeaders({ 'Content-Type': 'application/json', 'X-SASES-Controller-Token': controllerToken }),
      body: JSON.stringify({
        target_device: deviceId,
        content: JSON.stringify(Object.assign({ action: action }, extra || {}))
      })
    });
    const data = await response.json();
    if (response.status === 403) {
      localStorage.removeItem('sases_controller_token');
      localStorage.removeItem('sases_controller_id');
      throw new Error('控制器身份已失效或被撤销，请重新发送操作以重新注册');
    }
    if (!response.ok) throw new Error(data.detail || ('HTTP ' + response.status));
    const command = data.command || {};
    if (!command.id) throw new Error('命令未返回 id');
    let final = null;
    for (let i = 0; i < 30; i++) {
      await new Promise((resolve) => setTimeout(resolve, 1000));
      const listResponse = await fetch(
        '/devices/commands?target_device=' + encodeURIComponent(deviceId),
        { headers: _rdHeaders(), cache: 'no-store' }
      );
      const listData = await listResponse.json();
      final = (listData.commands || []).find((c) => Number(c.id) === Number(command.id));
      if (final && final.status !== 'pending') break;
    }
    if (!final) {
      output.textContent = '命令已提交，等待手机响应（id ' + command.id + '）';
      return;
    }
    let resultText = final.result || '';
    if (resultText) {
      try {
        resultText = JSON.stringify(JSON.parse(resultText), null, 2);
      } catch (e) {}
    }
    output.textContent = '命令 #' + final.id + ' ' + final.status + '\n' + resultText;
  } catch (e) {
    output.textContent = '失败：' + (e && e.message ? e.message : e);
  }
}

async function _rdLoadDevices() {
  const list = document.getElementById('rd-list');
  if (!list) return;
  list.innerHTML = '<div class="mc-empty">加载中...</div>';
  try {
    const response = await fetch('/devices', { headers: _rdHeaders(), cache: 'no-store' });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || ('HTTP ' + response.status));
    const devices = Array.isArray(data.devices) ? data.devices : [];
    const mobile = devices.filter((d) => String(d.device_type || '').toLowerCase() === 'mobile');
    if (!mobile.length) {
      const target = document.getElementById('rd-target');
      if (target) {
        target.innerHTML = '';
        target.disabled = true;
      }
      const send = document.getElementById('rd-send-action');
      if (send) send.disabled = true;
      list.innerHTML = '<div class="mc-empty">暂无手机设备；请先在手机端授权并保持 SASES 页面打开</div>';
      return;
    }
    list.innerHTML = mobile.map((d) => {
      const id = _mcEsc(String(d.device_id || ''));
      const name = _mcEsc(String(d.name || 'SASES Mobile'));
      const online = !!d.online;
      const disabled = online ? '' : 'disabled';
      return `<div class="mc-row" style="align-items:flex-start;gap:8px;">
        <div style="flex:1;min-width:0;">
          <div class="mc-row-main">${name}</div>
          <div class="mc-row-sub">${id} · mobile · ${online ? 'online' : 'offline'}</div>
        </div>
        <div style="display:flex;gap:6px;flex-wrap:wrap;">
          <button class="mc-btn mc-btn-primary" data-rd-device="${id}" data-rd-action="mobile.state" ${disabled}>状态</button>
          <button class="mc-btn mc-btn-primary" data-rd-device="${id}" data-rd-action="mobile.snapshot" ${disabled}>快照</button>
        </div>
      </div>`;
    }).join('');
    const target = document.getElementById('rd-target');
    if (target) {
      target.innerHTML = mobile.map((d) => {
        const id = _mcEsc(String(d.device_id || ''));
        const name = _mcEsc(String(d.name || 'SASES Mobile'));
        return `<option value="${id}">${name} · ${id}</option>`;
      }).join('');
      target.disabled = false;
    }
    const send = document.getElementById('rd-send-action');
    if (send) send.disabled = false;
    list.querySelectorAll('button[data-rd-action]').forEach((button) => {
      button.onclick = () => _rdSend(button.dataset.rdDevice, button.dataset.rdAction);
    });
  } catch (e) {
    const target = document.getElementById('rd-target');
    if (target) {
      target.innerHTML = '';
      target.disabled = true;
    }
    const send = document.getElementById('rd-send-action');
    if (send) send.disabled = true;
    list.innerHTML = `<div class="mc-empty">加载失败：${_mcEsc(String(e && e.message ? e.message : e))}</div>`;
  }
}

function openRemoteDevices() {
  const contentHtml = `
    <div class="mc-panel">
      <div class="mc-card">
        <div class="mc-card-title">远程手机</div>
        <div class="mc-hint">仅显示当前账号下已注册的手机设备；选择设备读取状态或只读 UI 快照</div>
        <div class="mc-hint" id="rd-controller-hint">控制器身份：首次发送操作时自动注册</div>
        <div id="rd-list"></div>
        <div class="mc-card-actions" style="margin-top:8px;">
          <button class="mc-btn mc-btn-primary" id="rd-refresh">刷新设备</button>
        </div>
      </div>
      <div class="mc-card">
        <div class="mc-card-title">控制器白名单</div>
        <div class="mc-hint">每个浏览器/控制器独立 token；撤销后该控制器需重新注册</div>
        <div id="rd-controllers"></div>
        <div class="mc-card-actions" style="margin-top:8px;">
          <button class="mc-btn mc-btn-primary" id="rd-controllers-refresh">刷新控制器</button>
        </div>
      </div>
      <div class="mc-card">
        <div class="mc-card-title">设备操作</div>
        <div class="mc-hint">仅用于已授权设备；点击/输入受手机本地总开关约束</div>
        <select id="rd-target" disabled style="width:100%;box-sizing:border-box;padding:10px;border:1px solid #eee;border-radius:8px;margin-bottom:8px;"></select>
        <select id="rd-action" style="width:100%;box-sizing:border-box;padding:10px;border:1px solid #eee;border-radius:8px;margin-bottom:8px;">
          <option value="mobile.tap_node">点击节点 tap_node</option>
          <option value="mobile.set_text">输入文本 set_text</option>
          <option value="mobile.launch_app">启动应用 launch_app</option>
          <option value="mobile.key">按键 key</option>
          <option value="mobile.scroll">滚动 scroll</option>
          <option value="mobile.long_press">长按 long_press</option>
          <option value="mobile.swipe">滑动 swipe</option>
        </select>
        <input id="rd-view-id" placeholder="viewId（可选）" style="width:100%;box-sizing:border-box;padding:10px;border:1px solid #eee;border-radius:8px;margin-bottom:8px;">
        <input id="rd-text" placeholder="节点文本 / description（可选）" style="width:100%;box-sizing:border-box;padding:10px;border:1px solid #eee;border-radius:8px;margin-bottom:8px;">
        <input id="rd-value" placeholder="set_text 输入值" style="width:100%;box-sizing:border-box;padding:10px;border:1px solid #eee;border-radius:8px;margin-bottom:8px;">
        <textarea id="rd-args" placeholder='可选 JSON 参数：{"package":"com.android.settings"}；swipe 需 {"x1":500,"y1":1500,"x2":500,"y2":500}' style="width:100%;box-sizing:border-box;padding:10px;border:1px solid #eee;border-radius:8px;margin-bottom:8px;min-height:54px;"></textarea>
        <button class="mc-btn mc-btn-primary" id="rd-send-action" disabled>发送操作</button>
      </div>
      <div class="mc-card" id="rd-result-card" style="display:none;">
        <div class="mc-card-title">命令结果</div>
        <pre id="rd-result" style="white-space:pre-wrap;word-break:break-word;font-size:12px;margin:0;"></pre>
      </div>
    </div>
  `;
  window.openSubpage('远程设备', contentHtml);
  setTimeout(() => {
    const refresh = document.getElementById('rd-refresh');
    if (refresh) refresh.onclick = _rdLoadDevices;
    const controllerRefresh = document.getElementById('rd-controllers-refresh');
    if (controllerRefresh) controllerRefresh.onclick = _rdLoadControllers;
    const send = document.getElementById('rd-send-action');
    if (send) send.onclick = async () => {
      const target = document.getElementById('rd-target');
      const action = document.getElementById('rd-action');
      if (!target || !target.value || !action) return;
      const extra = {};
      const viewId = document.getElementById('rd-view-id');
      const text = document.getElementById('rd-text');
      const value = document.getElementById('rd-value');
      const argsInput = document.getElementById('rd-args');
      if (argsInput && argsInput.value.trim()) {
        try {
          const parsed = JSON.parse(argsInput.value);
          if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) throw new Error('参数必须是 JSON 对象');
          Object.assign(extra, parsed);
        } catch (e) {
          const output = document.getElementById('rd-result');
          const card = document.getElementById('rd-result-card');
          if (card) card.style.display = '';
          if (output) output.textContent = '失败：参数 JSON 无效：' + (e && e.message ? e.message : e);
          return;
        }
      }
      if (viewId) extra.viewId = viewId.value || '';
      if (text) { extra.text = text.value || ''; extra.description = text.value || ''; }
      if (action.value === 'mobile.set_text' && value) extra.value = value.value || '';
      await _rdSend(target.value, action.value, extra);
    };
    _rdLoadDevices();
    _rdLoadControllers();
  }, 0);
}

window.openRemoteDevices = openRemoteDevices;
registerSubpageRoute('remote-devices', openRemoteDevices, { title: '远程设备' });
window.openMobileControl = openMobileControl;
registerSubpageRoute('mobile-control', openMobileControl, { title: '手机控制' });
registerSubpageRoute('about', openAboutPage, { title: t('about_sases') });
