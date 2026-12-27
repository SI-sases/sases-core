# Deploying a Local Qwen Model for SASES

This guide documents a **local Ollama + Qwen2.5-3B** deployment and how SASES
discovers, tests, and invokes it through the existing model configuration and
agent chat path.

It is intentionally sanitized for public use: use your own host names, user
IDs, model IDs, ports, and paths. Do not copy private `.env`, databases,
WireGuard configs, API keys, tokens, or customer data into a public repo.

## What is verified (and what is not)

The deployment pattern is:

```text
SASES worker/client
  -> local Ollama server on 127.0.0.1:11434
  -> Qwen2.5-3B-Instruct-GGUF
  -> SASES model_configs (model_type=local)
  -> /models/list + /models/{id}/test + agent chat
```

Reference validation status:

```text
Verified:
  Ollama is reachable on the worker.
  /models/list shows the local model.
  /models/{id}/test returns ok:true.
  /agent/chat with the local model can return a simple marker.
  An API-key model can complete a normal agent/tool task.

Observed limitation in the same reference environment:
  Qwen2.5-3B in the strict SASES agent loop returned HTTP 502
  from the local Ollama /v1/chat/completions endpoint, with an empty
  response body. This persisted for root and child runs, with and without
  tools, runtime context, and 8k/16k context variants.
  The Qwen model is therefore not yet a verified productivity model for
  the strict SASES agent loop. Do not report it as a completed tool path.
```

The exact model tag must be confirmed with `ollama list` on the worker. A
reference deployment used:

Observed reference environment:

- Windows worker with an NVIDIA RTX 3060 Laptop GPU, 6 GB VRAM
- 16 GB system RAM
- Ollama 0.40.24
- `modelscope.cn/Qwen/Qwen2.5-3B-Instruct-GGUF:latest`
- SASES worker API on its local port
- A separate reference machine can reach the worker through its authorized
  network for verification

The exact model tag must be confirmed with `ollama list` on the worker. A
reference deployment used:

```text
modelscope.cn/Qwen/Qwen2.5-3B-Instruct-GGUF:latest
```

## Important architecture boundary

- The machine running Ollama is a **compute worker/client**, not automatically a
  Hive ledger node.
- SASES stores the model in the existing `model_configs` table. Do not create a
  second model configuration store.
- The model must be selectable as the primary agent where SASES supports
  `primary_agent_id`.
- A model configured on one node is not automatically available on another
  node. Verify the worker that actually hosts the model before testing.
- `model_type=local` is the API contract used by SASES. Do not label a local
  model as an API-key model just to make it appear in the UI.

## 1. Install Ollama

### Windows

Use the official installer or a trusted mirror. A deterministic install target
is recommended:

```powershell
OllamaSetup.exe /DIR=D:\sases-gpu\ollama /S
```

Recommended layout:

```text
D:\sases-gpu\
  ollama\
  models\
  runtime\
  logs\
  tasks\
```

Set the model store persistently for the process that will run Ollama. A
temporary variable in one PowerShell window is not enough:

```powershell
[Environment]::SetEnvironmentVariable(
  "OLLAMA_MODELS",
  "D:\sases-gpu\models",
  "User"
)
```

Restart Ollama after changing `OLLAMA_MODELS` so the service and the CLI use
the same model directory.

### Linux

Install Ollama using the official installer, then configure a persistent model
directory:

```bash
sudo useradd -r -s /bin/false ollama
sudo mkdir -p /var/lib/ollama/models
sudo chown -R ollama:ollama /var/lib/ollama
```

Set `OLLAMA_MODELS` in the service unit, then restart the service. Avoid running
a foreground `ollama serve` as the long-term deployment unless that is your
intentional process supervisor choice.

## 2. Start/verify Ollama as a managed service

Start Ollama through the installed application/service or your supervisor
(systemd, Windows service, or a dedicated launcher). Do not rely on a temporary
`Start-Process ollama serve` from a PowerShell window: that process can stop
when the session ends.

Verify:

```powershell
ollama list
ollama ps
```

Expected result:

```text
NAME                                                      SIZE
modelscope.cn/Qwen/Qwen2.5-3B-Instruct-GGUF:latest       ~2.1 GB
```

Check the local endpoint:

```powershell
curl.exe http://127.0.0.1:11434/api/tags
```

Do not kill the Ollama service process during a test. Restart it through the
installed service manager; otherwise the next SASES model test will fail to
connect.

## 3. Pull the model

```powershell
ollama pull modelscope.cn/Qwen/Qwen2.5-3B-Instruct-GGUF
```

This may take a long time and requires several GB of free disk space. Verify
the installed tag exactly:

```powershell
ollama list
```

If SASES returns `400` while Ollama itself is healthy, compare the exact string
in `model_configs.model_name` with `ollama list`. A missing tag, an abbreviated
tag, or a model name that was only used by an API provider is a common cause.

## 4. Test Ollama directly

```powershell
curl.exe http://127.0.0.1:11434/api/generate `
  -H "Content-Type: application/json" `
  -d '{"model":"modelscope.cn/Qwen/Qwen2.5-3B-Instruct-GGUF:latest","prompt":"Reply with exactly: LOCAL_OK","stream":false,"options":{"num_gpu":0}}'
```

The response should contain `"response":"LOCAL_OK"` or a short answer.

`num_gpu:0` forces the CPU path. Do not remove it until the GPU/CUDA path is
separately validated.

## 5. Configure the local model in SASES

In the SASES UI:

```text
我的 -> 模型管理 -> 添加本地模型
```

Reference fields:

```text
Name:        Qwen2.5-3B Local
Node URL:    http://127.0.0.1:11434
Model Name:  modelscope.cn/Qwen/Qwen2.5-3B-Instruct-GGUF:latest
```

Equivalent API contract:

```http
POST /models/local
Authorization: Bearer <SASES_USER_JWT>
Content-Type: application/json

{
  "name": "Qwen2.5-3B Local",
  "node_url": "http://127.0.0.1:11434",
  "model_name": "modelscope.cn/Qwen/Qwen2.5-3B-Instruct-GGUF:latest"
}
```

The response contains a generated `model_id` such as `sases_node_xxxxxxxx`.
That ID is environment-specific and must not be hard-coded in public docs or
scripts.

Important:

- The model belongs to the authenticated user. Verify with the same user whose
  SASES session you are testing.
- Use `127.0.0.1:11434` when SASES and Ollama run on the same worker.
- If the model is on a different host, use an authorized worker address, not a
  public tunnel or an unauthenticated exposure.

## 6. Make the local model the primary agent

SASES resolves the default chat model from:

```text
user_settings.primary_agent_id
  -> model_configs.id (model_type=local or api)
```

The default chat path should prefer the explicitly selected primary agent. If
the primary is unavailable, it may fall back to the latest API model.

Verify in the model management UI that the local model can be selected as the
primary agent, or verify the corresponding `user_settings.primary_agent_id`
through the SASES API/UI. Do not run the old default-only API-selection path and
expect a local model to be used.

## 7. Verify SASES invocation

### 7.1 Model list

```http
GET /models/list
Authorization: Bearer <SASES_USER_JWT>
```

The local model should be present with:

```text
model_type = local
node_url   = http://127.0.0.1:11434
model_name = <exact Ollama tag>
```

### 7.2 Model test

```http
POST /models/{model_id}/test
Authorization: Bearer <SASES_USER_JWT>
```

Expected result:

```json
{"ok": true, "reply": "OK"}
```

### 7.3 Agent chat path

Use the SASES local model ID, not the API model ID:

```http
POST /agent/chat
Authorization: Bearer <SASES_USER_JWT>
Content-Type: application/json

{
  "query": "Reply with exactly: LOCAL_QWEN_OK",
  "agent_id": "<local-model-id>"
}
```

Observed reference result:

```json
{"response": "LOCAL_QWEN_OK"}
```

Also compare the API-key model using the same chat endpoint and the same user.
The two paths should share the same agent selection, message, and response
handling logic; only the model adapter differs.

### 7.4 UI path

In the worker's browser:

1. Log in as the user that owns the local model.
2. Open **我的 -> 模型管理**.
3. Locate `Qwen2.5-3B Local`.
4. Click **测试**.
5. Confirm a successful response, not a `FAILED: 400/401/502`.
6. Select the local model as primary / open the local agent.
7. Send a natural-language message.
8. Confirm the message uses the local model, not the API-key model.

## 8. Known pitfalls

### 8.1 Windows proxy turns localhost into 502

A Windows system/user HTTP proxy can intercept SASES's request to
`127.0.0.1:11434`. `httpx` may read that proxy when `trust_env=True`, causing a
502 even though Ollama is healthy.

Fix: all local-model HTTP clients must use:

```python
trust_env=False
```

Apply this in every local model adapter:

```text
core/services/chat_service.py
core/services/message/model_call.py
core/services/model_runtime.py
```

Do not use this fix globally for unrelated outbound requests; limit it to
local model loopback calls unless a wider policy is intended.

### 8.2 GPU/CUDA compatibility

Reference observation on the 6 GB RTX 3060 Laptop:

```text
CUDA error: device kernel image is invalid
llama-server process has terminated: exit status 0xc0000409
```

CPU fallback worked:

```text
OLLAMA_LLM_LIBRARY=cpu
```

This guide cannot assume a single global inference setting. The current
reference adapter uses the Ollama OpenAI-compatible `/v1` endpoint; an earlier
adapter sent `num_gpu: 0` and `num_ctx: 8192`. Confirm the behavior of the
SASES version you actually run: a separate Ollama Vulkan/CUDA test does not
prove SASES is using GPU acceleration. In the reference run the GPU was
detected by CUDA, but `/api/ps` reported `size_vram=0`; no conclusion about
Qwen GPU inference or full-chain productivity should be drawn from hardware
detection alone.

Before changing to GPU:

1. Validate the Ollama binary, driver, CUDA/Vulkan runtime, and model in
   isolation.
2. Run the same direct `/api/generate` test with GPU enabled.
3. Remove `num_gpu: 0` only in a deliberate test branch.
4. Re-run `/models/{id}/test` and `/agent/chat`.
5. Compare latency, VRAM, and correctness.

Do not silently change drivers or kill the serving process without a rollback
plan.

### 8.3 Temporary Ollama process dies

A temporary PowerShell process is not a deployment. Use the installed Ollama
service/application, or a real supervisor. Confirm after a reboot and after
closing the terminal that the model API remains reachable.

### 8.4 Model-name mismatch

The SASES `model_name` must exactly match the Ollama tag. The most useful
troubleshooting command is:

```powershell
ollama list
```

A 400 with an otherwise healthy Ollama usually means this mismatch.

### 8.5 Wrong SASES root or wrong user

Historical installations had multiple SASES directories and identities. Before
model verification, confirm:

```text
Which directory is the running SASES backend?
Which user JWT is the browser/script using?
Which user owns the local model_configs row?
Which node identity is the worker?
```

Testing user 1 while the model belongs to a different user produces
`no .test-model-btn`, empty model lists, or 401/404 errors. Verify the user and
the active backend first.

### 8.6 Stale 401 sessions

A valid-looking old JWT can return 401 after a user record is removed or a
database is migrated. SASES should clear stale session state and require login
again. For API-key/model management verification, create a fresh temporary
account or re-login before diagnosing the provider.

### 8.7 Default chat bypasses the local model

Older SASES code selected only API-key models for the default agent. If
`/agent/chat` without `agent_id` ignores a local model, verify that the
primary-agent resolution path is installed and that
`user_settings.primary_agent_id` points to the local model.

### 8.8 3B tool/JSON stability

A 3B model may produce unstable tool-call JSON. Passing a simple chat test and
passing a full agent/tool loop are different acceptance levels. Use the local
model for low-risk execution/chat first; validate structured output and tool
calls separately.

Reference observation (SASES agent loop, primary local model):

```text
file_read step 1: ok=true, tool executed
run_python step 1: ok=true, tool executed
next local-model turn: HTTP 400
  {"error":"Value looks like object, but can't find closing '}' symbol"}
task result: status=error, steps=2
```

So the reference deployment proves **tool invocation** but not yet a
**successful end-to-end tool task**.

Control run: the same task through the **API-key model** completed:

```text
file_read step 1: ok=true
status=ok
final content returned
```

Trying the local model through the OpenAI-compatible `/v1` endpoint did not
remove the 400. That isolates the failure to the local Qwen/Ollama tool-call
path, not to the shared SASES agent tool loop. Use the API-key model for tool
execution until a tool-capable local model is validated; do not add a per-model
workaround to the shared agent loop.

A later reference run with the same Qwen model produced a different failure:
the strict SASES agent loop returned HTTP 502 from
`http://127.0.0.1:11434/v1/chat/completions` with an empty response body.
The model test and a fast, tool-free task still succeeded. Root and child runs,
with and without tools, reproduced the 502. The exact cause was not established;
it was not fixed by changing `num_ctx`, restarting the model, disabling
runtime context, or switching a CPU model alias. Treat Qwen2.5-3B as a
chat/model-test deployment, not as a validated productivity model for the
strict agent loop.


### 8.9 Cross-node assumptions

A local model configured on a worker is not automatically callable from every
SASES server or node editor. Verify which node hosts Ollama and which SASES
backend executes the node/agent. Cross-node model routing must be tested
separately; do not infer it from a successful `/models/list`.

## 9. Acceptance checklist

- [ ] Ollama starts through a managed service after reboot.
- [ ] `ollama list` contains the exact model tag.
- [ ] Direct `/api/generate` returns a known marker.
- [ ] SASES `/models/list` contains a `model_type=local` entry.
- [ ] Model test returns `ok:true`.
- [ ] `/agent/chat` with the local model ID returns the expected marker.
- [ ] API-key model and local model use the same chat selection path.
- [ ] Model management UI test succeeds as the owning user.
- [ ] No HTTP proxy intercepts `127.0.0.1:11434`.
- [ ] CPU path is verified before enabling an experimental GPU path.
- [ ] `GET /api/ps` is checked for `size_vram`; a CUDA detection alone is not
      proof that SASES inference is using GPU memory.
- [ ] A Qwen strict agent-loop failure (for example HTTP 502) is recorded as
      an unresolved limitation, not reported as completed productivity.
- [ ] 401/400/502 failures have actionable UI/API errors.
- [ ] No API key, JWT, password, or private topology appears in logs/docs.

## 10. Public GitHub publication boundary

Publish:

- This generalized guide.
- Redacted deployment scripts using placeholders.
- Model/version compatibility notes.
- Generic test commands and expected responses.
- License and attribution links for Qwen and Ollama.

Do not publish:

- `.env`, `users.db`, backups, tokens, JWTs, API keys, WireGuard configs,
  private keys, node manifests, or screenshots containing account IDs.
- Private hostnames/IPs, internal node topology, user names, or SASES IDs.
- Raw internal operation history containing credentials or private routes.
- Model weights, unless the model license explicitly permits redistribution.

A public guide should use placeholders such as:

```text
<SASES_HOST>
<WORKER_HOST>
<LOCAL_MODEL_ID>
<SASES_USER_JWT>
```

and never real values from a private installation.
