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
    'max_steps': 4,
    'content': (
        '只做一步：本机任务栏底部有“LAPTOP-DMER3NT0”远程桌面图标。'
        '调用 screen_click 点击该任务栏图标 (625,1055)，把远程窗口切回前台；'
        '等待 3 秒后 screen_capture 截图。失败重试一次，仍失败返回错误。'
    ),
}
req = urllib.request.Request(
    'http://127.0.0.1:8001/messages/send',
    data=json.dumps(body).encode(),
    headers={'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'},
    method='POST',
)
try:
    with urllib.request.urlopen(req, timeout=90) as resp:
        print(resp.read().decode()[:2500])
except Exception as exc:
    print('request_timeout_or_error', type(exc).__name__, str(exc)[:300])
