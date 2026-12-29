import './chat_process.js';
import './chat_ask.js';
import './mini_mode.js';
import './wisdom_item.js';
console.log('[main] loaded');
// static/modules/main.js
// 会话胶囊：后台任务 / 子智能体 / 权限
import './session_pills.js?v=20261204';
import './api_pill.js';
import './frontend_errors.js?v=20261133';
import './agi_approval.js?v=20261134';
import './chat_approval.js';
import { initChildWindow } from './child_window.js?v=20261142';
import { initAgiNotifications } from './agi_notifications.js?v=20261136';
import { login, register, isLoggedIn } from './auth.js';
import { api } from './api.js';
import { initMessages } from './messages.js';
import { initChat, openChatWindow, closeChatWindow, restoreActiveChat } from './chat.js';
import { initContacts } from './contacts.js?v=20261150';
import { initDiscover } from './discover.js?v=20261220a';
import { initMe } from './me.js?v=20261205';
import './me_models.js?v=20261211';
import './me_wallet.js';
import './compute_wallet.js';
import './me_settings.js';
import './me_memory.js';
import './pet.js';
import './base.js';
import './chat_trace.js?v=2';
import './chat_history_rail.js?v=20261132';
import './onboarding.js';
import { openSubpage, closeSubpage, restoreLastSubpage } from './subpage.js?v=20261213';
import { openGroupChat, closeGroupChat } from './group_chat.js';
import { openGlobalSearch } from './search.js';
import { initSideDrawer } from './sidebar.js?v=13';
import { showPlusMenu } from './plus_menu.js';
import { t, setLang, getLang } from './i18n.js';
import { initPersonality, openPersonalityPanel } from './personality.js?v=4';
import { showToast } from './ui_sheet.js';

// P2 offline H5, stage 1: read-only cache for conversation list/messages.
// Cache is isolated by user id and never used for writes or streaming events.
(function installSasesOfflineReadCache() {
  if (typeof window === 'undefined' || window.__sasesOfflineReadCacheInstalled) return;
  window.__sasesOfflineReadCacheInstalled = true;
  const originalFetch = window.fetch.bind(window);
  const PREFIX = 'sases_offline_v1:';
  const TTL_MS = 24 * 60 * 60 * 1000;
  const MAX_ENTRIES = 80;

  function currentUserId() {
    try {
      return String(localStorage.getItem('sases_user_id') || sessionStorage.getItem('sases_user_id') || '');
    } catch (e) {
      return '';
    }
  }

  function cacheableUrl(url, method) {
    if (String(method || 'GET').toUpperCase() !== 'GET') return false;
    if (url.origin !== window.location.origin) return false;
    if (url.pathname === '/messages/conversations') return true;
    return /^\/messages\/conversations\/[^/]+\/messages$/.test(url.pathname);
  }

  function keyFor(userId, url) {
    return PREFIX + userId + ':' + url.pathname + (url.search || '');
  }

  function pruneCache() {
    try {
      const keys = [];
      for (let i = 0; i < localStorage.length; i++) {
        const key = localStorage.key(i);
        if (!key || !key.startsWith(PREFIX)) continue;
        let ts = 0;
        try { ts = JSON.parse(localStorage.getItem(key) || '{}').ts || 0; } catch (e) {}
        keys.push({ key, ts });
      }
      keys.sort((a, b) => a.ts - b.ts);
      while (keys.length > MAX_ENTRIES) localStorage.removeItem(keys.shift().key);
    } catch (e) {}
  }

  function readCache(userId, url) {
    try {
      const raw = localStorage.getItem(keyFor(userId, url));
      if (!raw) return '';
      const item = JSON.parse(raw);
      if (!item || !item.text) return '';
      if (!item.ts || Date.now() - item.ts > TTL_MS) {
        localStorage.removeItem(keyFor(userId, url));
        return '';
      }
      return String(item.text);
    } catch (e) {
      return '';
    }
  }

  function writeCache(userId, url, text) {
    if (!userId || !text) return;
    try {
      localStorage.setItem(keyFor(userId, url), JSON.stringify({ ts: Date.now(), text: text }));
      pruneCache();
    } catch (e) {
      // Ignore quota errors: offline cache must never break online requests.
    }
  }

  window.fetch = async function sasesOfflineCachedFetch(input, init) {
    let url = null;
    let method = 'GET';
    try {
      if (input && typeof input === 'object' && typeof input.url === 'string') {
        url = new URL(input.url, window.location.href);
        method = (init && init.method) || input.method || 'GET';
      } else {
        url = new URL(String(input), window.location.href);
        method = (init && init.method) || 'GET';
      }
    } catch (e) {
      return originalFetch(input, init);
    }
    const userId = currentUserId();
    const canCache = !!userId && cacheableUrl(url, method);
    if (!canCache) return originalFetch(input, init);

    try {
      const response = await originalFetch(input, init);
      if (response && response.ok) {
        const clone = response.clone();
        clone.text().then((text) => writeCache(userId, url, text)).catch(() => {});
      }
      return response;
    } catch (networkError) {
      const cached = readCache(userId, url);
      if (cached) {
        return new Response(cached, {
          status: 200,
          headers: { 'Content-Type': 'application/json; charset=utf-8', 'X-SASES-Offline-Cache': '1' }
        });
      }
      throw networkError;
    }
  };
})();

window.initMe = initMe;
if (typeof window !== 'undefined' && !window.__sasesAlertToast) {
  window.__sasesAlertToast = true;
  window.alert = (msg) => showToast(String(msg == null ? '' : msg), 3600);
}
window.openChatWindow = openChatWindow;
window.closeChatWindow = closeChatWindow;
window.__sasesHandleBack = function () {
  try {
    var sub = document.getElementById('view-subpage');
    if (sub && (sub.classList.contains('active') || getComputedStyle(sub).display === 'flex')) {
      if (typeof window.goBackSubpage === 'function') { window.goBackSubpage(); return true; }
      if (typeof window.closeSubpage === 'function') { window.closeSubpage(); return true; }
    }
    var chat = document.getElementById('view-chat-window');
    if (chat && getComputedStyle(chat).display !== 'none') {
      if (typeof window.closeChatWindow === 'function') { window.closeChatWindow(); return true; }
    }
    var active = document.querySelector('.view.active');
    if (active && active.id && active.id !== 'view-messages') {
      var nav = document.querySelector('.bottom-nav .nav-btn[data-view="messages"]');
      if (nav) { nav.click(); return true; }
    }
  } catch (e) {}
  return false;
};

document.addEventListener('DOMContentLoaded', function () {
  return;
});

document.addEventListener('DOMContentLoaded', () => {
  console.log('[main] DOMContentLoaded');
  window.currentGroupChat = false;
  applyLanguage();
  // 语言切换后重新应用静态文案（登录页/底部导航/顶栏等），
  // 之前只有 sidebar/discover 监听 langchange，主界面文案不会刷新。
  window.addEventListener('langchange', () => {
    applyLanguage();
    // me 页文案是 innerHTML 缓存的，必须强制重绘，否则切语言后仍是旧语言
    const meView = document.getElementById('view-me');
    const meVisible = meView && meView.classList.contains('active');
    if (meVisible && typeof window.initMe === 'function') window.initMe(true);
    // 已打开的子页（设置/语言选择等）文案同样是快照，直接关闭避免显示旧语言
    const subpage = document.getElementById('view-subpage');
    if (subpage && subpage.classList.contains('active') && typeof window.closeSubpage === 'function') {
      window.closeSubpage();
    }
  });
  initLoginUI();
  initBottomNav();
  initTopActions();
  if (!localStorage.getItem('sases_chat_protocol')) {
    try {
      const _tok = (localStorage.getItem('sases_token') || sessionStorage.getItem('sases_token')) || '';
      fetch('/messages/protocol', { headers: { Authorization: 'Bearer ' + _tok } })
        .then(r => r.ok ? r.json() : null)
        .then(d => { if (d && d.protocol) localStorage.setItem('sases_chat_protocol', d.protocol); })
        .catch(() => {});
    } catch (e) {}
  }
  initChat();
  initSideDrawer();
  window.openPersonalityPanel = openPersonalityPanel;
  checkAuthState();
  _ensureDeviceIdentity().catch(() => {});
  try { _startMobileCommandConsumer(); } catch (e) {}
  const _later = () => {
    initPersonality();
    initChildWindow();
    initAgiNotifications();
  };
  if ('requestIdleCallback' in window) requestIdleCallback(_later, { timeout: 1500 });
  else setTimeout(_later, 600);
});

function applyLanguage() {
  const lang = getLang();
  const isEn = lang === 'en';

  // 语言按钮激活态与当前语言保持一致（刷新后也正确）
  document.querySelectorAll('.lang-btn').forEach(b => {
    b.classList.toggle('active', b.dataset.lang === lang);
  });

  // ========== 登录界面 ==========
  const loginTitle = document.getElementById('login-title');
  if (loginTitle) loginTitle.textContent = t('login_title');
  const loginSubtitle = document.getElementById('login-subtitle');
  if (loginSubtitle) loginSubtitle.textContent = t('login_subtitle');
  const loginUsername = document.getElementById('login-username');
  if (loginUsername) loginUsername.placeholder = t('login_username_placeholder');
  const loginPassword = document.getElementById('login-password');
  if (loginPassword) loginPassword.placeholder = t('login_password_placeholder');
  const loginBtn = document.getElementById('login-btn');
  if (loginBtn) loginBtn.textContent = t('login_button');

  // 注册 / 找回密码
  const goRegister = document.getElementById('go-register');
  if (goRegister) goRegister.textContent = t('register_link');
  const forgotPassword = document.getElementById('forgot-password');
  if (forgotPassword) forgotPassword.textContent = t('forgot_password');

  // 用户协议行
  const agreementText = document.getElementById('agreement-text');
  if (agreementText) {
    const userAgreementLink = document.getElementById('user-agreement-link');
    const privacyPolicyLink = document.getElementById('privacy-policy-link');
    if (userAgreementLink) userAgreementLink.textContent = t('user_agreement');
    if (agreementText) agreementText.innerHTML = isEn
      ? `I have read and agree to <a href="/static/agreement.html" target="_blank" id="user-agreement-link" style="color:#4a90e2;">${t('user_agreement')}</a> and <a href="/static/privacy.html" target="_blank" id="privacy-policy-link" style="color:#4a90e2;">${t('privacy_policy')}</a>`
      : `${t('main.read_agree')} <a href="/static/agreement.html" target="_blank" id="user-agreement-link" style="color:#4a90e2;">${t('user_agreement')}</a> ${t('main.and')} <a href="/static/privacy.html" target="_blank" id="privacy-policy-link" style="color:#4a90e2;">${t('privacy_policy')}</a>`;
  }

  // ========== 底部导航 ==========
  document.querySelectorAll('.nav-btn').forEach(btn => {
    const view = btn.dataset.view;
    if (view === 'messages') btn.textContent = t('nav_messages');
    else if (view === 'contacts') btn.textContent = t('nav_contacts');
    else if (view === 'discover') btn.textContent = t('nav_discover');
    else if (view === 'me') btn.textContent = t('nav_me');
  });

  // ========== 顶部标题 ==========
  const activeView = document.querySelector('.nav-btn.active')?.dataset.view;
  if (activeView) {
    const titles = {
      messages: t('nav_messages'),
      contacts: t('nav_contacts'),
      discover: t('nav_discover'),
      me: t('nav_me')
    };
    const topTitle = document.getElementById('top-title');
    if (topTitle) topTitle.textContent = titles[activeView] || 'SASES';
  }
}

function initLoginUI() {
  const loginBtn = document.getElementById('login-btn');
  const usernameInput = document.getElementById('login-username');
  const passwordInput = document.getElementById('login-password');
  const agreeCheckbox = document.getElementById('agree-checkbox');
  const langButtons = document.querySelectorAll('.lang-btn');

  if (!loginBtn || !usernameInput || !passwordInput || !agreeCheckbox) return;

  function showLoginForm(name) {
    document.querySelectorAll('.login-form').forEach(el => el.classList.remove('active'));
    const target = document.getElementById('form-' + name);
    if (target) target.classList.add('active');
  }

  const goRegister = document.getElementById('go-register');
  if (goRegister) goRegister.addEventListener('click', (e) => { e.preventDefault(); showLoginForm('register'); });

  const goForgot = document.getElementById('forgot-password');
  if (goForgot) goForgot.addEventListener('click', (e) => { e.preventDefault(); showLoginForm('reset'); });

  const regBack = document.getElementById('reg-back');
  if (regBack) regBack.addEventListener('click', (e) => { e.preventDefault(); showLoginForm('login'); });

  const resetBack = document.getElementById('reset-back');
  if (resetBack) resetBack.addEventListener('click', (e) => { e.preventDefault(); showLoginForm('login'); });

  const regSubmit = document.getElementById('reg-submit');
  if (regSubmit) regSubmit.addEventListener('click', async () => {
    const u = document.getElementById('reg-username').value.trim();
    const p = document.getElementById('reg-password').value;
    const p2 = document.getElementById('reg-password2').value;
    const em = document.getElementById('reg-email').value.trim();
    if (!u || !p) { alert(t('main.user_pwd_required')); return; }
    if (p !== p2) { alert(t('main.pwd_mismatch')); return; }
    try {
      const res = await fetch('/auth/register', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({ username: u, password: p, email: em || null }) });
      const data = await res.json();
      if (!res.ok) { const msg = data.error || data.message || (Array.isArray(data.detail) ? data.detail[0]?.msg : data.detail) || t('main.register_failed'); alert(msg); return; }
      localStorage.setItem('sases_token', data.access_token);
      localStorage.setItem('sases_username', data.username);
      localStorage.setItem('sases_user_id', data.user_id);
      localStorage.setItem('sases_sas_id', data.sases_id || '');
      window.location.reload();
    } catch (err) { alert(t('main.network_error') + ': ' + err.message); }
  });

  const resetSubmit = document.getElementById('reset-submit');
  if (resetSubmit) resetSubmit.addEventListener('click', async () => {
    const u = document.getElementById('reset-username').value.trim();
    const em = document.getElementById('reset-email').value.trim();
    const p = document.getElementById('reset-password').value;
    if (!u || !em || !p) { alert(t('main.all_fields_required')); return; }
    try {
      const res = await fetch('/auth/reset-password', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({ username: u, email: em, new_password: p }) });
      const data = await res.json();
      if (!res.ok) { const msg = data.error || data.message || (Array.isArray(data.detail) ? data.detail[0]?.msg : data.detail) || t('main.reset_failed'); alert(msg); return; }
      alert(data.message || t('main.pwd_reset_ok'));
      showLoginForm('login');
    } catch (err) { alert(t('main.network_error') + ': ' + err.message); }
  });

  langButtons.forEach(btn => {
    btn.addEventListener('click', () => {
      const lang = btn.dataset.lang;
      if (lang === getLang()) return;
      // 切换语言前先保存用户已输入的内容，避免刷新/重绘丢失
      const draft = {
        username: usernameInput.value,
        password: passwordInput.value,
        agree: agreeCheckbox.checked,
        activeForm: (document.querySelector('.login-form.active') || {}).id || 'form-login'
      };
      setLang(lang);
      applyLanguage();
      langButtons.forEach(b => b.classList.toggle('active', b.dataset.lang === lang));
      // 回填用户输入
      usernameInput.value = draft.username;
      passwordInput.value = draft.password;
      agreeCheckbox.checked = draft.agree;
      const form = document.getElementById(draft.activeForm);
      if (form) {
        document.querySelectorAll('.login-form').forEach(el => el.classList.remove('active'));
        form.classList.add('active');
      }
    });
  });

  loginBtn.addEventListener('click', async () => {
    if (!agreeCheckbox.checked) {
      alert(t('main.agree_required'));
      return;
    }
    const username = usernameInput.value.trim();
    const password = passwordInput.value;
    if (!username || !password) {
      alert(t('main.login_required'));
      return;
    }
    try {
      await login(username, password);
      enterMainApp();
    } catch (e) {
      alert(t('main.login_failed') + ': ' + e.message);
    }
  });

  passwordInput.addEventListener('keypress', (e) => {
    if (e.key === 'Enter') loginBtn.click();
  });
}

function checkAuthState() {
  if (isLoggedIn()) {
    enterMainApp();
  } else {
    showLogin();
  }
}

function showLogin() {
  document.getElementById('view-login').style.display = 'flex';
  document.getElementById('main-app').style.display = 'none';
}

function enterMainApp() {
  document.getElementById('view-login').style.display = 'none';
  document.getElementById('main-app').style.display = 'flex';
  const savedView = (() => { try { return localStorage.getItem('sases_active_view'); } catch (e) { return ''; } })();
  const allowedViews = ['messages', 'contacts', 'discover', 'me'];
  let _savedChat = null, _savedSub = null;
  try { _savedChat = localStorage.getItem('sases_active_chat'); } catch (e) {}
  try { _savedSub = localStorage.getItem('sases_active_subpage'); } catch (e) {}
  activateMainView(allowedViews.includes(savedView) ? savedView : 'messages');
  if (_savedSub) {
    try { localStorage.setItem('sases_active_subpage', _savedSub); } catch (e) {}
    if (restoreLastSubpage()) {
      // subpage restored on top of the active main view
    } else if (_savedChat) {
      try { localStorage.setItem('sases_active_chat', _savedChat); } catch (e) {}
      restoreActiveChat();
    }
  } else if (_savedChat) {
    try { localStorage.setItem('sases_active_chat', _savedChat); } catch (e) {}
    restoreActiveChat();
  }
  import('./ws_client.js').then(m => m.connectUserWs()).catch(() => {});
}

window.activateMainView = function activateMainView(viewName) {
  const allowedViews = ['messages', 'contacts', 'discover', 'me'];
  if (allowedViews.includes(viewName)) {
    try { localStorage.setItem('sases_active_view', viewName); } catch (e) {}
  }
  closeChatWindow();
  window.__currentReturnAction = null;
  closeSubpage();

  document.querySelectorAll('.nav-btn').forEach(btn => btn.classList.toggle('active', btn.dataset.view === viewName));
  document.querySelectorAll('.view').forEach(v => v.classList.remove('active'));
  const target = document.getElementById(`view-${viewName}`);
  if (target) target.classList.add('active');

  const titles = {
    messages: t('nav_messages'),
    contacts: t('nav_contacts'),
    discover: t('nav_discover'),
    link: '节点',
    me: t('nav_me')
  };
  const topTitle = document.getElementById('top-title');
  if (topTitle) topTitle.textContent = titles[viewName] || 'SASES';

  const topLeft = document.getElementById('top-left');
  if (topLeft) {
    topLeft.style.display = viewName === 'messages' ? 'flex' : 'none';
  }

  const topActions = document.getElementById('top-actions');
  if (topActions) {
    topActions.style.display = viewName !== 'me' ? 'flex' : 'none';
  }

  if (viewName === 'messages') initMessages();
  if (viewName === 'contacts') initContacts();
  if (viewName === 'discover') initDiscover();
  if (viewName === 'me') initMe();
}

function initBottomNav() {
  const nav = document.querySelector('.bottom-nav');
  if (!nav) return;
  nav.addEventListener('click', (e) => {
    const btn = e.target.closest('.nav-btn');
    if (!btn) return;
    activateMainView(btn.dataset.view);
  });
}

function initTopActions() {
  const searchBtn = document.getElementById('top-search-btn');
  const plusBtn = document.getElementById('top-plus-btn');
  if (searchBtn) searchBtn.addEventListener('click', openGlobalSearch);
  if (plusBtn) plusBtn.addEventListener('click', showPlusMenu);

}


// ====== 节点选择：本地桌面与公网分开处理 ======
async function checkNodeSpeedAndRedirect() {
    const hostname = window.location.hostname;
    const isLocal = hostname === '127.0.0.1' || hostname === 'localhost';

    // Desktop/local: stay on the local node.
    if (isLocal) {
        console.log("[Node Selector] 本地环境，使用本地节点");
        return;
    }

    // Public web: never redirect to loopback.  Stay on the current origin
    // unless a deployment explicitly provides public nodes.
    const publicNodes = Array.isArray(window.SASES_PUBLIC_NODES) ? window.SASES_PUBLIC_NODES : [];
    if (!publicNodes.length) {
        console.log("[Node Selector] 公网模式，保持当前域名");
        return;
    }

    const currentHost = window.location.host;
    let fastestNode = publicNodes.find(n => n.host === currentHost) || publicNodes[0];
    let minTime = 9999;
    for (const node of publicNodes) {
        const start = performance.now();
        try {
            const controller = new AbortController();
            const timeoutId = setTimeout(() => controller.abort(), 2000);
            await fetch(`${node.protocol}//${node.host}/static/favicon.svg?t=${Date.now()}`, {
                mode: 'no-cors',
                signal: controller.signal
            });
            clearTimeout(timeoutId);
            const time = performance.now() - start;
            if (time < minTime) {
                minTime = time;
                fastestNode = node;
            }
        } catch (e) {}
    }
    if (fastestNode.host !== currentHost) {
        window.location.href = `${fastestNode.protocol}//${fastestNode.host}/static/index.html${window.location.hash}`;
    }
}
setTimeout(checkNodeSpeedAndRedirect, 1500);
// ==============================

// ==================== 手机 H5 设备命令消费（只读） ====================
// 仅 Android 且存在 window.SASESNative 只读桥时启用：
//   - 轮询 /devices/commands?target_device=mobile&status=pending
//   - claim 后只支持 mobile.get_state / mobile.get_ui
//   - 其它命令一律回写明确错误，不执行任何动作
// 非 Android / 无 SASESNative 环境不注册、不轮询、不领取、不伪造结果。
const _MOBILE_CMD_TARGET = 'mobile';
const _MOBILE_CMD_POLL_MS = 5000;
const _MOBILE_CMD_SUPPORTED = ['agent.task', 'mobile.state', 'mobile.snapshot', 'mobile.tap_node', 'mobile.set_text', 'mobile.get_state', 'mobile.get_ui', 'mobile.screenshot', 'mobile.tap', 'mobile.input_text', 'mobile.key', 'mobile.launch_app', 'mobile.scroll', 'mobile.long_press', 'mobile.swipe'];

function _mobileCmdToken() {
  try {
    return (localStorage.getItem('sases_token') || sessionStorage.getItem('sases_token')) || '';
  } catch (e) { return ''; }
}

function _mobileCmdIsAndroid() {
  try {
    if (window.Capacitor && typeof window.Capacitor.getPlatform === 'function'
        && window.Capacitor.getPlatform() === 'android') return true;
    return /Android/i.test(navigator.userAgent || '');
  } catch (e) { return false; }
}

function _mobileCmdBridge() {
  try {
    const b = window.SASESNative;
    if (b && typeof b.getAccessibilityStatus === 'function') return b;
  } catch (e) {}
  return null;
}

function _mobileCmdControllerAllowed(item) {
  try {
    const raw = localStorage.getItem('sases_controller_allowlist');
    if (raw === null) return true;
    const list = JSON.parse(raw);
    if (!Array.isArray(list)) return true;
    const id = String(item && item.controller_id || '');
    return !!id && list.map(String).indexOf(id) >= 0;
  } catch (e) {
    return true;
  }
}

function _mobileCmdParse(raw) {
  if (raw == null) return null;
  if (typeof raw === 'object') return raw;
  try {
    const v = JSON.parse(String(raw));
    return (v && typeof v === 'object') ? v : null;
  } catch (e) { return null; }
}

function _mobileCmdParseContent(content) {
  const raw = String(content == null ? '' : content).trim();
  if (!raw) return { ok: false, error: 'empty command content' };
  if (raw[0] === '{') {
    const obj = _mobileCmdParse(raw);
    if (obj) return { ok: true, cmd: obj };
  }
  return { ok: true, cmd: { action: raw } };
}

function _mobileCmdAction(cmd) {
  if (!cmd || typeof cmd !== 'object') return '';
  const a = cmd.action || cmd.type || cmd.command || cmd.name || '';
  return String(a || '').trim();
}

function _mobileCmdArgs(cmd) {
  const out = {};
  if (!cmd || typeof cmd !== 'object') return out;
  Object.keys(cmd).forEach((key) => {
    if (key !== 'action' && key !== 'args' && key !== 'arguments') out[key] = cmd[key];
  });
  const nested = cmd.args || cmd.arguments;
  if (nested && typeof nested === 'object') Object.assign(out, nested);
  return out;
}

function _mobileCmdExec(bridge, action, cmd) {
  if (action === 'mobile.get_state' || action === 'mobile.state') {
    let data = null;
    try { data = _mobileCmdParse(bridge.getAccessibilityStatus()); } catch (e) { data = null; }
    if (!data) return { ok: false, error: 'getAccessibilityStatus failed' };
    return { ok: true, data };
  }
  if (action === 'mobile.get_ui' || action === 'mobile.snapshot') {
    if (typeof bridge.getReadOnlyUiSnapshot !== 'function') {
      return { ok: false, error: 'getReadOnlyUiSnapshot unavailable' };
    }
    let data = null;
    try { data = _mobileCmdParse(bridge.getReadOnlyUiSnapshot()); } catch (e) { data = null; }
    if (!data) return { ok: false, error: 'getReadOnlyUiSnapshot failed' };
    return { ok: true, data };
  }
  if (action === 'mobile.screenshot') {
    if (typeof bridge.captureScreenshotBase64 !== 'function') {
      return { ok: false, error: 'captureScreenshotBase64 unavailable' };
    }
    let data = null;
    try { data = _mobileCmdParse(bridge.captureScreenshotBase64()); } catch (e) { data = null; }
    if (!data) return { ok: false, error: 'captureScreenshotBase64 failed' };
    if (!data.ok) return { ok: false, error: data.error || 'screenshot not authorized' };
    return { ok: true, data: data };
  }
  if (action === 'mobile.tap' || action === 'mobile.tap_node') {
    if (typeof bridge.tapNode !== 'function') {
      return { ok: false, error: 'tapNode unavailable' };
    }
    const args = _mobileCmdArgs(cmd);
    const viewId = String(args.view_id || args.viewId || '');
    const text = String(args.text || '');
    const description = String(args.content_description || args.contentDescription || '');
    if (!viewId && !text && !description) {
      return { ok: false, error: 'view_id / text / content_description required' };
    }
    let data = null;
    try { data = _mobileCmdParse(bridge.tapNode(viewId, text, description)); } catch (e) { data = null; }
    if (!data) return { ok: false, error: 'tapNode failed' };
    return { ok: !!data.ok, data };
  }
  if (action === 'mobile.input_text' || action === 'mobile.set_text') {
    if (typeof bridge.setTextNode !== 'function') {
      return { ok: false, error: 'setTextNode unavailable' };
    }
    const args = _mobileCmdArgs(cmd);
    const viewId = String(args.view_id || args.viewId || '');
    const text = String(args.text || '');
    const description = String(args.content_description || args.contentDescription || '');
    const value = String(args.value || '');
    if (!viewId && !text && !description) {
      return { ok: false, error: 'view_id / text / content_description required' };
    }
    let data = null;
    try { data = _mobileCmdParse(bridge.setTextNode(viewId, text, description, value)); } catch (e) { data = null; }
    if (!data) return { ok: false, error: 'setTextNode failed' };
    return { ok: !!data.ok, data };
  }
  if (action === 'mobile.key') {
    if (typeof bridge.keyAction !== 'function') {
      return { ok: false, error: 'keyAction unavailable' };
    }
    const args = _mobileCmdArgs(cmd);
    const key = String(args.key || '');
    if (key !== 'back' && key !== 'home' && key !== 'recents') {
      return { ok: false, error: 'key must be back/home/recents' };
    }
    let data = null;
    try { data = _mobileCmdParse(bridge.keyAction(key)); } catch (e) { data = null; }
    if (!data) return { ok: false, error: 'keyAction failed' };
    return { ok: !!data.ok, data };
  }
  if (action === 'mobile.launch_app') {
    if (typeof bridge.launchApp !== 'function') {
      return { ok: false, error: 'launchApp unavailable' };
    }
    const args = _mobileCmdArgs(cmd);
    const pkg = String(args.package || args.package_name || '');
    if (!pkg) return { ok: false, error: 'package required' };
    let data = null;
    try { data = _mobileCmdParse(bridge.launchApp(pkg)); } catch (e) { data = null; }
    if (!data) return { ok: false, error: 'launchApp failed' };
    return { ok: !!data.ok, data };
  }
  if (action === 'mobile.scroll') {
    if (typeof bridge.scrollNode !== 'function') {
      return { ok: false, error: 'scrollNode unavailable' };
    }
    const args = _mobileCmdArgs(cmd);
    const viewId = String(args.view_id || args.viewId || '');
    const text = String(args.text || '');
    const description = String(args.content_description || args.contentDescription || '');
    const direction = String(args.direction || '');
    if (!viewId && !text && !description) {
      return { ok: false, error: 'view_id / text / content_description required' };
    }
    if (direction !== 'forward' && direction !== 'backward') {
      return { ok: false, error: 'direction must be forward/backward' };
    }
    let data = null;
    try { data = _mobileCmdParse(bridge.scrollNode(viewId, text, description, direction)); } catch (e) { data = null; }
    if (!data) return { ok: false, error: 'scrollNode failed' };
    return { ok: !!data.ok, data };
  }
  if (action === 'mobile.long_press') {
    if (typeof bridge.longPressNode !== 'function') {
      return { ok: false, error: 'longPressNode unavailable' };
    }
    const args = _mobileCmdArgs(cmd);
    const viewId = String(args.view_id || args.viewId || '');
    const text = String(args.text || '');
    const description = String(args.content_description || args.contentDescription || '');
    if (!viewId && !text && !description) {
      return { ok: false, error: 'view_id / text / content_description required' };
    }
    let data = null;
    try { data = _mobileCmdParse(bridge.longPressNode(viewId, text, description)); } catch (e) { data = null; }
    if (!data) return { ok: false, error: 'longPressNode failed' };
    return { ok: !!data.ok, data };
  }
  if (action === 'mobile.swipe') {
    if (typeof bridge.swipe !== 'function') {
      return { ok: false, error: 'swipe unavailable' };
    }
    const args = _mobileCmdArgs(cmd);
    const x1 = parseInt(args.x1, 10), y1 = parseInt(args.y1, 10);
    const x2 = parseInt(args.x2, 10), y2 = parseInt(args.y2, 10);
    const duration = Math.max(100, Math.min(parseInt(args.duration || 450, 10) || 450, 3000));
    if (!Number.isFinite(x1) || !Number.isFinite(y1) || !Number.isFinite(x2) || !Number.isFinite(y2)) {
      return { ok: false, error: 'x1/y1/x2/y2 required' };
    }
    let data = null;
    try { data = _mobileCmdParse(bridge.swipe(x1, y1, x2, y2, duration)); } catch (e) { data = null; }
    if (!data) return { ok: false, error: 'swipe failed' };
    return { ok: !!data.ok, data };
  }
  return { ok: false, error: 'unsupported command: ' + (action || '(empty)') };
}

async function _mobileCmdPostResult(tok, id, status, result) {
  try {
    await fetch('/devices/commands/' + encodeURIComponent(id) + '/result', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'Authorization': 'Bearer ' + tok },
      body: JSON.stringify({ status: status, result: JSON.stringify(result) })
    });
  } catch (e) {}
}

async function _mobileCmdHandle(tok, bridge, item) {
  const id = item && item.id;
  if (id == null) return;
  const parsed = _mobileCmdParseContent(item.content);
  if (!parsed.ok) {
    await _mobileCmdPostResult(tok, id, 'error', { ok: false, error: parsed.error });
    return;
  }
  const action = _mobileCmdAction(parsed.cmd);
  if (action === 'agent.task') {
    const text = String((parsed.cmd && (parsed.cmd.text || parsed.cmd.prompt)) || '').trim();
    if (!text) {
      await _mobileCmdPostResult(tok, id, 'error', { ok: false, error: 'agent.task text required' });
      return;
    }
    try {
      const r = await fetch('/messages/send', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'Authorization': 'Bearer ' + tok },
        body: JSON.stringify({ content: text })
      });
      const data = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(data.detail || data.error || ('HTTP ' + r.status));
      const reply = String(data.assistant_reply || data.response || data.markdown || '').trim();
      if (!reply) throw new Error(data.error_code || data.error || 'agent returned empty reply');
      await _mobileCmdPostResult(tok, id, 'done', { ok: true, action: action, reply: reply });
    } catch (e) {
      await _mobileCmdPostResult(tok, id, 'error', { ok: false, action: action, error: String(e.message || e) });
    }
    return;
  }
  if (_MOBILE_CMD_SUPPORTED.indexOf(action) === -1) {
    await _mobileCmdPostResult(tok, id, 'error', {
      ok: false, error: 'unsupported command: ' + (action || '(empty)'),
      supported: _MOBILE_CMD_SUPPORTED.slice()
    });
    return;
  }
  const out = _mobileCmdExec(bridge, action, parsed.cmd);
  if (out.ok) {
    await _mobileCmdPostResult(tok, id, 'done', { ok: true, action: action, data: out.data });
  } else {
    const nativeData = (out && out.data) || {};
    const err = (out && out.error) || nativeData.error || nativeData.error_code || 'command failed';
    await _mobileCmdPostResult(tok, id, 'error', {
      ok: false,
      action: action,
      error: err,
      error_code: nativeData.error_code || '',
      data: nativeData
    });
  }
}

async function _mobileCmdPollOnce() {
  const tok = _mobileCmdToken();
  if (!tok) return;
  const bridge = _mobileCmdBridge();
  if (!_mobileCmdIsAndroid() || !bridge) return;
  let list = [];
  try {
    const r = await fetch('/devices/commands?target_device=' + _MOBILE_CMD_TARGET + '&status=pending', {
      headers: { 'Authorization': 'Bearer ' + tok }
    });
    if (!r.ok) return;
    const d = await r.json();
    list = Array.isArray(d && d.commands) ? d.commands : [];
  } catch (e) { return; }
  for (const item of list) {
    if (!item || item.id == null) continue;
    if (!_mobileCmdControllerAllowed(item)) continue;
    let claimed = false;
    try {
      const cr = await fetch('/devices/commands/' + encodeURIComponent(item.id) + '/claim?device_id=' + _MOBILE_CMD_TARGET, {
        method: 'POST',
        headers: { 'Authorization': 'Bearer ' + tok }
      });
      if (cr.ok) {
        const cd = await cr.json();
        claimed = !!(cd && cd.ok);
      }
    } catch (e) { claimed = false; }
    if (!claimed) continue;
    await _mobileCmdHandle(tok, bridge, item);
  }
}

function _startMobileCommandConsumer() {
  if (!_mobileCmdIsAndroid() || !_mobileCmdBridge()) return false;
  if (window.__sasesMobileCmdTimer) return true;
  window.__sasesMobileCmdTimer = setInterval(() => {
    _mobileCmdPollOnce().catch(() => {});
  }, _MOBILE_CMD_POLL_MS);
  _mobileCmdPollOnce().catch(() => {});
  return true;
}

window.__sasesMobileCmd = {
  pollOnce: _mobileCmdPollOnce,
  start: _startMobileCommandConsumer,
  isAndroid: _mobileCmdIsAndroid,
  hasBridge: () => !!_mobileCmdBridge()
};

async function _ensureDeviceIdentity() {
  try {
    const tok = (localStorage.getItem('sases_token') || sessionStorage.getItem('sases_token')) || sessionStorage.getItem('sases_token');
    if (!tok) return;
    const headers = { 'Authorization': 'Bearer ' + tok };
    const _isMobile = ((window.Capacitor && window.Capacitor.getPlatform && window.Capacitor.getPlatform() === 'android')
      || /Android|iPhone|iPad|Mobile/i.test(navigator.userAgent || ''));
    let ident = { node_id: _isMobile ? 'mobile' : 'desktop', display_name: _isMobile ? '我的手机' : '我的电脑' };
    const ir = await fetch('/devices/identity', { headers });
    if (ir.ok) ident = await ir.json();
    const _deviceId = _isMobile ? 'mobile' : 'desktop';
    await fetch('/devices/register', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...headers },
      body: JSON.stringify({ device_id: _deviceId, name: _isMobile ? '我的手机' : (ident.display_name || '我的电脑'), device_type: _deviceId === 'mobile' ? 'mobile' : 'desktop' })
    });
    if (!window.__sasesDeviceHeartbeat) {
      window.__sasesDeviceHeartbeat = setInterval(() => {
        fetch('/devices/heartbeat', {method:'POST', headers:{'Content-Type':'application/json', ...headers}, body:JSON.stringify({device_id:_deviceId})}).catch(()=>{});
      }, 60000);
    }
  } catch (e) {}
}
window.ensureDeviceIdentity = _ensureDeviceIdentity;

