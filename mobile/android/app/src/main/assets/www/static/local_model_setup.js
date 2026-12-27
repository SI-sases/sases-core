(function () {
  var checking = false;

  function removeBanner() {
    var existing = document.getElementById('local-model-setup');
    if (existing) existing.remove();
  }

  function injectBanner() {
    var list = document.getElementById('messages-list');
    if (!list || document.getElementById('local-model-setup')) return;
    var card = document.createElement('div');
    card.id = 'local-model-setup';
    card.style.cssText = 'margin:12px;padding:14px 16px;border-radius:12px;background:#fff7e6;border:1px solid #ffd591;color:#333;';
    card.innerHTML =
      '<div style="font-weight:600;margin-bottom:6px;">本地智能体尚未配置 API Key</div>' +
      '<div style="font-size:13px;color:#666;line-height:1.5;margin-bottom:10px;">配置 API Key 后，手机将直接调用模型，不再依赖服务器。</div>' +
      '<button id="local-model-setup-btn" style="border:0;border-radius:8px;padding:8px 14px;background:#2563eb;color:#fff;font-size:14px;">去配置</button>';
    var button = card.querySelector('#local-model-setup-btn');
    button.onclick = function () {
      try {
        if (typeof window.openModelManagement === 'function') {
          window.openModelManagement();
        } else if (typeof window.openSettings === 'function') {
          window.openSettings();
        }
      } catch (e) {}
    };
    list.insertBefore(card, list.firstChild);
  }

  async function checkModels() {
    if (checking) return;
    checking = true;
    try {
      var response = await fetch('/models/list', {cache: 'no-store'});
      if (!response.ok) return;
      var data = await response.json();
      var models = (data && data.models) || [];
      if (models.length > 0) {
        removeBanner();
        return;
      }
      injectBanner();
    } catch (e) {
    } finally {
      checking = false;
    }
  }

  new MutationObserver(function () {
    if (!document.getElementById('local-model-setup')) checkModels();
  }).observe(document.documentElement, {childList: true, subtree: true});

  document.addEventListener('DOMContentLoaded', checkModels);
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', checkModels);
  } else {
    checkModels();
  }
  setInterval(checkModels, 30000);
})();
