import json
import urllib.request
from jose import jwt
from core.auth_service import SECRET_KEY

uid = 1
agent = 'sases_api_5wt6eg3m'
token = jwt.encode({'sub': str(uid)}, SECRET_KEY, algorithm='HS256')

body = {
    'conversation_id': 514,
    'agent_id': agent,
    'max_steps': 8,
    'content': (
        '远程窗口已重启。先 screen_capture 截图确认当前画面；'
        '如果看到远程 B 桌面的 SASES 启动器图标或快捷方式，双击打开；'
        '如果已经打开，截图确认。只使用鼠标点击，不要键盘输入；'
        '等待 10 秒后截图。失败重试一次，仍失败返回具体错误。'
    ),
}
req = urllib.request.Request(
    'http://127.0.0.1:8001/messages/send',
    data=json.dumps(body).encode(),
    headers={'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'},
    method='POST',
)
try:
    with urllib.request.urlopen(req, timeout=150) as resp:
        print(resp.read().decode()[:3000])
except Exception as exc:
    print('request_timeout_or_error', type(exc).__name__, str(exc)[:300])
