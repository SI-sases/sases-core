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
        'B 的 final99 已经启动，远程 cmd 窗口也开着。'
        '你去看一下现在能不能正常执行命令，先跑个 echo ok 确认，'
        '再看下当前版本和运行状态。'
        '如果命令窗口不好用，自己换个办法。不要改系统配置，不要下载旧版本。'
        '最多试两次，把结果和截图给我。'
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
