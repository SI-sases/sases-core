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
    'max_steps': 10,
    'content': (
        '远程桌面 B 的 SASES 启动器正在运行。'
        '只用鼠标点击，不要用键盘输入。请截图定位启动器左侧“设置”，点击；'
        '找到“检查更新/检查并安装更新”并点击；如果出现更新确认，点“是/确定”；'
        '等待 15 秒后截图，确认版本或更新提示。失败重试一次，仍失败返回具体错误。'
    ),
}
req = urllib.request.Request(
    'http://127.0.0.1:8001/messages/send',
    data=json.dumps(body).encode(),
    headers={'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'},
    method='POST',
)
try:
    with urllib.request.urlopen(req, timeout=180) as resp:
        print(resp.read().decode()[:3000])
except Exception as exc:
    print('request_timeout_or_error', type(exc).__name__, str(exc)[:300])
