/* SASES node editor chat bridge (classic script, no build step).
 *
 * Loaded AFTER the node editor inline script. Dynamically imports the ES
 * module ChatView and mounts a display-only host on #chatBody, then routes
 * chatAdd()/loadChat() message rendering through ChatView.appendMessage().
 *
 * Scope: message list rendering only. No send/retry/ops migration, no draft
 * input rendering, no /messages/stream, no queue dock re-fetch.
 */
(function () {
  'use strict';

  var MODULE_URL = '/static/modules/chat_view.js';
  var state = {
    enabled: false,
    ready: false,
    view: null,
    host: null,
    origChatAdd: null,
    origLoadChat: null,
    origRenderQuote: null,
    origRenderAttachBar: null,
    loading: null,
  };

  function getBody() {
    return document.getElementById('chatBody');
  }

  function getPanel() {
    return document.getElementById('chatPanel');
  }

  function getChatRefs() {
    // chatRefs is a top-level `let` in the inline script (not on window).
    try {
      if (typeof chatRefs !== 'undefined') return chatRefs;
    } catch (e) {}
    return null;
  }

  function getChatAttachments() {
    try {
      if (typeof chatAttachments !== 'undefined') return chatAttachments;
    } catch (e) {}
    return [];
  }

  function setChatRefs(refs) {
    try {
      if (typeof chatRefs !== 'undefined') chatRefs = Array.isArray(refs) ? refs.slice() : [];
    } catch (e) {}
  }

  function setChatAttachments(atts) {
    try {
      if (typeof chatAttachments !== 'undefined') chatAttachments = Array.isArray(atts) ? atts.slice() : [];
    } catch (e) {}
  }

  function setQuoteBarsVisibility(refs) {
    var ids = ['quoteBar', 'chatQuoteBar'];
    ids.forEach(function (id) {
      var bar = document.getElementById(id);
      if (!bar) return;
      var empty = !refs || !refs.length;
      bar.hidden = empty;
      if (empty) bar.classList.remove('show');
      else bar.classList.add('show');
    });
  }

  function getChatUnread() {
    try {
      if (typeof chatUnread !== 'undefined') return chatUnread;
    } catch (e) {}
    return 0;
  }

  function setChatUnread(n) {
    try {
      if (typeof chatUnread !== 'undefined') chatUnread = n;
    } catch (e) {}
  }

  function renderQuoteIfAny() {
    try {
      if (typeof window.renderQuote === 'function') window.renderQuote();
    } catch (e) {}
  }

  function focusCmd() {
    var cmd = document.getElementById('cmd');
    if (cmd && typeof cmd.focus === 'function') cmd.focus();
  }

  function makeOnQuote(text) {
    return function () {
      var refs = getChatRefs();
      if (refs && typeof refs.push === 'function') {
        refs.push({ id: 'msg', kind: 'text', title: String(text || '').slice(0, 300) });
      }
      renderQuoteIfAny();
      focusCmd();
    };
  }

  function updateCount() {
    var body = getBody();
    var c = document.getElementById('chatCount');
    if (c && body) c.textContent = String(body.children.length);
  }

  function updateUnread(role) {
    if (role === 'system') return;
    var panel = getPanel();
    if (panel && panel.hidden) {
      var n = getChatUnread() + 1;
      setChatUnread(n);
      var u = document.getElementById('chatUnread');
      if (u) u.textContent = String(n);
      var t = document.getElementById('chatToggle');
      if (t && t.classList) t.classList.add('has-unread');
    }
  }

  function scrollToBottom() {
    var body = getBody();
    if (body) body.scrollTop = body.scrollHeight;
  }

  function persistIfNeeded(role, text, attachments, quote, persist) {
    if (persist === false) return;
    if (role !== 'user' && role !== 'assistant') return;
    try {
      if (typeof persistChat === 'function') {
        persistChat(role, text, attachments, quote);
      }
    } catch (e) {}
  }

  function hostReady() {
    return !!(state.ready && state.view && state.host && typeof state.view.appendMessage === 'function');
  }

  function clearHostMessages() {
    if (!hostReady()) return;
    var h = state.host;
    if (h.container) h.container.innerHTML = '';
    h.messages = [];
    h.count = 0;
    h.unread = 0;
    if (typeof state.view._renderCount === 'function') state.view._renderCount();
    if (typeof state.view._renderUnread === 'function') state.view._renderUnread();
  }

  // ---- wrapped chatAdd ----
  function bridgedChatAdd(role, text, attachments, quote, persist) {
    if (!hostReady()) {
      return state.origChatAdd.apply(this, arguments);
    }
    var body = getBody();
    if (!body) return;
    var refs = Array.isArray(quote) ? quote : (quote ? [quote] : []);
    var row = state.view.appendMessage(role, text, {
      references: refs,
      attachments: attachments || [],
      onQuote: makeOnQuote(text),
    });
    scrollToBottom();
    updateCount();
    updateUnread(role);
    persistIfNeeded(role, text, attachments, quote, persist);
    return row;
  }

  // ---- wrapped loadChat ----
  function bridgedLoadChat() {
    if (!hostReady()) {
      return state.origLoadChat.apply(this, arguments);
    }
    // Clear host message list BEFORE the original loadChat runs so stale
    // graph/conversation messages cannot linger.
    clearHostMessages();
    var self = this;
    var args = arguments;
    var p;
    try {
      p = state.origLoadChat.apply(self, args);
    } catch (e) {
      return Promise.reject(e);
    }
    if (p && typeof p.then === 'function') {
      return p.then(function (res) {
        scrollToBottom();
        updateCount();
        return res;
      });
    }
    scrollToBottom();
    updateCount();
    return p;
  }

  function bridgedRenderQuote() {
    if (!hostReady()) {
      return state.origRenderQuote ? state.origRenderQuote.apply(this, arguments) : undefined;
    }
    var refs = getChatRefs() || [];
    state.view.setDraftReferences(refs);
    setQuoteBarsVisibility(refs);
  }

  function bridgedRenderAttachBar() {
    if (!hostReady()) {
      return state.origRenderAttachBar ? state.origRenderAttachBar.apply(this, arguments) : undefined;
    }
    var atts = getChatAttachments() || [];
    state.view.setDraftAttachments(atts);
  }

  function installWrappers() {
    if (state.origChatAdd) return;
    if (typeof window.chatAdd !== 'function' || typeof window.loadChat !== 'function') return;
    state.origChatAdd = window.chatAdd;
    state.origLoadChat = window.loadChat;
    state.origRenderQuote = typeof window.renderQuote === 'function' ? window.renderQuote : null;
    state.origRenderAttachBar = typeof window.renderAttachBar === 'function' ? window.renderAttachBar : null;
    window.chatAdd = bridgedChatAdd;
    window.loadChat = bridgedLoadChat;
    if (state.origRenderQuote) window.renderQuote = bridgedRenderQuote;
    if (state.origRenderAttachBar) window.renderAttachBar = bridgedRenderAttachBar;
  }

  function uninstallWrappers() {
    if (state.origChatAdd) window.chatAdd = state.origChatAdd;
    if (state.origLoadChat) window.loadChat = state.origLoadChat;
    if (state.origRenderQuote) window.renderQuote = state.origRenderQuote;
    if (state.origRenderAttachBar) window.renderAttachBar = state.origRenderAttachBar;
  }

  function init() {
    if (state.enabled || state.loading) return state.loading;
    if (window.__NODE_EDITOR_CHATVIEW__ === false) return Promise.resolve(false);
    if (typeof window.chatAdd !== 'function' || typeof window.loadChat !== 'function') {
      return Promise.resolve(false);
    }
    var container = getBody();
    if (!container) return Promise.resolve(false);

    state.loading = import(MODULE_URL)
      .then(function (mod) {
        var ChatView = mod && (mod.ChatView || (mod.default && mod.default.ChatView));
        if (typeof ChatView !== 'function') return false;
        if (!document.getElementById('sases-node-chatbridge-style')) {
          var style = document.createElement('style');
          style.id = 'sases-node-chatbridge-style';
          style.textContent = '.quote-bar .quote-bar-clear{background:transparent;border:0;color:#8fa3c8;cursor:pointer;font-size:11px;flex:0 0 auto}';
          document.head.appendChild(style);
        }
        var view = new ChatView(document);
        var quoteBars = [document.getElementById('quoteBar'), document.getElementById('chatQuoteBar')].filter(Boolean);
        var attachBars = [document.getElementById('attachBar')].filter(Boolean);
        var host = view.mountHost({
          container: container,
          scrollEl: container,
          capabilities: { streaming: false, attachments: true, references: true, retry: false },
          quoteBars: quoteBars,
          attachBars: attachBars,
          onReferencesChange: function (refs) {
            setChatRefs(refs);
          },
          onAttachmentsChange: function (atts) {
            setChatAttachments(atts);
          },
          onQuoteClick: function (ref) {
            // display-only: quote click handled per-row via onQuote
            if (typeof window.SASESNodeEditorQuoteJump === 'function') {
              try { window.SASESNodeEditorQuoteJump(ref); } catch (e) {}
            }
          },
        });
        state.view = view;
        state.host = host || view.getHost();
        state.ready = true;
        state.enabled = true;
        installWrappers();
        return true;
      })
      .catch(function () {
        state.ready = false;
        state.enabled = false;
        return false;
      });

    return state.loading;
  }

  window.SASESNodeEditorChatBridge = {
    init: init,
    isEnabled: function () { return state.enabled; },
    isReady: function () { return hostReady(); },
    getView: function () { return state.view; },
    getHost: function () { return state.host; },
    clearMessages: clearHostMessages,
    uninstall: function () {
      uninstallWrappers();
      state.enabled = false;
      state.ready = false;
    },
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function () { init(); });
  } else {
    init();
  }
})();
