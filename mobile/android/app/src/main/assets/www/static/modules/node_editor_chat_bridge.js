/* SASES node editor chat bridge (classic script, no build step).
 *
 * Loaded AFTER the node editor inline script. Dynamically imports the ES
 * module ChatView and mounts a host on #chatBody, then routes
 * chatAdd()/loadChat() message rendering through ChatView.appendMessage().
 *
 * Scope: message rendering, draft quote/attachment chips, delegated send,
 * and the retry button itself (ChatView.attachRetry). The retry callback still
 * belongs to the node editor's retryLastIntent; there is no /messages/stream or
 * queue dock re-fetch in this host. The actual transport is still the node
 * editor intent handler, not ChatView's main-page lifecycle.
 */
(function () {
  'use strict';

  var MODULE_URL = '/static/modules/chat_view.js';
  var state = {
    enabled: false,
    ready: false,
    installed: false,
    view: null,
    host: null,
    origChatAdd: null,
    origLoadChat: null,
    origRenderQuote: null,
    origRenderAttachBar: null,
    origSendClick: null,
    sendButton: null,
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

  function normalizeArray(value) {
    if (Array.isArray(value)) return value;
    if (typeof value === 'string' && value.trim()) {
      try {
        var parsed = JSON.parse(value);
        return Array.isArray(parsed) ? parsed : [];
      } catch (e) {
        return [];
      }
    }
    return [];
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
    if (!hostReady()) return null;
    var body = getBody();
    if (!body) return;
    var refs = normalizeArray(quote);
    var atts = normalizeArray(attachments);
    var row = state.view.appendMessage(role, text, {
      references: refs,
      attachments: atts,
      onQuote: makeOnQuote(text),
    });
    scrollToBottom();
    updateCount();
    updateUnread(role);
    persistIfNeeded(role, text, atts, refs, persist);
    return row;
  }

  // ---- wrapped/owned loadChat ----
  function _loadBridgeChat() {
    var ctx = window.SASESNodeEditorChatContext;
    if (!ctx || typeof ctx.getGraph !== 'function' || typeof ctx.api !== 'function') {
      return Promise.resolve();
    }
    var graph = ctx.getGraph();
    if (!graph) return Promise.resolve();
    var request;
    if (graph.conversation_id) {
      request = ctx.api('GET', '/messages/conversations/' + graph.conversation_id + '/messages?limit=100')
        .then(function (r) {
          return (r.messages || []).map(function (m) {
            return {
              role: m.sender === 'user' ? 'user' : 'assistant',
              content: m.content || '',
              attachments: m.attachments || [],
              references: m.references || [],
            };
          });
        });
    } else {
      request = ctx.api('GET', '/node-graphs/' + graph.graph_uid + '/chat')
        .then(function (r) {
          return (r.messages || []).map(function (m) {
            return {
              role: m.role, content: m.content,
              attachments: m.attachments || [], references: m.references || [],
            };
          });
        });
    }
    return request.then(function (rows) {
      rows.forEach(function (m) {
        var refs = (m.references || []).map(function (q) {
          return {
            id: q.id, title: q.title, kind: q.type === 'text' ? 'text' : '',
            type: q.type, config: q.config, result: q.result,
          };
        });
        bridgedChatAdd(m.role, m.content, m.attachments || [], refs, false);
      });
      scrollToBottom();
      updateCount();
    }).catch(function () {});
  }

  function bridgedLoadChat() {
    if (!hostReady()) return Promise.resolve();
    // Clear host message list BEFORE loading so stale graph/conversation
    // messages cannot linger.
    clearHostMessages();
    var self = this;
    var args = arguments;
    if (typeof state.origLoadChat === 'function') {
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
    return _loadBridgeChat().then(function () { scrollToBottom(); updateCount(); });
  }

  async function bridgedSendClick() {
    if (!hostReady() || typeof state.origSendClick !== 'function') return undefined;
    var cmd = document.getElementById('cmd');
    var text = cmd ? String(cmd.value || '').trim() : '';
    // Keep ChatView draft state in sync with the node editor's arrays at the
    // moment of send. The original intent handler remains the transport owner.
    if (state.view && typeof state.view.setDraftReferences === 'function') {
      state.view.setDraftReferences(getChatRefs() || []);
    }
    if (state.view && typeof state.view.setDraftAttachments === 'function') {
      state.view.setDraftAttachments(getChatAttachments() || []);
    }
    return state.view.sendDraft(text);
  }

  function bridgedRenderQuote() {
    if (!hostReady()) return;
    var refs = getChatRefs() || [];
    state.view.setDraftReferences(refs);
    setQuoteBarsVisibility(refs);
  }

  function bridgedRenderAttachBar() {
    if (!hostReady()) return;
    var atts = getChatAttachments() || [];
    state.view.setDraftAttachments(atts);
  }

  function installWrappers() {
    if (state.installed) return;
    state.installed = true;
    state.origChatAdd = typeof window.chatAdd === 'function' ? window.chatAdd : null;
    state.origLoadChat = typeof window.loadChat === 'function' ? window.loadChat : null;
    state.origRenderQuote = typeof window.renderQuote === 'function' ? window.renderQuote : null;
    state.origRenderAttachBar = typeof window.renderAttachBar === 'function' ? window.renderAttachBar : null;
    window.chatAdd = bridgedChatAdd;
    window.loadChat = bridgedLoadChat;
    if (state.origRenderQuote) window.renderQuote = bridgedRenderQuote;
    if (state.origRenderAttachBar) window.renderAttachBar = bridgedRenderAttachBar;
    var sendButton = document.getElementById('send');
    if (sendButton && typeof sendButton.onclick === 'function') {
      state.sendButton = sendButton;
      state.origSendClick = sendButton.onclick;
      sendButton.onclick = bridgedSendClick;
    }
  }

  function uninstallWrappers() {
    if (state.origChatAdd) window.chatAdd = state.origChatAdd;
    else { try { delete window.chatAdd; } catch (e) { window.chatAdd = undefined; } }
    if (state.origLoadChat) window.loadChat = state.origLoadChat;
    else { try { delete window.loadChat; } catch (e) { window.loadChat = undefined; } }
    if (state.origRenderQuote) window.renderQuote = state.origRenderQuote;
    if (state.origRenderAttachBar) window.renderAttachBar = state.origRenderAttachBar;
    if (state.sendButton && state.origSendClick) state.sendButton.onclick = state.origSendClick;
  }

  function init() {
    if (state.enabled || state.loading) return state.loading;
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
          capabilities: { streaming: false, attachments: true, references: true, retry: true },
          send: function (env) {
            // The node editor's existing intent handler remains the transport
            // owner; ChatView owns the composer draft and invokes this bridge.
            var cmd = document.getElementById('cmd');
            if (cmd) cmd.value = String((env && env.content) || '');
            setChatRefs((env && env.references) || []);
            setChatAttachments((env && env.attachments) || []);
            if (typeof state.origSendClick === 'function') {
              return state.origSendClick.call(document.getElementById('send'));
            }
            return null;
          },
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

  function attachRetry(row, callback) {
    if (!hostReady()) return false;
    try {
      return !!state.view.attachRetry(row, callback);
    } catch (e) {
      return false;
    }
  }

  window.SASESNodeEditorChatBridge = {
    init: init,
    attachRetry: attachRetry,
    ready: function () {
      if (state.ready) return Promise.resolve(true);
      var p = state.loading || init();
      return Promise.resolve(p).then(function () { return !!state.ready; });
    },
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
