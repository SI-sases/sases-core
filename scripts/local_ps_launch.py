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
        '换路径：当前远程桌面里有 Windows PowerShell 窗口。请聚焦 PowerShell 内容区，'
        '输入并执行：& \'D:\\sases-final90\\SASES启动器.exe\' ，等待 10 秒，再截图确认启动器出现。'
        '只做这几步，不要分析；失败重试一次，仍失败返回具体错误。'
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
