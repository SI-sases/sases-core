// Lightweight mini-window mode for the Android floating overlay.
// Reuses the same app.html and chat-core (no fourth chat implementation).
import { api } from './api.js';

if (new URLSearchParams(location.search).get('mini') === '1') {
  document.documentElement.classList.add('sases-mini');
  let tries = 0;
  const timer = setInterval(async () => {
    tries += 1;
    if (tries > 15) {
      clearInterval(timer);
      return;
    }
    try {
      if (typeof window.openChatWindow !== 'function') return;
      const data = await api.listConversations();
      const conversations = (data && data.conversations) || [];
      const conv = conversations[0];
      if (!conv) return;
      window.openChatWindow(
        conv.id,
        conv.title || conv.agent_name || 'SASES',
        conv.agent_id || null,
        conv.agent_type || 'my',
        conv.is_friend_chat || 0,
        conv.friend_mode || 'normal',
        conv.target_user_id || null
      );
      clearInterval(timer);
    } catch (e) {}
  }, 1000);
}
