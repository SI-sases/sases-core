(function () {
  function hasBridge() {
    return !!(window.SASESNative && typeof window.SASESNative.openRemoteMode === 'function');
  }

  function injectSettingsEntry() {
    if (!hasBridge()) return;
    if (document.getElementById('local-remote-entry')) return;
    var anchor = document.getElementById('set-restart');
    if (!anchor || !anchor.parentNode) return;
    var item = document.createElement('div');
    item.className = 'me-menu-item';
    item.id = 'local-remote-entry';
    item.innerHTML = '<span class="menu-label">SASES 远程</span><span class="menu-value">HZ / 手机控制</span><span class="menu-arrow">›</span>';
    item.onclick = function () {
      try { window.SASESNative.openRemoteMode(); } catch (e) {}
    };
    anchor.parentNode.insertBefore(item, anchor);
  }

  new MutationObserver(injectSettingsEntry).observe(document.documentElement, {
    childList: true,
    subtree: true
  });
  document.addEventListener('DOMContentLoaded', injectSettingsEntry);
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', injectSettingsEntry);
  } else {
    injectSettingsEntry();
  }
})();
