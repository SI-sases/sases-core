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
        '远程窗口已启动，且 PowerShell 窗口在前台。只执行：'
        '用 screen_type（window_title="LAPTOP-DMER3NT0"）向 PowerShell 输入并回车：'
        '& \'D:\\sases-final90\\SASES启动器.exe\' ；等待 10 秒；截图确认启动器。'
        '不要点击其他窗口，不要分析。失败重试一次，仍失败返回具体错误。'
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
