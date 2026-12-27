import json
import urllib.request
from jose import jwt
from core.auth_service import SECRET_KEY

uid = 1
agent = 'sases_api_5wt6eg3m'
token = jwt.encode({'sub': str(uid)}, SECRET_KEY, algorithm='HS256')
base = 'http://127.0.0.1:8001'

def post(path, body):
    req = urllib.request.Request(
        base + path,
        data=json.dumps(body).encode(),
        headers={'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'},
        method='POST',
    )
    with urllib.request.urlopen(req, timeout=180) as resp:
        return json.loads(resp.read().decode())

conv = post('/messages/conversations', {'agent_id': agent, 'title': 'focus remote B launcher'})
task = (
    '当前本地桌面打开了远程窗口 LAPTOP-DMER3NT0。'
    '请使用本地桌面截图/点击工具，切回远程桌面里的 D:\\sases-final90\\SASES启动器.exe 窗口，'
    '并截屏确认启动器可见。不要询问用户；失败重试一次；仍失败返回具体错误。'
)
res = post('/messages/send', {
    'conversation_id': conv['conversation_id'],
    'agent_id': agent,
    'content': task,
})
print(json.dumps({
    'conversation_id': conv['conversation_id'],
    'agent_id': agent,
    'status': res.get('status'),
    'reply': str(res.get('assistant_reply') or res)[:1500],
}, ensure_ascii=False))
