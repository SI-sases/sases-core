(function () {
  'use strict';

  if (window.__sasesMobileControlAgent) return;
  window.__sasesMobileControlAgent = true;

  var bridge = window.SASESNative;
  if (!bridge || typeof bridge.getAuthorizationStatus !== 'function') return;

  var token = '';
  try {
    token = localStorage.getItem('sases_token') || sessionStorage.getItem('sases_token') || '';
  } catch (e) {}
  if (!token) return;

  var deviceId = '';
  var deviceName = 'SASES Mobile';
  var registered = false;
  var lastHeartbeat = 0;
  var busy = false;

  function parse(value, fallback) {
    try { return typeof value === 'string' ? JSON.parse(value) : value; }
    catch (e) { return fallback; }
  }

  function controllerAllowlist() {
    try {
      var raw = localStorage.getItem('sases_controller_allowlist');
      if (raw === null) return null;
      var parsed = JSON.parse(raw);
      return Array.isArray(parsed) ? parsed.map(String) : null;
    } catch (e) {
      return null;
    }
  }

  function controllerAllowed(command) {
    var allowlist = controllerAllowlist();
    if (allowlist === null) return true;
    var id = String(command && command.controller_id || '');
    return !!id && allowlist.indexOf(id) >= 0;
  }

  function syncAllowlistToNative() {
    try {
      var native = window.SASESNative;
      if (!native || typeof native.setControllerAllowlist !== 'function') return;
      var allowlist = controllerAllowlist();
      native.setControllerAllowlist(allowlist === null ? '' : JSON.stringify(allowlist));
    } catch (e) {}
  }

  function authStatus() {
    try { return parse(bridge.getAuthorizationStatus(), {}) || {}; }
    catch (e) { return {}; }
  }

  function controlStatus() {
    try { return parse(bridge.getControlStatus(), {}) || {}; }
    catch (e) { return {}; }
  }

  function localIdentity() {
    try {
      var w = parse(bridge.getWhitelist(), {}) || {};
      var first = Array.isArray(w.devices) && w.devices.length ? w.devices[0] : null;
      if (first && first.id) {
        deviceId = String(first.id);
        deviceName = String(first.name || deviceName);
        return true;
      }
    } catch (e) {}
    if (!deviceId) {
      try {
        deviceId = localStorage.getItem('sases_mobile_agent_device_id') || '';
      } catch (e) { deviceId = ''; }
      if (!deviceId) {
        deviceId = 'mobile-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 10);
        try { localStorage.setItem('sases_mobile_agent_device_id', deviceId); } catch (e) {}
      }
    }
    return false;
  }

  function headers(extra) {
    var out = Object.assign({ Authorization: 'Bearer ' + token, Accept: 'application/json' }, extra || {});
    return out;
  }

  async function postJson(path, body) {
    var response = await fetch(path, {
      method: 'POST',
      headers: headers({ 'Content-Type': 'application/json' }),
      body: JSON.stringify(body || {})
    });
    if (!response.ok) throw new Error('http-' + response.status);
    return response.json();
  }

  async function register() {
    await postJson('/devices/register', {
      device_id: deviceId,
      name: deviceName,
      device_type: 'mobile'
    });
    registered = true;
  }

  async function heartbeat() {
    await postJson('/devices/heartbeat', { device_id: deviceId });
    lastHeartbeat = Date.now();
  }

  function cmdArg(cmd, args, a, b) {
    if (cmd && Object.prototype.hasOwnProperty.call(cmd, a)) return String(cmd[a] === undefined ? '' : cmd[a]);
    if (cmd && b && Object.prototype.hasOwnProperty.call(cmd, b)) return String(cmd[b] === undefined ? '' : cmd[b]);
    if (args && Object.prototype.hasOwnProperty.call(args, a)) return String(args[a] === undefined ? '' : args[a]);
    if (args && b && Object.prototype.hasOwnProperty.call(args, b)) return String(args[b] === undefined ? '' : args[b]);
    return '';
  }

  function needControl(auth, control) {
    if (!auth.authorized) throw new Error('not_authorized');
    if (!control.enabled) throw new Error('control_disabled');
  }

  async function execute(content, auth, control) {
    var cmd = parse(content, null);
    if (!cmd || !cmd.action) throw new Error('bad_command');
    var N = window.SASESNative;
    var action = String(cmd.action || '');
    var args = cmd.args || cmd.arguments || {};
    if (action === 'mobile.state' || action === 'mobile.get_state') {
      return {
        authorized: !!auth.authorized,
        control: !!control.enabled,
        accessibility: parse(N.getAccessibilityStatus(), {})
      };
    }
    if (action === 'mobile.snapshot' || action === 'mobile.get_ui') {
      return parse(N.getReadOnlyUiSnapshot(), {});
    }
    if (action === 'mobile.screenshot') {
      if (typeof N.captureScreenshotBase64 !== 'function') {
        return { ok: false, error: 'captureScreenshotBase64 unavailable' };
      }
      return parse(N.captureScreenshotBase64(), { ok: false, error: 'screenshot_not_json' });
    }
    if (action === 'mobile.tap_node' || action === 'mobile.tap') {
      needControl(auth, control);
      return parse(N.tapNode(
        cmdArg(cmd, args, 'viewId', 'view_id'),
        cmdArg(cmd, args, 'text'),
        cmdArg(cmd, args, 'description', 'content_description')
      ), { error: 'tap_result_not_json' });
    }
    if (action === 'mobile.set_text' || action === 'mobile.input_text') {
      needControl(auth, control);
      return parse(N.setTextNode(
        cmdArg(cmd, args, 'viewId', 'view_id'),
        cmdArg(cmd, args, 'text'),
        cmdArg(cmd, args, 'description', 'content_description'),
        cmdArg(cmd, args, 'value')
      ), { error: 'set_text_result_not_json' });
    }
    if (action === 'mobile.key') {
      needControl(auth, control);
      var key = cmdArg(cmd, args, 'key');
      if (key !== 'back' && key !== 'home' && key !== 'recents') {
        return { ok: false, error: 'key must be back/home/recents' };
      }
      return parse(N.keyAction(key), { error: 'key_result_not_json' });
    }
    if (action === 'mobile.launch_app') {
      needControl(auth, control);
      var pkg = cmdArg(cmd, args, 'package', 'package_name');
      if (!pkg) return { ok: false, error: 'package required' };
      if (typeof N.launchApp !== 'function') return { ok: false, error: 'launchApp unavailable' };
      return parse(N.launchApp(pkg), { error: 'launch_result_not_json' });
    }
    if (action === 'mobile.scroll_node' || action === 'mobile.scroll') {
      needControl(auth, control);
      var direction = cmdArg(cmd, args, 'direction');
      if (direction !== 'forward' && direction !== 'backward') {
        return { ok: false, error: 'direction must be forward/backward' };
      }
      return parse(N.scrollNode(
        cmdArg(cmd, args, 'viewId', 'view_id'),
        cmdArg(cmd, args, 'text'),
        cmdArg(cmd, args, 'description', 'content_description'),
        direction
      ), { error: 'scroll_result_not_json' });
    }
    if (action === 'mobile.long_press_node' || action === 'mobile.long_press') {
      needControl(auth, control);
      return parse(N.longPressNode(
        cmdArg(cmd, args, 'viewId', 'view_id'),
        cmdArg(cmd, args, 'text'),
        cmdArg(cmd, args, 'description', 'content_description')
      ), { error: 'long_press_result_not_json' });
    }
    if (action === 'mobile.swipe') {
      needControl(auth, control);
      var x1 = parseInt(cmdArg(cmd, args, 'x1'), 10);
      var y1 = parseInt(cmdArg(cmd, args, 'y1'), 10);
      var x2 = parseInt(cmdArg(cmd, args, 'x2'), 10);
      var y2 = parseInt(cmdArg(cmd, args, 'y2'), 10);
      var duration = parseInt(cmdArg(cmd, args, 'duration') || '450', 10) || 450;
      if (!Number.isFinite(x1) || !Number.isFinite(y1) || !Number.isFinite(x2) || !Number.isFinite(y2)) {
        return { ok: false, error: 'x1/y1/x2/y2 required' };
      }
      return parse(N.swipe(x1, y1, x2, y2,
        Math.max(100, Math.min(duration, 3000))), { error: 'swipe_result_not_json' });
    }
    throw new Error('unsupported_action');
  }

  function nativeCommandPollingActive() {
    try {
      var native = window.SASESNative;
      return !!(native
        && typeof native.isBackgroundCommandPollingActive === 'function'
        && native.isBackgroundCommandPollingActive());
    } catch (e) {
      return false;
    }
  }

  async function poll() {
    if (busy) return;
    // When the Android foreground service owns command polling, the WebView
    // agent stands down to avoid duplicate work. If the service is unavailable,
    // the WebView agent remains the fallback.
    if (nativeCommandPollingActive()) return;
    busy = true;
    try {
      var auth = authStatus();
      if (!auth.authorized) return;
      localIdentity();
      if (!registered) await register();
      if (Date.now() - lastHeartbeat > 30000) await heartbeat();

      var response = await fetch(
        '/devices/commands?target_device=' + encodeURIComponent(deviceId) + '&status=pending',
        { headers: headers() }
      );
      if (!response.ok) return;
      var data = await response.json();
      var commands = Array.isArray(data.commands) ? data.commands : [];
      for (var i = 0; i < commands.length; i++) {
        var command = commands[i] || {};
        var id = command.id;
        if (!id) continue;
        if (!controllerAllowed(command)) continue;
        var claim = await postJson(
          '/devices/commands/' + encodeURIComponent(id) + '/claim?device_id=' + encodeURIComponent(deviceId),
          {}
        );
        if (!claim || !claim.ok) continue;

        var auth2 = authStatus();
        var control2 = controlStatus();
        var status = 'done';
        var result;
        try {
          if (!auth2.authorized) throw new Error('not_authorized');
          result = await execute(command.content, auth2, control2);
        } catch (e) {
          status = 'failed';
          result = { error: String(e && e.message ? e.message : e) };
        }
        await postJson('/devices/commands/' + encodeURIComponent(id) + '/result', {
          status: status,
          result: JSON.stringify(result)
        });
      }
    } catch (e) {
    } finally {
      busy = false;
    }
  }

  syncAllowlistToNative();
  window.setInterval(poll, 3000);
  window.setTimeout(poll, 1200);
})();
