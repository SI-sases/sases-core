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
    'max_steps': 5,
    'content': (
        '只执行一步，不要分析：先调用 screen_capture 截屏；'
        '再调用 screen_click 点击窗口坐标 (900, 80)，聚焦远程桌面的标题栏；'
        '然后 screen_capture 截屏确认。失败最多重试一次，仍失败直接返回错误。'
    ),
}
req = urllib.request.Request(
    'http://127.0.0.1:8001/messages/send',
    data=json.dumps(body).encode(),
    headers={'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'},
    method='POST',
)
try:
    with urllib.request.urlopen(req, timeout=120) as resp:
        print(resp.read().decode()[:2000])
except Exception as exc:
    print('request_timeout_or_error', type(exc).__name__, str(exc)[:300])
