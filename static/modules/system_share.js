// Shared system-share path used by the profile menu and content sharing.
// Prefer the existing native bridge / Web Share API; clipboard is only a fallback.
export async function shareSystem({ title = 'SASES', text = '', url = '' } = {}) {
  const nativeText = [title, text, url].filter(Boolean).join('\n');

  const native = window.SASESNative;
  if (native && typeof native.shareText === 'function') {
    try {
      native.shareText(nativeText);
      return 'native';
    } catch (e) {}
  }

  if (navigator.share) {
    try {
      const payload = { title: title || 'SASES' };
      if (text) payload.text = text;
      if (url) payload.url = url;
      await navigator.share(payload);
      return 'web';
    } catch (e) {
      if (e && e.name === 'AbortError') return 'cancelled';
    }
  }

  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(nativeText);
      return 'clipboard';
    }
  } catch (e) {}

  try {
    window.prompt('复制分享内容', nativeText);
    return 'prompt';
  } catch (e) {}

  return 'failed';
}
