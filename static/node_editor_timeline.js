/* SASES node editor timeline panel (B2)
 * Classic script, loaded after all original scripts.
 * Provides keyframe tracks for node x/y/z params + preview playback.
 */
(function () {
  'use strict';
  if (window.__sasesTimelineUI) return;
  window.__sasesTimelineUI = true;

  var PROPS = ['x', 'y', 'z'];
  var EASINGS = ['linear', 'step', 'easeIn', 'easeOut', 'easeInOut'];
  var DEFAULT_FPS = 30;
  var DEFAULT_DURATION = 10;

  // ---------- state ----------
  var panel = null;
  var open = false;
  var currentTrackId = null;
  var playing = false;
  var rafId = null;
  var playStartTs = 0;
  var playStartTime = 0;
  var baselines = null; // {nodeId: {x,y,z}}
  var playTime = 0;
  var ui = {}; // cached element refs
  var lastSliderSync = 0;

  // ---------- helpers ----------
  function getGraph() {
    try {
      return typeof graph !== 'undefined' ? graph : null;
    } catch (e) {
      return null;
    }
  }

  function getSelectedId() {
    try {
      return typeof selectedId !== 'undefined' ? selectedId : null;
    } catch (e) {
      return null;
    }
  }

  function getTimeline() {
    var g = getGraph();
    if (!g || !g.graph) return null;
    var tl = g.graph.timeline;
    if (!tl || typeof tl !== 'object') return null;
    if (!Array.isArray(tl.tracks)) tl.tracks = [];
    return tl;
  }

  function ensureTimeline() {
    var g = getGraph();
    if (!g) return null;
    if (!g.graph) g.graph = {};
    var tl = g.graph.timeline;
    if (!tl || typeof tl !== 'object') {
      tl = { fps: DEFAULT_FPS, duration: DEFAULT_DURATION, loop: false, tracks: [] };
      g.graph.timeline = tl;
    }
    if (!Array.isArray(tl.tracks)) tl.tracks = [];
    if (typeof tl.fps !== 'number' || !isFinite(tl.fps)) tl.fps = DEFAULT_FPS;
    if (typeof tl.duration !== 'number' || !isFinite(tl.duration)) tl.duration = DEFAULT_DURATION;
    if (typeof tl.loop !== 'boolean') tl.loop = !!tl.loop;
    return tl;
  }

  function findNode(id) {
    var g = getGraph();
    if (!g || !g.graph || !Array.isArray(g.graph.nodes) || !id) return null;
    for (var i = 0; i < g.graph.nodes.length; i++) {
      if (g.graph.nodes[i] && g.graph.nodes[i].id === id) return g.graph.nodes[i];
    }
    return null;
  }

  function findTrack(tl, id) {
    if (!tl || !Array.isArray(tl.tracks) || !id) return null;
    for (var i = 0; i < tl.tracks.length; i++) {
      if (tl.tracks[i] && tl.tracks[i].id === id) return tl.tracks[i];
    }
    return null;
  }

  function genId(prefix) {
    return prefix + '_' + Date.now().toString(36) + '_' + Math.random().toString(36).slice(2, 7);
  }

  function num(v, fallback) {
    var n = Number(v);
    return isFinite(n) ? n : fallback;
  }

  function clamp(v, lo, hi) {
    return v < lo ? lo : v > hi ? hi : v;
  }

  function safeSay(msg) {
    try {
      if (typeof say === 'function') say(msg);
    } catch (e) {}
  }

  function safeToast(msg, type) {
    try {
      if (typeof toast === 'function') toast(msg, type || 'info');
    } catch (e) {}
  }

  function safePushHistory() {
    try {
      if (typeof pushHistory === 'function') pushHistory();
    } catch (e) {}
  }

  function safeRender() {
    try {
      if (typeof render === 'function') render();
    } catch (e) {}
  }

  function safePersist() {
    try {
      if (typeof persist === 'function') {
        var p = persist();
        if (p && typeof p.then === 'function') return p;
      }
    } catch (e) {}
    return Promise.resolve();
  }

  function commit() {
    // pushHistory must be called BEFORE mutation by callers.
    return Promise.resolve(safePersist()).then(function () {
      safeRender();
    });
  }

  // ---------- interpolation ----------
  function ease(t, easing) {
    switch (easing) {
      case 'step':
        return 0;
      case 'easeIn':
        return t * t;
      case 'easeOut':
        return 1 - (1 - t) * (1 - t);
      case 'easeInOut':
        return t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;
      case 'linear':
      default:
        return t;
    }
  }

  function sortedKeyframes(track) {
    var kfs = (track && Array.isArray(track.keyframes)) ? track.keyframes.slice() : [];
    kfs.sort(function (a, b) { return num(a.time, 0) - num(b.time, 0); });
    return kfs;
  }

  function sampleTrack(track, time) {
    var kfs = sortedKeyframes(track);
    if (!kfs.length) return undefined;
    if (time <= num(kfs[0].time, 0)) return kfs[0].value;
    var last = kfs[kfs.length - 1];
    if (time >= num(last.time, 0)) return last.value;
    for (var i = 0; i < kfs.length - 1; i++) {
      var a = kfs[i], b = kfs[i + 1];
      var ta = num(a.time, 0), tb = num(b.time, 0);
      if (time >= ta && time <= tb) {
        if (tb === ta) return b.value;
        var t = (time - ta) / (tb - ta);
        var e = ease(t, a.easing || 'linear');
        var va = Number(a.value), vb = Number(b.value);
        if (!isFinite(va)) va = 0;
        if (!isFinite(vb)) vb = 0;
        return va + (vb - va) * e;
      }
    }
    return last.value;
  }

  // ---------- playback ----------
  function captureBaselines() {
    var g = getGraph();
    var base = {};
    if (g && g.graph && Array.isArray(g.graph.nodes)) {
      g.graph.nodes.forEach(function (n) {
        if (!n || !n.id) return;
        base[n.id] = { x: num(n.x, 0), y: num(n.y, 0), z: num(n.z, 0) };
      });
    }
    return base;
  }

  function applyAtTime(time) {
    var tl = getTimeline();
    if (!tl || !baselines) return;
    var g = getGraph();
    if (!g || !g.graph || !Array.isArray(g.graph.nodes)) return;
    // reset to baseline first for nodes that have tracks
    var touched = {};
    tl.tracks.forEach(function (tr) {
      if (!tr || PROPS.indexOf(tr.property) === -1) return;
      var node = findNode(tr.node_id);
      if (!node) return;
      if (!touched[node.id]) {
        var b = baselines[node.id];
        if (b) { node.x = b.x; node.y = b.y; node.z = b.z; }
        touched[node.id] = true;
      }
      var v = sampleTrack(tr, time);
      if (v !== undefined && isFinite(Number(v))) {
        node[tr.property] = Number(v);
      }
    });
    safeRender();
    syncTimeUI(time);
  }

  function syncTimeUI(time) {
    if (!ui.timeLabel) return;
    ui.timeLabel.textContent = time.toFixed(2) + 's';
    if (ui.slider && document.activeElement !== ui.slider) {
      ui.slider.value = String(time);
    }
  }

  function tick(ts) {
    if (!playing) return;
    var tl = getTimeline();
    if (!tl) { stopPlayback(); return; }
    var dur = num(tl.duration, DEFAULT_DURATION);
    if (dur <= 0) dur = 0.001;
    var elapsed = (ts - playStartTs) / 1000;
    var t = playStartTime + elapsed;
    if (t >= dur) {
      if (tl.loop) {
        t = t % dur;
        playStartTs = ts;
        playStartTime = t;
      } else {
        t = dur;
        playTime = t;
        applyAtTime(t);
        stopPlayback();
        return;
      }
    }
    playTime = t;
    applyAtTime(t);
    rafId = window.requestAnimationFrame(tick);
  }

  function startPlayback() {
    var tl = getTimeline();
    if (!tl || !tl.tracks.length) {
      safeToast('没有轨道，无法播放', 'warn');
      return;
    }
    var hasKf = tl.tracks.some(function (tr) {
      return PROPS.indexOf(tr.property) !== -1 && Array.isArray(tr.keyframes) && tr.keyframes.length > 0;
    });
    if (!hasKf) {
      safeToast('没有关键帧，无法播放', 'warn');
      return;
    }
    if (playing) return;
    if (!baselines) baselines = captureBaselines();
    playing = true;
    var dur = num(tl.duration, DEFAULT_DURATION);
    if (playTime >= dur) playTime = 0;
    playStartTs = performance.now();
    playStartTime = playTime;
    updatePlayButton();
    rafId = window.requestAnimationFrame(tick);
  }

  function stopPlayback() {
    if (rafId != null) {
      window.cancelAnimationFrame(rafId);
      rafId = null;
    }
    var wasPlaying = playing;
    playing = false;
    if (baselines) {
      var g = getGraph();
      if (g && g.graph && Array.isArray(g.graph.nodes)) {
        g.graph.nodes.forEach(function (n) {
          if (!n || !n.id) return;
          var b = baselines[n.id];
          if (b) { n.x = b.x; n.y = b.y; n.z = b.z; }
        });
      }
      baselines = null;
      safeRender();
    }
    updatePlayButton();
    if (wasPlaying) refreshPanel();
  }

  function pausePlayback() {
    if (!playing) return;
    if (rafId != null) {
      window.cancelAnimationFrame(rafId);
      rafId = null;
    }
    playing = false;
    updatePlayButton();
    refreshPanel();
  }

  function updatePlayButton() {
    if (ui.playBtn) ui.playBtn.textContent = playing ? '暂停' : '播放';
  }

  // ---------- panel build ----------
  function injectStyles() {
    if (document.getElementById('sases-tl-style')) return;
    var st = document.createElement('style');
    st.id = 'sases-tl-style';
    st.textContent = [
      '#sases-tl-panel{position:fixed;right:16px;bottom:16px;width:380px;max-width:calc(100vw - 24px);max-height:calc(100vh - 32px);overflow:auto;background:#1b1f27;color:#e6e9ef;border:1px solid #333a47;border-radius:10px;box-shadow:0 8px 28px rgba(0,0,0,.45);font:13px/1.45 system-ui,-apple-system,Segoe UI,sans-serif;z-index:9999;padding:12px;}',
      '#sases-tl-panel h3{margin:0 0 8px;font-size:14px;display:flex;align-items:center;justify-content:space-between;}',
      '#sases-tl-panel .tl-row{display:flex;align-items:center;gap:6px;margin:6px 0;flex-wrap:wrap;}',
      '#sases-tl-panel button{background:#2a3140;color:#e6e9ef;border:1px solid #3c4557;border-radius:6px;padding:4px 9px;cursor:pointer;font-size:12px;}',
      '#sases-tl-panel button:hover{background:#343d4f;}',
      '#sases-tl-panel button.tl-primary{background:#2f6fed;border-color:#2f6fed;}',
      '#sases-tl-panel button.tl-danger{background:#7a2b2b;border-color:#9a3a3a;}',
      '#sases-tl-panel input,#sases-tl-panel select{background:#12161d;color:#e6e9ef;border:1px solid #3c4557;border-radius:6px;padding:3px 6px;font-size:12px;}',
      '#sases-tl-panel input[type=number]{width:64px;}',
      '#sases-tl-panel input[type=range]{flex:1;min-width:120px;}',
      '#sases-tl-panel .tl-muted{color:#8b94a7;font-size:12px;}',
      '#sases-tl-panel .tl-track{display:flex;align-items:center;gap:6px;padding:4px 6px;border-radius:6px;cursor:pointer;border:1px solid transparent;}',
      '#sases-tl-panel .tl-track:hover{background:#232a36;}',
      '#sases-tl-panel .tl-track.tl-active{background:#243247;border-color:#2f6fed;}',
      '#sases-tl-panel .tl-kf{display:flex;align-items:center;gap:6px;margin:4px 0;}',
      '#sases-tl-panel .tl-sep{height:1px;background:#2c3340;margin:8px 0;}',
      '#sases-tl-panel .tl-empty{color:#8b94a7;padding:8px 0;}',
      '@media(max-width:600px){#sases-tl-panel{right:8px;left:8px;bottom:8px;width:auto;max-height:70vh;}}'
    ].join('\n');
    document.head.appendChild(st);
  }

  function el(tag, attrs, children) {
    var e = document.createElement(tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (k) {
        if (k === 'text') e.textContent = attrs[k];
        else if (k === 'class') e.className = attrs[k];
        else if (k.indexOf('on') === 0 && typeof attrs[k] === 'function') e.addEventListener(k.slice(2), attrs[k]);
        else if (k === 'style') e.style.cssText = attrs[k];
        else e.setAttribute(k, attrs[k]);
      });
    }
    (children || []).forEach(function (c) {
      if (c == null) return;
      e.appendChild(typeof c === 'string' ? document.createTextNode(c) : c);
    });
    return e;
  }

  function buildPanel() {
    injectStyles();
    panel = el('div', { id: 'sases-tl-panel' });
    panel.style.display = 'none';
    document.body.appendChild(panel);
  }

  function refreshPanel() {
    if (!panel) return;
    if (!open) return;
    // Preserve focus on inputs while editing
    var active = document.activeElement;
    var activeId = active && active.id ? active.id : null;
    var selStart = null, selEnd = null;
    if (activeId && typeof active.selectionStart === 'number') {
      selStart = active.selectionStart;
      selEnd = active.selectionEnd;
    }

    panel.innerHTML = '';
    var tl = getTimeline();
    var selId = getSelectedId();

    // header
    panel.appendChild(el('h3', null, [
      el('span', { text: '时间轴' }),
      el('button', { text: '关闭', onclick: function () { togglePanel(false); } })
    ]));

    // transport
    var timeLabel = el('span', { class: 'tl-muted', text: (playTime || 0).toFixed(2) + 's' });
    ui.timeLabel = timeLabel;
    var playBtn = el('button', { class: 'tl-primary', text: playing ? '暂停' : '播放', onclick: function () {
      if (playing) pausePlayback(); else startPlayback();
    } });
    ui.playBtn = playBtn;
    var stopBtn = el('button', { text: '停止', onclick: function () {
      playTime = 0;
      stopPlayback();
      syncTimeUI(0);
    } });
    var dur = tl ? num(tl.duration, DEFAULT_DURATION) : DEFAULT_DURATION;
    var slider = el('input', { type: 'range', min: '0', max: String(dur), step: '0.01', value: String(playTime || 0) });
    slider.addEventListener('input', function () {
      var t = num(slider.value, 0);
      playTime = t;
      if (playing) {
        // pause to scrub
        pausePlayback();
      }
      if (baselines) {
        applyAtTime(t);
      } else {
        syncTimeUI(t);
      }
    });
    ui.slider = slider;
    panel.appendChild(el('div', { class: 'tl-row' }, [playBtn, stopBtn, timeLabel]));
    panel.appendChild(el('div', { class: 'tl-row' }, [slider]));

    // settings
    var fpsInput = el('input', { type: 'number', min: '0', max: '240', step: '1', value: String(tl ? num(tl.fps, DEFAULT_FPS) : DEFAULT_FPS) });
    var durInput = el('input', { type: 'number', min: '0', max: '3600', step: '0.1', value: String(tl ? num(tl.duration, DEFAULT_DURATION) : DEFAULT_DURATION) });
    var loopInput = el('input', { type: 'checkbox' });
    if (tl && tl.loop) loopInput.checked = true;

    function applySettings() {
      var f = Number(fpsInput.value);
      var d = Number(durInput.value);
      if (!isFinite(f) || f <= 0 || f > 240) { safeToast('fps 需在 (0,240]', 'warn'); return; }
      if (!isFinite(d) || d <= 0 || d > 3600) { safeToast('duration 需在 (0,3600]', 'warn'); return; }
      var _tl = getTimeline();
      if (_tl && Array.isArray(_tl.tracks)) {
        for (var _ti = 0; _ti < _tl.tracks.length; _ti++) {
          var _trk = _tl.tracks[_ti];
          if (!_trk || !Array.isArray(_trk.keyframes)) continue;
          for (var _ki = 0; _ki < _trk.keyframes.length; _ki++) {
            if (num(_trk.keyframes[_ki].time, 0) > d) { safeToast('时长不能短于已有时间轴关键帧', 'warn'); return; }
          }
        }
      }
      stopPlayback();
      safePushHistory();
      var t = ensureTimeline();
      if (!t) return;
      t.fps = f;
      t.duration = d;
      t.loop = !!loopInput.checked;
      commit();
    }
    fpsInput.addEventListener('change', applySettings);
    durInput.addEventListener('change', applySettings);
    loopInput.addEventListener('change', applySettings);

    panel.appendChild(el('div', { class: 'tl-row' }, [
      el('span', { class: 'tl-muted', text: 'fps' }), fpsInput,
      el('span', { class: 'tl-muted', text: '时长(s)' }), durInput,
      el('label', { class: 'tl-muted' }, [loopInput, ' loop'])
    ]));

    panel.appendChild(el('div', { class: 'tl-sep' }));

    // selected node hint
    var selNode = findNode(selId);
    panel.appendChild(el('div', { class: 'tl-row' }, [
      el('span', { class: 'tl-muted', text: '选中节点: ' + (selId ? (selNode ? (selNode.name || selId) : selId + ' (不存在)') : '无') })
    ]));

    // property + add track
    var propSel = el('select', null, PROPS.map(function (p) {
      return el('option', { value: p, text: p });
    }));
    var addTrackBtn = el('button', { class: 'tl-primary', text: '添加/选中轨道', onclick: function () {
      var sid = getSelectedId();
      if (!sid) { safeToast('请先选中一个节点', 'warn'); return; }
      var node = findNode(sid);
      if (!node) { safeToast('选中节点不存在', 'warn'); return; }
      var prop = propSel.value;
      if (PROPS.indexOf(prop) === -1) { safeToast('仅支持 x/y/z', 'warn'); return; }
      stopPlayback();
      safePushHistory();
      var t = ensureTimeline();
      if (!t) return;
      var existing = null;
      for (var i = 0; i < t.tracks.length; i++) {
        var tr = t.tracks[i];
        if (tr && tr.node_id === sid && tr.property === prop) { existing = tr; break; }
      }
      if (existing) {
        currentTrackId = existing.id;
        refreshPanel();
        return;
      }
      var nt = { id: genId('trk'), node_id: sid, property: prop, keyframes: [] };
      t.tracks.push(nt);
      currentTrackId = nt.id;
      commit();
    } });
    panel.appendChild(el('div', { class: 'tl-row' }, [
      el('span', { class: 'tl-muted', text: '属性' }), propSel, addTrackBtn
    ]));

    if (!tl) {
      panel.appendChild(el('div', { class: 'tl-empty', text: '暂无时间轴。选中节点并添加轨道开始。' }));
      restoreFocus(activeId, selStart, selEnd);
      return;
    }

    // track list
    var trackList = el('div');
    if (!tl.tracks.length) {
      trackList.appendChild(el('div', { class: 'tl-empty', text: '暂无轨道' }));
    } else {
      tl.tracks.forEach(function (tr) {
        if (!tr) return;
        var kfCount = Array.isArray(tr.keyframes) ? tr.keyframes.length : 0;
        var label = (tr.node_id || '?') + ' · ' + (tr.property || '?') + ' · ' + kfCount + ' 帧';
        var row = el('div', {
          class: 'tl-track' + (tr.id === currentTrackId ? ' tl-active' : ''),
          text: label,
          onclick: function () { currentTrackId = tr.id; refreshPanel(); }
        });
        trackList.appendChild(row);
      });
    }
    panel.appendChild(trackList);

    var curTrack = findTrack(tl, currentTrackId);
    if (!curTrack && tl.tracks.length) {
      curTrack = tl.tracks[0];
      currentTrackId = curTrack.id;
    }

    if (curTrack) {
      panel.appendChild(el('div', { class: 'tl-sep' }));
      var addKfBtn = el('button', { class: 'tl-primary', text: '加关键帧', onclick: function () {
        stopPlayback();
        var t = ensureTimeline();
        var tr = findTrack(t, currentTrackId);
        if (!tr) { safeToast('请先选择轨道', 'warn'); return; }
        var node = findNode(tr.node_id);
        if (!node) { safeToast('轨道节点不存在', 'warn'); return; }
        if (PROPS.indexOf(tr.property) === -1) { safeToast('该属性不支持关键帧', 'warn'); return; }
        var time = clamp(num(playTime, 0), 0, num(t.duration, DEFAULT_DURATION));
        var val = num(node[tr.property], 0);
        if (!Array.isArray(tr.keyframes)) tr.keyframes = [];
        var found = null;
        for (var i = 0; i < tr.keyframes.length; i++) {
          if (Math.abs(num(tr.keyframes[i].time, 0) - time) < 1e-6) { found = tr.keyframes[i]; break; }
        }
        safePushHistory();
        if (found) {
          found.value = val;
        } else {
          tr.keyframes.push({ time: time, value: val, easing: 'linear' });
        }
        commit();
      } });
      var delTrackBtn = el('button', { class: 'tl-danger', text: '删除轨道', onclick: function () {
        stopPlayback();
        var t = ensureTimeline();
        var tr = findTrack(t, currentTrackId);
        if (!tr) return;
        if (!window.confirm('删除该轨道及其所有关键帧？')) return;
        safePushHistory();
        t.tracks = t.tracks.filter(function (x) { return x !== tr; });
        currentTrackId = t.tracks.length ? t.tracks[0].id : null;
        commit();
      } });
      panel.appendChild(el('div', { class: 'tl-row' }, [addKfBtn, delTrackBtn]));

      // keyframe rows
      var kfs = Array.isArray(curTrack.keyframes) ? curTrack.keyframes : [];
      if (!kfs.length) {
        panel.appendChild(el('div', { class: 'tl-empty', text: '该轨道暂无关键帧' }));
      } else {
        kfs.forEach(function (kf, idx) {
          var timeIn = el('input', { type: 'number', min: '0', max: String(num(tl.duration, DEFAULT_DURATION)), step: '0.1', value: String(num(kf.time, 0)) });
          var valIn = el('input', { type: 'number', step: '1', value: String(num(kf.value, 0)) });
          var easeSel = el('select', null, EASINGS.map(function (e) {
            var o = el('option', { value: e, text: e });
            if ((kf.easing || 'linear') === e) o.selected = true;
            return o;
          }));
          timeIn.addEventListener('change', function () {
            stopPlayback();
            var t = ensureTimeline();
            var tr = findTrack(t, currentTrackId);
            if (!tr || !tr.keyframes || !tr.keyframes[idx]) return;
            var nt = Number(timeIn.value);
            var maxD = num(t.duration, DEFAULT_DURATION);
            if (!isFinite(nt) || nt < 0 || nt > maxD) {
              safeToast('关键帧时间需在 0..' + maxD, 'warn');
              timeIn.value = String(num(tr.keyframes[idx].time, 0));
              return;
            }
            safePushHistory();
            tr.keyframes[idx].time = nt;
            commit();
          });
          valIn.addEventListener('change', function () {
            stopPlayback();
            var t = ensureTimeline();
            var tr = findTrack(t, currentTrackId);
            if (!tr || !tr.keyframes || !tr.keyframes[idx]) return;
            var nv = Number(valIn.value);
            if (!isFinite(nv)) { safeToast('值非法', 'warn'); valIn.value = String(num(tr.keyframes[idx].value, 0)); return; }
            safePushHistory();
            tr.keyframes[idx].value = nv;
            commit();
          });
          easeSel.addEventListener('change', function () {
            stopPlayback();
            var t = ensureTimeline();
            var tr = findTrack(t, currentTrackId);
            if (!tr || !tr.keyframes || !tr.keyframes[idx]) return;
            safePushHistory();
            tr.keyframes[idx].easing = easeSel.value;
            commit();
          });
          var delBtn = el('button', { class: 'tl-danger', text: '删除', onclick: function () {
            stopPlayback();
            var t = ensureTimeline();
            var tr = findTrack(t, currentTrackId);
            if (!tr || !tr.keyframes || !tr.keyframes[idx]) return;
            if (!window.confirm('删除该关键帧？')) return;
            safePushHistory();
            tr.keyframes.splice(idx, 1);
            commit();
          } });
          panel.appendChild(el('div', { class: 'tl-kf' }, [
            el('span', { class: 'tl-muted', text: 't' }), timeIn,
            el('span', { class: 'tl-muted', text: '值' }), valIn,
            easeSel, delBtn
          ]));
        });
      }
    }

    restoreFocus(activeId, selStart, selEnd);
  }

  function restoreFocus(activeId, selStart, selEnd) {
    if (!activeId) return;
    var e = document.getElementById(activeId);
    if (e && typeof e.focus === 'function') {
      try {
        e.focus();
        if (selStart != null && typeof e.setSelectionRange === 'function') {
          e.setSelectionRange(selStart, selEnd);
        }
      } catch (err) {}
    }
  }

  function togglePanel(force) {
    if (!panel) buildPanel();
    var next = typeof force === 'boolean' ? force : !open;
    if (next === open) return;
    open = next;
    if (open) {
      panel.style.display = '';
      refreshPanel();
    } else {
      stopPlayback();
      panel.style.display = 'none';
    }
  }

  // ---------- header button ----------
  function addHeaderButton() {
    var header = document.querySelector('header');
    if (!header) return;
    if (document.getElementById('sases-tl-toggle')) return;
    var btn = el('button', { id: 'sases-tl-toggle', class: 'ghost', text: '时间轴', onclick: function () { togglePanel(); } });
    header.appendChild(btn);
  }

  // ---------- wrap render ----------
  function wrapRender() {
    if (typeof render !== 'function') return;
    if (render.__sasesTlWrapped) return;
    var orig = render;
    var wrapped = function () {
      var r = orig.apply(this, arguments);
      if (open && !playing) {
        try { refreshPanel(); } catch (e) {}
      }
      return r;
    };
    wrapped.__sasesTlWrapped = true;
    try {
      render = wrapped;
    } catch (e) {
      // fallback: assign via global if possible
      try { window.render = wrapped; } catch (e2) {}
    }
  }

  // ---------- core operation wrappers ----------
  function wrapCoreOps() {
    if (typeof persist === 'function' && !persist.__sasesTlWrapped) {
      var origPersist = persist;
      var wrappedPersist = function () {
        stopPlayback();
        return origPersist.apply(this, arguments);
      };
      wrappedPersist.__sasesTlWrapped = true;
      try { persist = wrappedPersist; } catch (e) {}
    }
    if (typeof apply === 'function' && !apply.__sasesTlWrapped) {
      var origApply = apply;
      var wrappedApply = function () {
        stopPlayback();
        return origApply.apply(this, arguments);
      };
      wrappedApply.__sasesTlWrapped = true;
      try { apply = wrappedApply; } catch (e) {}
    }
    if (typeof undo === 'function' && !undo.__sasesTlWrapped) {
      var origUndo = undo;
      var wrappedUndo = function () {
        stopPlayback();
        return origUndo.apply(this, arguments);
      };
      wrappedUndo.__sasesTlWrapped = true;
      try { undo = wrappedUndo; } catch (e) {}
    }
    if (typeof redo === 'function' && !redo.__sasesTlWrapped) {
      var origRedo = redo;
      var wrappedRedo = function () {
        stopPlayback();
        return origRedo.apply(this, arguments);
      };
      wrappedRedo.__sasesTlWrapped = true;
      try { redo = wrappedRedo; } catch (e) {}
    }
  }

  // ---------- init ----------
  function init() {
    addHeaderButton();
    wrapRender();
    wrapCoreOps();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
