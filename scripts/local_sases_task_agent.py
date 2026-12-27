import json
import urllib.request
from jose import jwt
from core.auth_service import SECRET_KEY

uid = 1
agent = 'sases_api_5wt6eg3m'
token = jwt.encode({'sub': str(uid)}, SECRET_KEY, algorithm='HS256')
body = {
    'conversation_id': 515,
    'agent_id': agent,
    'max_steps': 4,
    'content': (
        '只调用 sases_task 工具，参数 goal="只回复 OK", agent_id="sases_api_5wt6eg3m", user_id=1, max_steps=2；'
        '把返回的 run_id 和 reply 原样告诉我。不要用 search_tools，不要用 screen 工具。'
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
