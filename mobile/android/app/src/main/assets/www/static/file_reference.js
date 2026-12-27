/* SASES shared @file reference completion.
 * Selects a workspace path and inserts @path / @"path with spaces" as plain text.
 * The shared helper intentionally never reads or injects file contents.
 */
(function () {
  'use strict';
  if (window.SasesFileReference) return;

  var STYLE_ID = 'sases-file-ref-style';
  function injectStyle() {
    if (document.getElementById(STYLE_ID)) return;
    var style = document.createElement('style');
    style.id = STYLE_ID;
    style.textContent = [
      '.sases-file-ref-menu{position:fixed;z-index:2147483000;box-sizing:border-box;width:min(420px,calc(100vw - 16px));max-height:280px;overflow:auto;-webkit-overflow-scrolling:touch;background:#fff;color:#182033;border:1px solid rgba(24,32,51,.14);border-radius:12px;box-shadow:0 12px 34px rgba(0,0,0,.22);padding:4px;font:13px/1.35 system-ui,-apple-system,Segoe UI,sans-serif}',
      '.sases-file-ref-menu[hidden]{display:none!important}',
      '.sases-file-ref-item{display:flex;align-items:center;gap:9px;width:100%;box-sizing:border-box;border:0;border-radius:8px;background:transparent;color:inherit;text-align:left;padding:9px 10px;cursor:pointer;font:inherit}',
      '.sases-file-ref-item:hover,.sases-file-ref-item.active{background:#eaf3ff}',
      '.sases-file-ref-icon{flex:0 0 20px;text-align:center;font-size:16px}',
      '.sases-file-ref-main{flex:1;min-width:0;display:flex;flex-direction:column;gap:1px}',
      '.sases-file-ref-title{font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}',
      '.sases-file-ref-path{color:#7a8699;font-size:11px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}',
      '.sases-file-ref-upload{border-top:1px solid #edf0f5;margin-top:3px;padding-top:8px}',
      '.sases-file-ref-empty{color:#7a8699;padding:9px 10px;font-size:12px}',
      '.sases-file-ref-chip-bar{display:flex;flex-wrap:wrap;gap:6px;padding:6px 12px;background:transparent}',
      '.sases-file-ref-chip{display:inline-flex;align-items:center;gap:6px;max-width:100%;box-sizing:border-box;background:#eef6ff;color:#23507f;border:1px solid #c9dff5;border-radius:999px;padding:4px 8px;font-size:12px}',
      '.sases-file-ref-chip-name{max-width:190px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}',
      '.sases-file-ref-chip-x{border:0;background:transparent;color:inherit;font:inherit;cursor:pointer;padding:0 2px;line-height:1}'
    ].join('\n');
    (document.head || document.documentElement).appendChild(style);
  }

  function token() {
    try {
      return localStorage.getItem('sases_token') || sessionStorage.getItem('sases_token') || '';
    } catch (e) {
      return '';
    }
  }

  function activeAtToken(line, cursorCol) {
    var before = String(line || '').slice(0, Math.max(0, Number(cursorCol) || 0));
    var quoted = /(?:^|\s)(@"([^"]*))$/u.exec(before);
    if (quoted && quoted[1] !== undefined && quoted[2] !== undefined) {
      return { start: before.length - quoted[1].length, end: before.length, prefix: quoted[1], query: quoted[2], quoted: true };
    }
    var plain = /(?:^|\s)(@([^\s]*))$/u.exec(before);
    if (!plain || plain[1] === undefined || plain[2] === undefined) return null;
    return { start: before.length - plain[1].length, end: before.length, prefix: plain[1], query: plain[2], quoted: false };
  }

  function formatMention(ref, preserveQuote) {
    var raw = String((ref && ref.path) || '');
    if (!raw) return null;
    var path = ref.kind === 'directory' ? raw.replace(/\/+$/, '') + '/' : raw;
    if (/[\u0000-\u001f]/.test(path) || path.indexOf('"') >= 0) return null;
    var quoted = !!preserveQuote || /\s/.test(path);
    if (!quoted) return '@' + path;
    if (ref.kind === 'directory') return '@"' + path;
    return '@"' + path + '"';
  }

  function resolveToken(input, captured) {
    var live = activeAtToken(input.value, input.selectionStart);
    if (live && captured && live.start === captured.start) return live;
    return captured || live;
  }

  function escapeText(value) {
    return String(value == null ? '' : value);
  }

  function attach(options) {
    var input = options && options.input;
    if (!input || input.__sasesFileReferenceBound) return null;
    input.__sasesFileReferenceBound = true;
    injectStyle();

    var menu = document.createElement('div');
    menu.className = 'sases-file-ref-menu';
    menu.hidden = true;
    menu.setAttribute('role', 'listbox');
    menu.setAttribute('aria-label', '文件引用');
    document.body.appendChild(menu);

    var state = {
      open: false,
      token: null,
      items: [],
      rows: [],
      active: -1,
      seq: 0,
      loading: false,
      error: '',
      ignoreUntil: 0,
      timer: null,
      uploadInProgress: false
    };

    function currentToken() {
      return activeAtToken(input.value, input.selectionStart);
    }

    function close() {
      state.open = false;
      state.active = -1;
      state.seq++;
      if (state.timer) {
        clearTimeout(state.timer);
        state.timer = null;
      }
      menu.hidden = true;
    }

    function position() {
      if (!state.open) return;
      var rect = input.getBoundingClientRect();
      var width = Math.min(420, Math.max(240, window.innerWidth - 16));
      menu.style.width = width + 'px';
      var left = Math.max(8, Math.min(rect.left, window.innerWidth - width - 8));
      menu.style.left = left + 'px';
      menu.style.top = Math.max(8, rect.bottom + 4) + 'px';
      var mr = menu.getBoundingClientRect();
      if (mr.bottom > window.innerHeight - 8) {
        menu.style.top = Math.max(8, rect.top - mr.height - 4) + 'px';
      }
    }

    function uploadRows() {
      return state.rows;
    }

    function render() {
      menu.hidden = false;
      menu.innerHTML = '';
      state.rows = state.items.map(function (item) {
        return { kind: item.kind || 'file', path: item.path, title: item.title || item.name || item.path, name: item.name };
      });
      if (!state.items.length && state.token && state.token.query) {
        var empty = document.createElement('div');
        empty.className = 'sases-file-ref-empty';
        empty.textContent = state.loading ? '正在查找…' : (state.error || '没有匹配的工作区文件，可以上传文件');
        menu.appendChild(empty);
      }
      state.rows.forEach(function (row, index) {
        var btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'sases-file-ref-item' + (state.active === index ? ' active' : '');
        btn.dataset.index = String(index);
        btn.setAttribute('role', 'option');
        btn.setAttribute('aria-selected', state.active === index ? 'true' : 'false');
        var icon = document.createElement('span');
        icon.className = 'sases-file-ref-icon';
        icon.textContent = row.kind === 'directory' ? '📁' : '📄';
        var main = document.createElement('span');
        main.className = 'sases-file-ref-main';
        var title = document.createElement('span');
        title.className = 'sases-file-ref-title';
        title.textContent = row.kind === 'directory' ? row.title + '/' : row.title;
        var path = document.createElement('span');
        path.className = 'sases-file-ref-path';
        path.textContent = row.path;
        main.appendChild(title);
        main.appendChild(path);
        btn.appendChild(icon);
        btn.appendChild(main);
        btn.addEventListener('click', function (ev) {
          ev.preventDefault();
          pickRow(index);
        });
        menu.appendChild(btn);
      });
      var upload = document.createElement('button');
      upload.type = 'button';
      upload.className = 'sases-file-ref-item sases-file-ref-upload';
      upload.textContent = state.uploadInProgress ? '正在上传…' : '📎 上传文件并引用（手机/桌面均可）';
      upload.disabled = !!state.uploadInProgress;
      upload.addEventListener('click', function (ev) {
        ev.preventDefault();
        startUpload();
      });
      menu.appendChild(upload);
      if (state.items.length && state.loading) {
        var loading = document.createElement('div');
        loading.className = 'sases-file-ref-empty';
        loading.textContent = '正在刷新…';
        menu.appendChild(loading);
      }
      position();
    }

    function insert(ref, captureToken) {
      var mention = formatMention(ref, captureToken && captureToken.quoted);
      if (!mention) {
        if (options && typeof options.onError === 'function') options.onError('该路径无法安全插入');
        return false;
      }
      var tokenAtCursor = resolveToken(input, captureToken);
      if (!tokenAtCursor) return false;
      try {
        input.focus();
        input.setRangeText(mention, tokenAtCursor.start, tokenAtCursor.end, 'end');
      } catch (e) {
        return false;
      }
      state.ignoreUntil = Date.now() + 140;
      if (ref.kind === 'directory') {
        state.ignoreUntil = 0;
        close();
        try { input.dispatchEvent(new Event('input', { bubbles: true })); } catch (e) {}
        if (options && typeof options.onSelect === 'function') options.onSelect(ref);
        setTimeout(function () { state.ignoreUntil = 0; fetchNow(); }, 30);
      } else {
        close();
        try { input.dispatchEvent(new Event('input', { bubbles: true })); } catch (e) {}
        if (options && typeof options.onSelect === 'function') options.onSelect(ref);
      }
      return true;
    }

    function pickRow(index) {
      if (index < 0 || index >= state.rows.length) return;
      var row = state.rows[index];
      var captureToken = state.token;
      insert({ path: row.path, kind: row.kind, title: row.title, name: row.name }, captureToken);
    }

    function fetchNow() {
      var live = currentToken();
      if (!live) { close(); return; }
      state.token = live;
      state.loading = true;
      var seq = ++state.seq;
      var url = '/files/mentions?limit=20&q=' + encodeURIComponent(live.query || '');
      fetch(url, { headers: { 'Authorization': 'Bearer ' + token() } })
        .then(function (res) {
          if (res.status === 401) throw new Error('请重新登录后使用 @ 文件引用');
          if (!res.ok) throw new Error('文件候选加载失败 (' + res.status + ')');
          return res.json();
        })
        .then(function (data) {
          if (seq !== state.seq) return;
          state.items = Array.isArray(data.items) ? data.items : [];
          state.error = '';
          state.loading = false;
          state.open = true;
          if (state.active >= state.items.length) state.active = -1;
          render();
        })
        .catch(function (err) {
          if (seq !== state.seq) return;
          state.items = [];
          state.loading = false;
          state.error = err && err.message ? err.message : '文件候选加载失败';
          state.open = true;
          render();
        });
    }

    function scheduleFetch() {
      if (Date.now() < state.ignoreUntil) { close(); return; }
      var live = currentToken();
      if (!live) { close(); return; }
      state.open = true;
      if (state.timer) clearTimeout(state.timer);
      state.timer = setTimeout(function () { state.timer = null; fetchNow(); }, 120);
    }

    function uploadFile(file, captureToken) {
      if (!file) { state.uploadInProgress = false; render(); return; }
      state.uploadInProgress = true;
      state.open = true;
      render();
      var reader = new FileReader();
      reader.onload = function () {
        var b64 = String(reader.result || '').split(',')[1] || '';
        fetch('/upload/file', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'Authorization': 'Bearer ' + token() },
          body: JSON.stringify({ original_name: file.name || 'file', base64_data: b64 })
        })
          .then(function (res) {
            return res.json().then(function (data) {
              if (!res.ok || data.error) throw new Error((data && data.error) || ('上传失败 (' + res.status + ')'));
              return data;
            });
          })
          .then(function (data) {
            state.uploadInProgress = false;
            var path = String(data.url || '').replace(/^\/+/, '');
            if (!path) throw new Error('上传未返回文件路径');
            var ref = { path: path, kind: 'file', title: data.original_name || file.name || path, name: data.original_name || file.name || path, file_id: data.file_id || '' };
            state.items = [];
            state.rows = [];
            close();
            insert(ref, captureToken);
          })
          .catch(function (err) {
            state.uploadInProgress = false;
            state.error = err && err.message ? err.message : '上传失败';
            state.open = true;
            if (typeof options.onError === 'function') options.onError(state.error);
            render();
          });
      };
      reader.onerror = function () {
        state.uploadInProgress = false;
        state.error = '读取本地文件失败';
        if (typeof options.onError === 'function') options.onError(state.error);
        render();
      };
      reader.readAsDataURL(file);
    }

    function startUpload() {
      if (state.uploadInProgress) return;
      var captureToken = state.token || currentToken();
      var picker = document.createElement('input');
      picker.type = 'file';
      picker.style.display = 'none';
      picker.onchange = function () {
        var file = picker.files && picker.files[0];
        try { picker.remove(); } catch (e) {}
        if (file) uploadFile(file, captureToken);
      };
      document.body.appendChild(picker);
      picker.click();
    }

    function pickActive() {
      if (state.active >= 0 && state.active < state.rows.length) {
        pickRow(state.active);
        return true;
      }
      return false;
    }

    input.addEventListener('input', scheduleFetch);
    input.addEventListener('keyup', function (ev) {
      if (!state.open) scheduleFetch();
    });
    input.addEventListener('keydown', function (ev) {
      if (!state.open) return;
      if (ev.key === 'ArrowDown' || ev.key === 'ArrowUp') {
        ev.preventDefault();
        ev.stopImmediatePropagation();
        var count = state.rows.length;
        if (!count) return;
        state.active = (state.active < 0 ? (ev.key === 'ArrowDown' ? 0 : count - 1) : (state.active + (ev.key === 'ArrowDown' ? 1 : -1) + count) % count);
        render();
      } else if (ev.key === 'Enter' || ev.key === 'Tab') {
        if (state.active < 0 && state.rows.length) state.active = 0;
        if (state.active >= 0) {
          ev.preventDefault();
          ev.stopImmediatePropagation();
          pickActive();
        } else if (state.loading) {
          ev.preventDefault();
          ev.stopImmediatePropagation();
        }
      } else if (ev.key === 'Escape') {
        ev.preventDefault();
        ev.stopImmediatePropagation();
        close();
      }
    }, true);

    document.addEventListener('pointerdown', function (ev) {
      if (!state.open) return;
      if (ev.target === input || menu.contains(ev.target)) return;
      close();
    }, true);
    window.addEventListener('resize', position);
    window.addEventListener('scroll', function () { if (state.open) position(); }, true);

    return { close: close, open: function () { scheduleFetch(); } };
  }

  window.SasesFileReference = {
    attach: attach,
    activeAtToken: activeAtToken,
    formatMention: formatMention
  };
})();
