import json
import urllib.request
from jose import jwt
from core.auth_service import SECRET_KEY

uid = 1
agent = 'sases_api_5wt6eg3m'
token = jwt.encode({'sub': str(uid)}, SECRET_KEY, algorithm='HS256')
content = (
    'B 的 final100 已经启动。现在要打通“本地 SASES 远程控制 B”。'
    '你负责把 B 配成可被本地控制的状态：检查 B 的 client_config、node_identity、'
    'Remote Ops 日志，把缺的配置补上；需要注册节点、设备或授权就完成。'
    '不要改无关配置，不要删数据。完成后用一次 status 或 main_agi_task 证明打通，'
    '把日志、截图和结果给我。遇到问题自己换办法，最多试两次。'
    '不要在同一个动作上反复验证，成功就停。'
)
body = {'conversation_id': 514, 'agent_id': agent, 'max_steps': 30, 'content': content}
req = urllib.request.Request(
    'http://127.0.0.1:8001/messages/send',
    data=json.dumps(body).encode(),
    headers={'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'},
    method='POST',
)
try:
    with urllib.request.urlopen(req, timeout=300) as resp:
        print(resp.read().decode()[:4000])
except Exception as exc:
    print('request_timeout_or_error', type(exc).__name__, str(exc)[:300])
