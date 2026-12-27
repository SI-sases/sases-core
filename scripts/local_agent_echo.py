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
        '请在远程 B 当前打开的 cmd 窗口里执行 echo ok，并截图确认输出。'
        '优先使用 input_keys 直接输入，不要用 screen_vision，不要用 input_paste。'
        '输入后单独按 Enter；失败重试一次；仍失败返回具体错误。'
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
        print(resp.read().decode()[:3000])
except Exception as exc:
    print('request_timeout_or_error', type(exc).__name__, str(exc)[:300])
