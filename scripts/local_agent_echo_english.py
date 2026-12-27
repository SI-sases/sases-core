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
        '两边都已经切换到英文输入法了，B 的 cmd 窗口也开着。'
        '你重新试一次，在 B 的 cmd 里执行 echo ok，确认输出，把截图和结果给我。'
        '如果再出现乱码，自己换一种输入方式，最多试两次。'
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
