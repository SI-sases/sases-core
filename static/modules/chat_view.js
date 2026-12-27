// ChatView owns the conversation lifecycle and its QueueDock.
// Phase 5: also supports a "host" mode for classic script pages (node editor)
// that provide their own DOM container + send callback/transport. Host mode
// never touches /messages/stream and never re-fetches the queue dock.
import { chatSessionStore } from './chat_session_store.js';
import { refreshQueue } from './queue_dock.js';

function _el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = String(text);
  return e;
}

function _renderRow(role, content, opts) {
  opts = opts || {};
  const shared = (typeof window !== 'undefined' && window.SasesChatMessage) || null;
  if (shared && typeof shared.render === 'function') {
    return shared.render(role, content, opts);
  }
  // Fallback minimal row (only if shared renderer is not loaded yet).
  const row = _el('div', 'message-row ' + (role || 'assistant'));
  row.appendChild(_el('div', 'message-avatar', role === 'user' ? '我' : 'AI'));
  const bubble = _el('div', 'message');
  bubble.appendChild(_el('div', 'message-text', content));
  row.appendChild(bubble);
  return row;
}

export class ChatView {
  constructor(root = document) {
    this.root = root;
    this.unsubscribe = null;
    this.cid = null;
    this.host = null;
  }

  async mount(cid) {
    this.cid = cid ? parseInt(cid, 10) : null;
    chatSessionStore.setConversation(this.cid);
    await refreshQueue(this.cid);
    this.unsubscribe = chatSessionStore.subscribe(() => {
      const box = this.root.getElementById('queue-dock');
      if (box && chatSessionStore.active) {
        box.dataset.turn = chatSessionStore.active.turnId || '';
        box.dataset.status = chatSessionStore.active.status || 'idle';
      }
    });
  }

  unmount() {
    if (this.unsubscribe) this.unsubscribe();
    this.unsubscribe = null;
    this.cid = null;
    if (this.host) this.unmountHost();
  }

  // ---- Phase 5: host mode (classic script pages, e.g. node editor) ----
  // options: {
  //   container: HTMLElement,          // message list container
  //   send: (envelope) => Promise,     // OPTIONAL send callback / transport.send
  //   capabilities: { streaming:false, attachments, references, retry },
  //   onQuoteClick: (ref) => void,     // optional: jump to referenced node
  //   onUnreadChange: (n) => void,     // optional: unread badge
  //   onCountChange: (n) => void,      // optional: message count badge
  //   quoteBar: HTMLElement,           // optional: draft quote chip host
  //   attachBar: HTMLElement,          // optional: draft attachment chip host
  //   scrollEl: HTMLElement            // optional: scroll container (defaults to container)
  // }
  mountHost(options) {
    options = options || {};
    const container = options.container;
    if (!container) throw new Error('ChatView.mountHost: container is required');
    // Phase 5 slice: `send` is optional. Display-only hosts (node editor
    // message list + draft chips) may mount without migrating transport;
    // sendDraft() then becomes a no-op returning null.
    const sendFn = typeof options.send === 'function' ? options.send : null;
    const caps = Object.assign(
      { streaming: false, attachments: true, references: true, retry: false },
      options.capabilities || {}
    );
    // Hard constraint: host mode never streams.
    caps.streaming = false;

    this.host = {
      container,
      scrollEl: options.scrollEl || container,
      send: sendFn,
      capabilities: caps,
      onQuoteClick: options.onQuoteClick || null,
      onUnreadChange: options.onUnreadChange || null,
      onCountChange: options.onCountChange || null,
      quoteBar: options.quoteBar || null,
      attachBar: options.attachBar || null,
      // Optional hooks so a classic-script host can keep its own arrays in
      // sync when a chip's × button removes an item.
      onReferencesChange: options.onReferencesChange || null,
      onAttachmentsChange: options.onAttachmentsChange || null,
      messages: [],
      draft: { text: '', references: [], attachments: [] },
      unread: 0,
      count: 0,
      sending: false,
      lastEnvelope: null,
    };
    this._renderCount();
    this._renderQuoteBar();
    this._renderAttachBar();
    return this.host;
  }

  unmountHost() {
    this.host = null;
  }

  getHost() {
    return this.host;
  }

  // Append a message row (role, content, opts: {references, attachments, onQuote}).
  appendMessage(role, content, opts) {
    const h = this.host;
    if (!h) return null;
    opts = opts || {};
    const row = _renderRow(role, content, {
      references: opts.references || [],
      attachments: opts.attachments || [],
      onQuote: opts.onQuote,
      onClick: opts.onClick,
      title: opts.title,
    });
    h.container.appendChild(row);
    h.messages.push({ role, content, opts });
    h.count = h.messages.length;
    this._renderCount();
    this._scrollToBottom();
    if (role === 'assistant' && opts.markUnread !== false) {
      h.unread += 1;
      this._renderUnread();
    }
    return row;
  }

  // Replace the whole message list (e.g. restoring persisted history).
  setMessages(list) {
    const h = this.host;
    if (!h) return;
    h.container.innerHTML = '';
    h.messages = [];
    h.count = 0;
    h.unread = 0;
    (Array.isArray(list) ? list : []).forEach((m) => {
      if (!m) return;
      this.appendMessage(m.role || 'assistant', m.content || '', {
        references: m.references || [],
        attachments: m.attachments || [],
        markUnread: false,
      });
    });
    this._renderUnread();
    this._renderCount();
  }

  // ---- draft state: references / attachments ----
  setDraftReferences(refs) {
    const h = this.host;
    if (!h) return;
    h.draft.references = Array.isArray(refs) ? refs.slice() : [];
    this._renderQuoteBar();
  }

  addDraftReference(ref) {
    const h = this.host;
    if (!h || !ref) return;
    h.draft.references.push(ref);
    this._renderQuoteBar();
  }

  clearDraftReferences() {
    const h = this.host;
    if (!h) return;
    h.draft.references = [];
    this._renderQuoteBar();
  }

  setDraftAttachments(atts) {
    const h = this.host;
    if (!h) return;
    h.draft.attachments = Array.isArray(atts) ? atts.slice() : [];
    this._renderAttachBar();
  }

  addDraftAttachment(att) {
    const h = this.host;
    if (!h || !att) return;
    h.draft.attachments.push(att);
    this._renderAttachBar();
  }

  clearDraftAttachments() {
    const h = this.host;
    if (!h) return;
    h.draft.attachments = [];
    this._renderAttachBar();
  }

  clearDraft() {
    const h = this.host;
    if (!h) return;
    h.draft = { text: '', references: [], attachments: [] };
    this._renderQuoteBar();
    this._renderAttachBar();
  }

  // Send current draft through the host-provided send callback.
  // Display-only hosts (no send callback) get a no-op null result.
  async sendDraft(text) {
    const h = this.host;
    if (!h || h.sending) return null;
    if (typeof h.send !== 'function') return null;
    const content = String(text != null ? text : h.draft.text || '').trim();
    const refs = h.draft.references.slice();
    const atts = h.draft.attachments.slice();
    if (!content && !atts.length) return null;
    const envelope = { role: 'user', content, references: refs, attachments: atts };
    h.sending = true;
    h.lastEnvelope = envelope;
    try {
      const result = await h.send(envelope);
      // Clear draft state after a successful send.
      this.clearDraft();
      return result;
    } finally {
      h.sending = false;
    }
  }

  // ---- internal renderers ----
  _renderQuoteBar() {
    const h = this.host;
    if (!h || !h.quoteBar) return;
    const bar = h.quoteBar;
    bar.innerHTML = '';
    h.draft.references.forEach((ref, idx) => {
      const chip = _el('span', 'quote-chip', ref.title || ref.name || ref.id || '引用');
      chip.title = ref.title || ref.id || '';
      const x = _el('button', 'quote-chip-x', '×');
      x.type = 'button';
      x.onclick = (ev) => {
        ev.stopPropagation();
        h.draft.references.splice(idx, 1);
        this._renderQuoteBar();
        if (typeof h.onReferencesChange === 'function') {
          h.onReferencesChange(h.draft.references.slice());
        }
      };
      chip.appendChild(x);
      if (typeof h.onQuoteClick === 'function') {
        chip.onclick = () => h.onQuoteClick(ref);
      }
      bar.appendChild(chip);
    });
  }

  _renderAttachBar() {
    const h = this.host;
    if (!h || !h.attachBar) return;
    const bar = h.attachBar;
    bar.innerHTML = '';
    h.draft.attachments.forEach((att, idx) => {
      const chip = _el('span', 'attach-chip');
      const src = att.dataUrl || att.url || '';
      const type = String(att.type || '').toLowerCase();
      if (type.indexOf('image/') === 0 && src) {
        const im = document.createElement('img');
        im.src = src;
        im.alt = att.name || '附件';
        chip.appendChild(im);
      } else {
        chip.appendChild(_el('span', 'attach-chip-name', att.name || '附件'));
      }
      const x = _el('button', 'attach-chip-x', '×');
      x.type = 'button';
      x.onclick = (ev) => {
        ev.stopPropagation();
        h.draft.attachments.splice(idx, 1);
        this._renderAttachBar();
        if (typeof h.onAttachmentsChange === 'function') {
          h.onAttachmentsChange(h.draft.attachments.slice());
        }
      };
      chip.appendChild(x);
      bar.appendChild(chip);
    });
  }

  _renderUnread() {
    const h = this.host;
    if (!h) return;
    if (typeof h.onUnreadChange === 'function') h.onUnreadChange(h.unread);
  }

  _renderCount() {
    const h = this.host;
    if (!h) return;
    if (typeof h.onCountChange === 'function') h.onCountChange(h.count);
  }

  _scrollToBottom() {
    const h = this.host;
    if (!h || !h.scrollEl) return;
    try {
      h.scrollEl.scrollTop = h.scrollEl.scrollHeight;
    } catch (e) {}
  }

  markRead() {
    const h = this.host;
    if (!h) return;
    h.unread = 0;
    this._renderUnread();
  }
}
