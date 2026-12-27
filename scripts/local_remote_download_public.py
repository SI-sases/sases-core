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
    'max_steps': 6,
    'content': (
        '远程 B 不能访问 127.0.0.1，请改用公网下载。只做：'
        '1) 截图；2) 打开或聚焦 B 浏览器地址栏；3) 输入 '
        'https://vessel-goal-diamonds-blowing.trycloudflare.com/static/downloads/sases-client-20261212-final91.zip '
        '4) 回车；5) 等 8 秒截图确认下载。失败重试一次，仍失败返回具体错误。'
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
