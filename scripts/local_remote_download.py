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
        '通过远程窗口下载 final91。先截图确认远程 B 画面；打开 B 的浏览器；'
        '在地址栏输入：http://127.0.0.1:8001/static/downloads/sases-client-20261212-final91.zip '
        '并回车；等待下载开始；截图确认下载提示或进度。'
        '只操作远程窗口，不要询问。失败重试一次，仍失败返回具体错误。'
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
