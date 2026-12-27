import json
import urllib.request
from jose import jwt
from core.auth_service import SECRET_KEY

uid = 1
agent = 'sases_api_5wt6eg3m'
token = jwt.encode({'sub': str(uid)}, SECRET_KEY, algorithm='HS256')
content = (
    'B 的 final99 已经启动，远程 cmd 可用，输入法是英文。'
    '请你独立完成 B-03 到 B-10 的客户端验收，不要问我，也不要伪造结果。'
    '测试数据你自己创建，可以用测试账号/测试好友/测试群。'
    '要求：不覆盖 users.db，不删除生产数据，不真实转账，不改系统配置。'
    '每项都要有通过/失败、实际结果、截图或接口证据、错误码；'
    '失败最多重试两次，仍失败就记录原因并继续下一项，不要停在一个点上。'
    '确认成功后立即进入下一项，不要重复验证；全部完成后给我汇总。'
    'B-03 加好友，B-04 拒绝/拉黑，B-05 好友智能体，B-06 群聊，'
    'B-07 群角色，B-08 群智能体，B-09 重启持久化，B-10 失败路径。'
)
body = {
    'conversation_id': 514,
    'agent_id': agent,
    'max_steps': 30,
    'content': content,
}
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
