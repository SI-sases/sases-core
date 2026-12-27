import json
import sqlite3
import urllib.request
from jose import jwt
from core.auth_service import SECRET_KEY

c = sqlite3.connect('users.db')
row = c.execute("select id from users where username='ansin_gz'").fetchone()
if not row:
    row = c.execute("select id from users order by id limit 1").fetchone()
uid = row[0]
model = c.execute("select id from model_configs where name='cat'").fetchone()
agent = model[0] if model else None
token = jwt.encode({'sub': str(uid)}, SECRET_KEY, algorithm='HS256')

def call(path, body, method='POST'):
    req = urllib.request.Request(
        'http://127.0.0.1:8001' + path,
        data=json.dumps(body).encode(),
        headers={'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'},
        method=method,
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        return json.loads(resp.read().decode())

conv = call('/messages/conversations', {'agent_id': agent, 'title': 'B-02 API test'})
res = call('/messages/send', {
    'conversation_id': conv['conversation_id'],
    'agent_id': agent,
    'content': 'hello',
})
print(json.dumps({'user_id': uid, 'agent_id': agent, 'conversation_id': conv['conversation_id'],
                  'status': res.get('status'), 'reply': str(res.get('assistant_reply') or res)[:800]},
                 ensure_ascii=False))
