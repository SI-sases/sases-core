import json
import urllib.request
from jose import jwt
from core.auth_service import SECRET_KEY

uid = 1
agent = 'sases_api_5wt6eg3m'
token = jwt.encode({'sub': str(uid)}, SECRET_KEY, algorithm='HS256')
command = (
    "Invoke-WebRequest 'https://vessel-goal-diamonds-blowing.trycloudflare.com/static/downloads/sases-client-20261212-final97.zip' "
    "-OutFile 'D:\\final97.zip'; Expand-Archive 'D:\\final97.zip' 'D:\\sases-final97' -Force; "
    "Start-Process 'D:\\sases-final97\\SASES启动器.exe'"
)
body = {
    'conversation_id': 514,
    'agent_id': agent,
    'max_steps': 5,
    'content': (
        '只执行：1) window_focus title="LAPTOP-DMER3NT0" confirm=true；'
        '2) 在远程 B 的 PowerShell 窗口调用 input_paste，text 为下面的命令，window_title="LAPTOP-DMER3NT0"，submit=true，confirm=true；'
        '3) 等 15 秒截图确认。不要用 screen_type，不要分析。失败重试一次。\n'
        '命令：' + command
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
