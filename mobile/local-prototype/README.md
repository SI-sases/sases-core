# SASES Local Prototype

Isolated Android local-runtime prototype. It does not modify the production APK.

## Stage 0 — verified

```text
Chaquopy 16.1.0
Python 3.12.7
TextView activity
local HTTP /health
HTTP 200
```

## Stage 1 — local node editor

```text
Chaquopy 17.2.0
MainActivity runs Python in the main process
LocalWebActivity runs WebView in a separate :web process
WebView opens http://127.0.0.1:8765/local_boot.html
```

Local H5 assets:

```text
node_editor.html
chat_envelope.js
chat_message.js
chat.css
sample.png
```

## Stage 2 — SQLite graph storage

```text
node_graphs
node_graph_versions
```

## Stage 3 — real SASES core integration

Vendored real core subset:

```text
core/db.py
core/quiet.py
core/services/node_graph_service.py
core/services/node_catalog_service.py
core/services/node_spec_service.py
core/services/node_asset_store.py
core/services/scene_object_service.py
```

`local_core.py` sets `SASES_DB_PATH` to the app-private database, runs
`core.db.init_db()`, initializes the real services, and delegates node graph
and scene endpoints to them.

## Stage 4 — local 3D node execution

Added real services:

```text
core/services/geometry_service.py
core/services/node_job_service.py
```

`local_core.py` implements a local runner subset:

```text
si.3d.box / si.3d.import / si.3d.image / si.3d.transform / si.3d.export / si.3d.render
si.output
si.task
```

Runtime tables:

```text
node_graph_runs
node_graph_results
node_jobs
node_artifacts
```

Verified si.3d.box:

```text
run_id = run_43d8a378ebe66f54
status = completed
box_bb67a5fcdd36470c.stl -> 2435 bytes, 12 triangles
GET /artifacts/box_bb67a5fcdd36470c.stl -> HTTP 200
```

## Stage 5 — Pillow / si.3d.image

Python 3.13 runtime was added because Chaquopy 17.x Python 3.14 has very few
Android wheels. Installed:

```text
Chaquopy 17.2.0
Python 3.13.16 (runtime)
Python 3.13.17 (buildPython at D:\Android\Python313)
Pillow 11.0.0
```

Pillow 13.0.0 was not available for the Chaquopy Python 3.13 index; 11.0.0 is
the available version and is pinned in `app/build.gradle`.

Verified si.3d.image:

```text
graph = g_c1fd873f1e088aaf
run_id = run_5b2d1a068a7d7c65
input = files/www/static/sample.png
status = completed
si.3d.image -> image_d29c461912cc4bc0.stl
triangles = 1152
bytes = 220563
GET /artifacts/image_d29c461912cc4bc0.stl -> HTTP 200, 220563 bytes
```

## Stage 6 — MediaCodec video render

`si.3d.render` no longer depends on an FFmpeg executable in the Android APK.
`local_video.py` generates Pillow frames and calls the Java
`LocalVideoEncoder` (`MediaCodec` + `MediaMuxer`) to encode an H.264 MP4.
The real `geometry_service._render_stl_video` is monkey-patched to this local
implementation during prototype initialization.

Verified:

```text
graph = g_48537cb4a7f9f94d
run_id = run_69a519761c21677a
status = completed
si.3d.box -> box_e99d73800f754d7a.stl
si.3d.render -> render_eb89252d502246bd.mp4
  160x160, 4 frames, 2 fps, 10506 bytes
GET /artifacts/render_eb89252d502246bd.mp4
  HTTP 200, Content-Type video/mp4, 10506 bytes
MP4 header: ftyp mp42 / moov
```

## Stage 7 — local image nodes

Added the real `core/services/image_edit_service.py` and local runner branches:

```text
si.image.load
si.image.crop
si.image.resize
si.image.adjust
si.image.mask
si.image.composite
si.image.layer
si.image.export
```

The service artifact output is redirected to the app-private artifacts directory.

Verified image chain:

```text
graph = g_e2a09959e4322474
run_id = run_216d99d15534039e
status = completed

si.image.load  sample.png
si.image.crop  16x16, 91 bytes
si.image.resize 32x32, 128 bytes
si.image.export 128 bytes
si.image.output final result
```

PNG artifacts are served with `Content-Type: image/png`.

## Stage 8 — local user / conversation / message core

Reused real modules:

```text
core/services/user_service.py
core/services/message/conversations.py
```

Local API:

```text
GET  /local/identity
GET  /auth/me
GET  /messages/conversations
POST /messages/conversations
GET  /messages/conversations/{id}/messages
POST /messages/conversations/{id}/messages
```

A local user is seeded when the DB is empty:

```text
id=1
username=local
sases_id=local
credits=0
```

A default conversation is seeded:

```text
id=1
title=本地会话
```

Verified on the D-drive AVD:

```text
GET /local/identity -> user id=1, sases_id=local
GET /messages/conversations -> 本地会话
POST /messages/conversations/1/messages
  content=本地消息 UTF8 验证
GET after force-stop and restart
  -> both messages persisted
```

No model/agent reply is generated yet; this stage is local core data only.

## Stage 9 — local SASES main H5

Packaged the minimal main H5 assets:

```text
static/app.html
static/dist/app.min.js
static/css/*.css
static/modules/pinyin-pro.js
static/modules/qrcode.min.js
static/modules/api_pill.js
static/manifest.json
static/favicon.svg
static/apple-touch-icon.png
```

Added `/local_app.html` boot page. It writes local session storage and opens
`/static/app.html`. The WebView now loads the main SASES H5 page.

Verified on the D-drive AVD:

```text
PAGE_FINISHED http://127.0.0.1:8765/static/app.html
PAGE_TEXT_LATE:
  Messages
  本
  本地会话
  我: 本地消息 UTF8 验证
  Agents / Discover / Me
```

Added minimal local compatibility routes for H5 boot:

```text
/group/list
/messages/protocol
/tools/capsules
/devices/identity
/agents/primary
```

The main H5 Discover/Me menu contains the node editor entry; the local
`/static/node_editor.html` remains available.

Missing H5 APIs still return stubs/errors; model/agent calls and a complete
local SASES UI are not implemented yet.

## Stage 10 — local auth / JWT

Reused real modules:

```text
core/security.py
core/auth_service.py
core/services/api_key_service.py
```

Chaquopy packages:

```text
python-jose
passlib
bcrypt
```

Local endpoints:

```text
POST /token
POST /auth/login
POST /auth/register
GET  /auth/me
GET  /local/identity
```

Local fixed token `local` remains valid for the offline local H5 boot and maps
to user 1.

Verified on the D-drive AVD:

```text
POST /auth/register username=authtest -> user 2 + JWT
POST /token username=authtest -> JWT
GET /auth/me Bearer <JWT> -> user 2
GET /auth/me Bearer local -> user 1
```

The local H5 still loads with the local token.

## Stage 11 — local model chat path

Reused real `core/services/chat_service.py` and added `httpx` to Chaquopy.

Local model endpoints:

```text
GET  /models/list
POST /models/local
POST /models/api-key
POST /messages/stream
POST /messages/send
```

The local chat path:

```text
H5 /messages/stream
  → local_core.chat_reply
  → store user message
  → chat_service.call_default_agent_chat
  → model_config (local Ollama or API provider)
  → store assistant message
  → return assistant_reply
```

Verified with a host-side mock Ollama service, not a real model:

```text
adb reverse tcp:11434 tcp:11434
POST /models/local
  node_url=http://127.0.0.1:11434
  model_name=mock
POST /messages/stream
  conversation_id=1
  content=hello local model via reverse
HTTP 200
assistant_reply=MOCK_LOCAL_REPLY: hello local model via reverse
```

A local model config pointing at `10.0.2.2:11434` failed with
`All connection attempts failed`; the reverse port mapping was required for
this emulator. Real model provider credentials are not configured in this
environment, so real model quality/reply behavior remains unverified.

## Stage 12 — H5 Agents / Me local API coverage

Added local endpoints:

```text
GET /agents/list
GET /agents/primary
GET /user/profile
GET /user/personality
GET /onboarding/status
```

Agents are derived from the local `model_configs` table and expose the
selected primary agent. Local H5 now reloads and displays:

```text
PAGE_TEXT_LATE:
  Messages
  本地会话
  AI: MOCK_LOCAL_REPLY: hello local model via reverse
  Agents / Discover / Me
```

Verified endpoints:

```text
GET /agents/list -> local model agents, is_primary=true
GET /agents/primary -> primary model agent
GET /user/profile -> local user
GET /models/list -> local model configs
GET /onboarding/status -> completed=true
```

The mock model is still a host-side test model; no real provider credential
is present.

## Stage 13 — local Wisdom Space data API

Reused real `core/services/wisdom_space_service.py`.

Local endpoints:

```text
GET /wisdom-space/nodes
GET /credits/balance
GET /yunchong/tasks
GET /yunchong/refresh-info
GET /scene/objects
```

Verified on the D-drive AVD:

```text
GET /wisdom-space/nodes -> local model agents as nodes
GET /credits/balance -> balance=0, credits=0
GET /yunchong/tasks -> tasks=[]
GET /yunchong/refresh-info -> next_refresh_seconds=900
GET /scene/objects -> local node graph scene objects
```

The H5 main page still loads with local session and assistant message. The
local Wisdom map endpoint data is available; the Discover map UI itself has not
been visually regression-tested in this round.

## Stage 14 — local si.agent / si.subagent node execution

`local_core.py` now executes:

```text
si.agent
si.subagent
```

Both use the real `chat_service` and the selected local model config. The
default model config is the DeepSeek API model configured on the D-drive AVD.

Verified on `sases_android35` with a real DeepSeek call:

```text
graph = g_b8053a0f8f3a4dec
run_id = run_454e92837a86968c
status = completed

si.agent -> NODE_###OK
si.output -> final = NODE_###OK
```

Allowed node ids were added to the local node catalog assets:

```text
si.agent
si.subagent
```

The real-model credential remains only in the AVD app database, not in the
production APK or repository.

## Stage 15 — local node workspace publish

Added real modules:

```text
core/services/node_workspace_service.py
core/services/node_identity_service.py
core/services/node_manifest_projection_service.py
core/node_identity.py
core/node/identity.py
```

Added Chaquopy package:

```text
cryptography
```

Local API:

```text
POST /node-workspace/graphs/{gid}/publish
POST /node-workspace/graphs/{gid}/unpublish
GET  /node-workspace/info
```

The local node identity is generated in the app-private workspace and the
manifest is signed with the node Ed25519 key. Verified on the D-drive AVD:

```text
graph = g_b8053a0f8f3a4dec
publish result:
  node_uid = u.local.g_b8053a0f8f3a4dec
  title = Agent节点验证
  version = 1
  node_id = node_82adebeee15c
  signature present
  published path = files/node_workspace/local/published/...

GET /node-graphs/{gid}
  status = published
```

The publish path is local; Hive node manifest push and Wisdom directory push are
not configured in this prototype and are caught as best-effort.

## Stage 16 — real-phone verification

Verified the current prototype on the real phone (`f760289d`, vivo V1916A),
not only on the D-drive AVD.

Install and runtime:

```text
package: com.sases.localprototype
APK: 65,985,818 bytes
install: Success
health: {"ok": true, "runtime": "python", "python": "3.13.16",
         "platform": "Android-10-aarch64-64bit", "db": true,
         "counts": {"node_graphs": 1, "node_graph_versions": 1}}
processes: main + :web alive
crash buffer: empty
```

Real DeepSeek API configuration and chat:

```text
POST /models/api-key -> 200
model: DeepSeek API (local agent)
provider: deepseek
model_type: api
model_name: deepseek-chat
is_primary: true

POST /messages/stream -> 200
assistant_reply: PHONE_OK
mode: local
model_called: true
```

Real DeepSeek agent-node execution:

```text
graph: g_3351ce1ee9eb6e82
run_id: run_baafabbc8530ce03
status: completed
si.agent ok: true
si.agent result: PHONE_<em>AGENT</em>_OK
si.output final: PHONE_<em>AGENT</em>_OK
```

This confirms the physical-phone path:

```text
phone local HTTP server
  -> real chat_service
  -> DeepSeek API
  -> local node runner / si.agent
  -> si.output
```

The client still stores the API key in the app-private local database; no
credential was printed and no credential was added to source control.

## Stage 17 — frontend MIME and launcher-icon alignment

Real-phone symptom after installing the current APK:

```text
HTML loaded, but all CSS and layout were missing;
the UI appeared as raw unstyled buttons and text.
```

Root cause:

```text
/static/css/*.css was served as application/octet-stream
instead of text/css
```

The WebView correctly refused to apply CSS with the wrong MIME type. HTML,
CSS, JS, favicon and apple-touch-icon files were present on the phone.

Fix:

```text
local_server.py static handler:
  .css       -> text/css; charset=utf-8
  .js/.mjs   -> application/javascript; charset=utf-8
  .svg       -> image/svg+xml
  .png/.jpg  -> image/png, image/jpeg
  .json      -> application/json; charset=utf-8
  fonts/audio/video -> matching MIME types
```

The Android manifest also had no `android:icon`. The H5
`apple-touch-icon.png` was used to generate:

```text
res/mipmap-mdpi/ic_launcher.png
res/mipmap-hdpi/ic_launcher.png
res/mipmap-xhdpi/ic_launcher.png
res/mipmap-xxhdpi/ic_launcher.png
res/mipmap-xxxhdpi/ic_launcher.png
```

Manifest now declares the launcher and round icon.

Verified on the real phone:

```text
GET /static/css/variables.css -> 200 text/css; charset=utf-8
GET /static/css/base.css      -> 200 text/css; charset=utf-8
GET /static/css/layout.css    -> 200 text/css; charset=utf-8
GET /static/css/chat.css      -> 200 text/css; charset=utf-8
GET /static/apple-touch-icon.png -> 200 image/png
GET /static/favicon.svg       -> 200 image/svg+xml

UI restored to the styled chat list with bottom tabs.
Launcher now shows the SASES icon for com.sases.localprototype.
```

Known non-blocking missing H5 links:

```text
/static/modules/main.js   legacy modulepreload; app.min.js still renders
/static/downloads/sases.zip  desktop-download link target
```

These do not block the local UI.

## Stage 18 — Wisdom Space assets and desktop sync investigation

The real-phone Wisdom Space was not a blank page; it rendered the local
scene nodes (`3d.box`, `output`, `agent`) but had no desktop data.

Missing H5 assets were copied into the APK:

```text
static/assets/sases-logo-transparent.svg
static/assets/wisdom/users/*.webp
static/assets/wisdom/users/manifest.json
```

Verified on the real phone:

```text
/static/assets/sases-logo-transparent.svg -> 200 image/svg+xml
/static/assets/wisdom/users/manifest.json -> 200 application/json
```

The map now shows the SASES center logo and the demo explorer avatars.

Data source finding:

```text
Desktop local DB:
  node_graphs=20
  scene_objects=54
  node_manifests=4
  owner=sases_199btdll

Phone local DB:
  only the phone's local graph scene nodes
  owner=local
```

The current sync boundaries are:

```text
Hive SYNC_TABLES:
  credit_accounts, credit_ledger, transactions, contribution_log,
  groups, group_messages, user_device_directory, user_profile_directory

Not replicated:
  node_graphs, node_assets, node_manifests, scene_objects

node_workspace publish:
  writes a signed manifest and optionally posts it to a central Wisdom
  directory (/directory/manifest); the map does not read that directory.

H5 Wisdom map:
  reads /scene/objects from the current server plus local yunchong tasks.

Phone local prototype:
  no HZ account, no wisdom_hub_url, no wisdom_directory_client module.
```

Therefore desktop scene objects do not currently sync to the phone local
prototype. A sync design must decide between:

1. Shared HZ account/backend so both clients read the same scene store.
2. Local-first replication of graph + scene objects through Hive events or a
   signed snapshot endpoint.
3. Manual/periodic signed snapshot export/import between desktop and phone.

Added H5 cleanup:

```text
title: SASES
removed legacy /static/modules/main.js modulepreload
removed dead /static/downloads/sases.zip desktop download button
```

The real phone was renamed to display name `SASES`; the old remote shell
(`com.sases.mobile`) was removed from that phone after APK backup.

## Stage 19 — signed Wisdom scene snapshot sync (v1)

Implemented the first local-first desktop → phone sync path:

```text
desktop: core/services/wisdom_snapshot_service.py
desktop route: GET /wisdom-space/snapshot/export
phone route: POST /wisdom-space/snapshot/import
```

Snapshot contents:

```text
schema: sases-wisdom-snapshot-v1
source_owner_sases_id
created_at
graphs: graph_uid/name/status/version + full graph JSON
scene_objects: visible_in_wisdom scene projections
```

The snapshot is signed by the desktop node identity using Ed25519. The phone
verifies the canonical snapshot signature before importing. It imports both
scene objects and full graph JSON under the phone's `local` owner. Custom node
assets are not imported yet, so a desktop graph using an unknown custom node
type may render as an unknown node in the editor, but the graph and map labels
are stored.

Verified with the desktop local account `sases_199btdll`:

```text
desktop exported:
  node_id = local-assistant
  graphs metadata = 8
  visible scene objects = 24
  signature verified = true

phone imported:
  scenes_inserted = 0
  scenes_updated = 24
  graphs_inserted = 8
  graphs_updated = 0

repeat import:
  scenes_inserted = 0
  scenes_updated = 24
  graphs_inserted = 0
  graphs_updated = 8

tampered snapshot:
  HTTP 400 signature invalid

phone scene count:
  28 (4 local + 24 desktop)

phone graph count:
  10 (2 local + 8 desktop)
  desktop graph g_c0b9e1b7622b76a4 readable

phone first 4 map nodes:
  sases_199btdll custom node
  3d.box
  3d.export
  3d.box
```

The phone map now displays desktop scene labels. Mobile still shows only the
first 4 scene objects by design (`renderSceneObjects` mobile slice), so the
remaining desktop scene objects are stored but not all are visible at once.

This is a one-shot snapshot sync. Continuous sync (Hive event replication) is
the next stage.

## Stage 20 — continuous signed snapshot pull and trust pinning

The phone now has a configurable sync source and a background polling loop.

Desktop routes:

```text
GET /wisdom-space/snapshot/export     (JWT)
GET /wisdom-space/snapshot/sync       (X-SASES-Wisdom-Sync-Token)
```

Phone routes:

```text
POST /wisdom-space/sync/source
GET  /wisdom-space/sync/status
POST /wisdom-space/sync/run
POST /wisdom-space/snapshot/import
```

Sync source storage:

```text
wisdom_sync_sources (single row)
  url
  token_encrypted (base64 via existing security helper)
  owner_sases_id
  interval_seconds
  enabled
  last_sync_at / last_status / last_error / last_result
```

Trust pinning:

```text
first snapshot node is stored in wisdom_sync_trust
later snapshots must use the same node_id + public_key
```

Verified with a temporary desktop snapshot endpoint over adb reverse:

```text
source interval: 5 seconds
source token required
first poll: status ok, scenes_updated=24, graphs_updated=8
trusted_node_id: local-assistant

changed snapshot (scene x + 100):
  phone x changed from 267.1214 to 367.1214 after polling
  last_status=ok

cleanup:
  source disabled
  temporary reverse removed
  original snapshot restored and re-imported
  final x restored to 267.1214
```

This is continuous **snapshot pull**, not yet Hive event replication. The phone
still needs a configured source URL/token.

## Stage 21 — mobile Wisdom sync settings UI

Added local H5 extension:

```text
static/local_wisdom_sync.js
```

It injects a `智维同步` entry into the existing `我的 → 设置` page without
modifying the bundled `app.min.js`.

The page exposes:

```text
desktop sync URL
sync token (blank keeps the existing token)
owner sases_id
interval seconds
save and enable
sync now
disable
clear source
reset trusted node
```

It uses the local phone APIs:

```text
GET  /wisdom-space/sync/status
POST /wisdom-space/sync/source
POST /wisdom-space/sync/run
POST /wisdom-space/sync/source/clear
POST /wisdom-space/sync/trust/reset
```

Verified on the real phone:

```text
settings entry appears
sync page opens
status card renders configured/disabled state
URL, owner, interval, token state, last sync, last error and result are shown
```

After verification the temporary test source was cleared:

```text
POST /wisdom-space/sync/source/clear
status = {"configured": false, "enabled": false}
```

Trust reset was also verified:

```text
reset trust -> trusted []
re-import snapshot -> trusted_node_id=local-assistant
```

Token storage remains the existing local security helper (base64) for now;
production should move it to Android Keystore/secure storage.

## Stage 22 — custom node asset sync

Extended the signed snapshot with desktop custom node assets:

```text
snapshot.node_assets
  node_uid
  scope / title / visibility / version
  content_hash / signature / availability / published
  node_type / config_json / locked / editable / derived_from
```

Export filters assets owned by the source `sases_id`; official assets stay
local on each side. Phone import maps them to the local owner and inserts them
into `node_assets`.

The phone `/node-assets` endpoint now merges:

```text
static H5 node definitions
+ local node database assets
```

Verified on the real phone:

```text
assets_inserted = 4
node-assets total = 53
desktop custom assets = 4
  u.sases_199btdll.g_2aea8e024590e8ef
  u.sases_199btdll.g_50bf9069ab66f2ab
  u.sases_199btdll.g_915cf001cc686310
  u.sases_199btdll.g_b38e150d83e2ab96
```

The custom node definitions are now visible to the local node editor in
addition to the synced graph JSON and scene projection.

## Stage 23 — revision and conditional pull (B1)

Added a stable signed snapshot revision:

```text
snapshot.revision = sha256(canonical snapshot data, excluding revision/created_at)
```

Desktop sync route:

```text
GET /wisdom-space/snapshot/sync
ETag: "<revision>"
supports If-None-Match
returns HTTP 304 when the revision is unchanged
```

Phone sync source now stores:

```text
last_revision
```

The polling thread sends `If-None-Match: <last_revision>`. On 304 it records
`last_status=not_modified` and skips the import. On a new revision it imports
the signed snapshot.

Verified with the temporary desktop endpoint:

```text
first changed revision:
  imported new revision
  scene x changed 267.1214 -> 367.1214

next unchanged poll:
  last_status = not_modified
  last_result = {"unchanged": true}

cleanup:
  source cleared
  original snapshot restored and imported
  scene x restored to 267.1214
  last_status after clear has no configured source
```

This reduces redundant imports during polling. It is still HTTP pull-based; a
true Hive event / push transport remains the next stage.

## Stage 24 — long-poll event wait

The desktop sync endpoint now supports:

```text
GET /wisdom-space/snapshot/sync?wait_seconds=<0..25>
```

Behavior:

```text
revision changed or no If-None-Match -> HTTP 200 + signed snapshot
revision unchanged, wait_seconds > 0 -> hold the request until change or timeout
timeout -> HTTP 304
```

The phone polling thread now appends `wait_seconds` derived from the configured
interval (5–25 seconds), so unchanged revisions are held as a long-poll instead
of immediately re-fetching every tick.

Verified against the real local desktop app server:

```text
GET /wisdom-space/snapshot/sync
  200, ETag present

same revision + wait_seconds=3
  304 after 3.19 seconds

phone source configured against the real desktop route over adb reverse:
  first pull -> last_status=ok
  last_revision stored
  sync source cleared after test
```

This is event-wait over HTTP, not a Hive peer/event transport. The current
phone still pulls; a desktop push or Hive event replication remains.

## Stage 25 — Hive snapshot event feed and cursor

Added a real Hive event type:

```text
aggregate_type = wisdom_snapshot
aggregate_id   = source sases_id
event_id       = wisdom_snapshot:<owner>:<revision>
idempotency_key = same as event_id
```

Desktop event feed:

```text
GET /wisdom-space/snapshot/events?owner=...&after=<cursor>&wait_seconds=...
X-SASES-Wisdom-Sync-Token required
```

Behavior:

```text
current signed snapshot is written as a wisdom_snapshot Hive event
event is written into hive_events and hive_outbox
same revision is idempotent
phone polls events after cursor
new event -> phone imports its signed payload
no event within wait -> empty events / not_modified
```

Phone source now supports event mode when the source URL contains
`/snapshot/events`:

```text
last_event_cursor stored in wisdom_sync_sources
after=<last_event_cursor> appended to polling request
event response -> latest event payload imported
empty event response -> not_modified
```

Verified against the real local desktop server:

```text
GET /wisdom-space/snapshot/events
  event count = 1
  cursor = 13
  event_id = wisdom_snapshot:sases_199btdll:<revision>
  payload contains signed snapshot

phone source:
  first event poll -> last_status=ok
  last_event_cursor=13
  next poll -> last_status=not_modified
  no duplicate import

cleanup:
  source cleared
  reverse/forward removed
  desktop test server stopped
```

This is a Hive event record plus event-cursor consumer. It is not yet a
full Hive peer on the phone: `hive_event_service.enqueue` is used for the
outbox, but a phone-side Hive node/subscription and peer-to-peer dispatch are
still required for a true push transport.

## Stage 26 — Android Keystore token storage

Sync tokens are no longer stored as plain/base64 text in the app database.

Added:

```text
app/src/main/java/com/sases/localprototype/SecureStore.java
```

Implementation:

```text
AndroidKeyStore
AES/GCM/NoPadding
random IV
key alias: sases-local-wisdom-sync-token
ciphertext format: v1:<base64-iv>:<base64-ciphertext>
```

Python bridge:

```text
_secure_encrypt()
_secure_decrypt()
```

Legacy values without the `v1:` prefix still use the previous base64 helper,
so existing test data remains readable.

Verified on the real phone:

```text
configure source with token
background sync pulls snapshot
token decrypts successfully
status -> not_modified
source cleared afterward
current configured=false enabled=false
```

This improves token-at-rest security; the phone still does not have a full
Hive peer/subscription implementation.

## Stage 27 — phone Hive event receiver

Added a minimal local Hive-compatible listener on the phone:

```text
hive_receiver.py
bind: 0.0.0.0:8766
POST /hive/sync/event
```

Only `aggregate_type=wisdom_snapshot` is processed. Other event types return
`{"ignored": true}`. The event payload must contain a signed snapshot envelope;
the existing signature verification and trust-node pinning are applied before
import.

Verified with adb forward from the host to the phone:

```text
POST http://127.0.0.1:18766/hive/sync/event
aggregate_type = wisdom_snapshot
payload = signed snapshot envelope

HTTP 200
imported:
  source_node_id = local-assistant
  trusted_node_id = local-assistant
  scenes_updated = 24
  graphs_updated = 8
  assets_updated = 4
```

The desktop Hive outbox can target this endpoint when the phone is configured
as a Hive peer, but the phone still lacks:

```text
Hive node identity/election
bidirectional peer protocol
event sender/dispatcher
address registration/discovery
```

So this is an inbound Hive event receiver, not a full Hive node yet.

## Stage 28 — desktop-initiated Hive push

Added a desktop push watcher and peer registry:

```text
core/services/wisdom_push_service.py
```

Desktop route:

```text
POST /wisdom-space/snapshot/peer
POST /wisdom-space/snapshot/peer/remove
X-SASES-Wisdom-Sync-Token required
```

Peer registry:

```text
wisdom_push_peers
url
owner_sases_id
last_sent_revision
last_push_at
last_error
enabled
```

Watcher behavior:

```text
every 5 seconds
  export current signed snapshot for each peer owner
  compare revision with last_sent_revision
  if changed:
    record + enqueue wisdom_snapshot Hive event
    directly POST the Hive event to the peer's /hive/sync/event
    update last_sent_revision on success
```

Verified on the real phone with a host-forwarded Hive receiver:

```text
peer registered: http://127.0.0.1:18766 -> phone 8766

initial desktop scene X = 267.1214
desktop change scene X + 50:
  phone X = 317.1214

restore desktop scene X:
  phone X = 267.1214
```

This is now desktop-initiated event push to the phone receiver. The phone is
still not a full Hive node (no election/peer discovery/outbound sender); its
receiver accepts signed `wisdom_snapshot` events.

## Stage 29 — automatic Hive peer registration from phone

The phone sync settings now include:

```text
本机 Hive 接收 URL
```

When saving a sync source with a push URL, the phone automatically calls:

```text
POST <desktop-base>/wisdom-space/snapshot/peer
```

with the saved sync token and `{url, owner_sases_id}`. The desktop then
registers the phone receiver and its background watcher pushes snapshot events
to it.

Verified:

```text
phone sync source configured with:
  event URL: /wisdom-space/snapshot/events
  push_url: http://127.0.0.1:18766
  token present

desktop push_registration:
  ok=true
  url=http://127.0.0.1:18766
  owner=sases_199btdll

sync source cleared afterward
peer remained registered
desktop scene changed:
  phone X 267.1214 -> 317.1214 by Hive push
desktop scene restored:
  phone X 317.1214 -> 267.1214

test peer removed from wisdom_push_peers
desktop test server stopped
phone sync source configured=false enabled=false
```

This makes push setup automatic from the phone settings page. The phone still
lacks full Hive peer election/discovery/outbound event sender. Mobile full Hive
node remains out of scope v1.

## Stage 30 — Keystore for model API keys

The phone's `core/security.py` now delegates `encrypt_api_key` /
`decrypt_api_key` to the Android Keystore helper when running on Android.

New model keys are stored as:

```text
v1:<base64-iv>:<base64-ciphertext>
```

Old base64 values remain readable for existing model configurations.

`local_core.save_api_model` now uses `_secure_encrypt()`.

Verified on the real phone with the existing DeepSeek configuration:

```text
POST /models/api-key -> 200
POST /messages/stream -> 200
assistant_reply = PHONE_OK
model_called = true
```

This verifies chat_service can decrypt a Keystore-protected model key.

## Stage 31 — mobile Hive boundary

Per the Hive foundation, mobile full node is explicitly out of scope for v1.
The phone therefore keeps:

```text
light Hive event receiver
desktop-initiated Hive push
restartable push peer registration
signature + trust-node verification
Keystore for sync tokens and model API keys
```

It does not participate in Hive election, peer discovery, or outbound event
fan-out. Those remain future work / out of scope for this local prototype.

Cleanup:

```text
test peer removed from wisdom_push_peers
adb forward removed
desktop test server stopped
phone sync source remains unconfigured
```

## Stage 32 — local music node verification

Verified the local music runner on the real phone:

```text
graph = g_b49c2a1d84fa2adf
si.music.score
  -> si.music.synth
  -> si.output
```

Result:

```text
run_status = completed
sin score tempo 120, pitch 69, duration 1
numpy synthesis via local music_service
WAV bytes = 44,144
frames = 22,050
sample_rate = 44,100
artifact_id = art_f449f9f7d0886ee1
```

Artifact download:

```text
GET /artifacts/music_479263308a71a24d.wav
HTTP 200
44,144 bytes
```

This completes the local `si.music.*` execution path. The remaining local node
runner gaps are media nodes (Android FFmpeg/video path) and tool nodes.

## Stage 33 — push peer cleanup on disable/clear

Disabling or clearing a phone sync source now also calls the desktop:

```text
POST /wisdom-space/snapshot/peer/remove
```

Behavior:

```text
save/disable source -> register or unregister phone push peer
clear source       -> unregister phone push peer and delete source row
```

Verified:

```text
configured source with push_url
disable -> push_unregistration ok
desktop wisdom_push_peers count = 0

clear  -> configured=false enabled=false
         push_unregistration ok
```

This prevents an orphaned desktop watcher from continuing to push after the
phone has stopped or removed its sync source.

## Stage 34 — local node workspace API coverage

Added local server endpoints backed by `node_workspace_service`:

```text
GET /node-workspace/manifests
GET /node-workspace/manifests/{node_uid}
GET /node-workspace/recommend
GET /node-workspace/content/{node_uid}
GET /node-workspace/public-content/{node_uid}
GET /node-workspace/availability/{node_uid}
```

Verified on the real phone:

```text
manifests -> 200, 4 imported published assets
recommend -> 200, local items
manifest/{uid} -> 200
availability/{uid} -> 200
content/{uid} -> 409 (no published snapshot for that imported asset)
```

The remaining content gap is expected: imported node assets carry manifests
but do not yet have matching local published graph snapshots. The content API
can serve local graphs that have been published with a manifest snapshot.

## Stage 35 — Android native media load and thumbnail

Added a Java helper:

```text
MediaInfo.java
  MediaMetadataRetriever
  probe(path)
  thumbnail(path, timeSeconds, width, output)
```

Local Python runner now supports:

```text
si.media.audio.load
si.media.video.load
si.media.video.thumbnail
```

These do not require FFmpeg. Media metadata is returned as:

```json
{
  "path": "...",
  "size": 1882,
  "duration": 1,
  "has_video": true,
  "has_audio": false,
  "streams": ["Video: video/mp4 160x120"]
}
```

Verified on the real phone:

```text
audio load:
  WAV 44,144 bytes, duration 1, audio/x-wav

video load:
  H.264 MP4 160x120, duration 1, video/mp4

video thumbnail:
  time 0.5s, width 160
  output artifact art_57c831c430145303
  format image
```

Still unsupported on Android without native FFmpeg/MediaCodec encoding:

```text
video trim / transcode / concat / export
video mux / extract audio / audio_to_video
audio trim / concat
si.tool nodes
```

## Stage 36 — shared H5 Wisdom map layout parity

The shared H5 map no longer uses mobile-only node culling or the mobile
radial layout. The phone now uses the same `sceneSlot` and node set as the
desktop browser.

Changed in `static/modules/discover.js` (then rebuilt into `app.min.js`):

```text
removed mobileWisdomRound / pickMobileActive / mobileMapSlot
removed mobile-only scene/user/task/facility/manifest/pet caps
all 14 static users render on phone
up to 24 scene objects render on phone
scene labels resolve from /node-assets title, fallback node_uid
initial camera fits spread nodes (minimum 0.20 scale)
mouse and touch pointer pan unified; pinch retained
mobile-only camera clamp removed
```

Real-phone verification:

```text
pointer: coarse = true
users = 14
scene objects rendered = 24
manifest nodes = 4
initial camera = translate(...) scale(0.21)
mouse pan before: translate(138.496px, 245.496px)
mouse pan after:  translate(208.496px, 290.496px)
```

Scene title resolution verified:

```text
media.video.thumbnail -> 视频缩略图
output                -> 最终输出
media.video.load      -> 视频加载
3d.box                -> 3D 立方体
3d.export             -> 3D 导出
```

Test graph scene nodes were hidden after backing up the phone database:

```text
scene_objects total = 41
visible_in_wisdom = 26
hidden test scenes = 15
backup = D:\SASES-Tasks\phone-local-clean-20261222-* 
```

The test graphs themselves were not deleted.

Known boundary:

```text
HZ public node-C currently serves the older bundle (same as pre-fix local)
HZ labels = 探索者 (not 玩家)
HZ data APIs require a user/read-only token (current local token returns 401)
The local phone uses the fixed shared bundle; HZ must receive the same bundle
before production parity is complete.
```

## Stage 37 — local scene visibility PATCH

Added the missing node-editor visibility endpoint to the local server:

```text
PATCH /scene/objects/{id}/visibility
body: {"field": "visible_in_wisdom", "value": true|false}
```

It delegates to the existing `scene_object_service.set_visibility` and
supports both `visible_in_wisdom` and `visible_in_editor`.

Verified on the real phone:

```text
object 40 show -> HTTP 200 visible_in_wisdom=true
object 40 hide -> HTTP 200 visible_in_wisdom=false
visible scene count = 26
```

This makes the node editor's existing "在智维空间显示" toggle functional on
the local phone.

## Stage 38 — read-only HZ data adapter

Added a phone-local, opt-in read-only HZ data layer.

Config endpoints:

```text
GET  /remote-hz/status
POST /remote-hz/config
POST /remote-hz/clear
```

Configuration is stored in the local SQLite table `remote_hz_sources`. The
HZ token is encrypted through the Android Keystore helper and is only reported
as `token_present`.

Allowed remote GET paths:

```text
/yunchong/tasks
/yunchong/refresh-info
/base/facilities
/pet/list
/credits/balance
/node-workspace/recommend
```

There is no generic path proxy and no write proxy. Non-GET methods are never
forwarded.

The phone settings page now contains:

```text
HZ URL
HZ 只读 Token
启用 HZ 只读
保存 HZ 设置
清除 HZ 设置
```

Verified with a local mock HZ on port 18001 and adb reverse:

```text
configured + enabled
credits = 20
tasks = 8
facilities = 4
pets = 4
manifests = 4
map: users=14 scenes=24 facilities=4 manifests=4 pets=4 tasks=8
```

Error path:

```text
wrong token -> proxy returns HTTP 401
status.last_error records the remote error
token value is not logged
```

After the test the mock config was cleared:

```json
{"configured": false, "enabled": false}
```

Real HZ requires a valid user/read-only Token. The currently available local
Wisdom token is not accepted by HZ APIs (401), so real HZ verification waits
for the correct token.

## Stage 39 — Media3 Transformer media nodes

Added AndroidX Media3 1.11.1:

```text
androidx.media3:media3-transformer:1.11.1
androidx.media3:media3-effect:1.11.1
androidx.media3:media3-common:1.11.1
```

`gradle.properties` now enables:

```text
android.useAndroidX=true
```

New Java adapter:

```text
LocalMediaTransformer.java
```

The existing media node contracts are reused; no FFmpeg binary is bundled and
no duplicate node definitions were introduced. `MediaInfo` remains the probe
and thumbnail implementation; `LocalVideoEncoder` remains the 3D frame encoder.

Implemented in the shared media runner:

```text
si.media.video.trim
si.media.audio.trim
si.media.video.transcode
si.media.video.export
si.media.video.extract_audio
si.media.video.concat
si.media.audio.concat
```

Transformer runs on a dedicated HandlerThread because Media3 requires a
Looper thread. List concatenation uses a Java ArrayList to cross the
Chaquopy boundary.

Real-phone verification with a 160x120 H.264 MP4 and a WAV:

```text
video.trim 0.2-0.7s -> 408,639 bytes MP4, artifact registered
video.transcode 80x60 10fps -> 417,158 bytes MP4
video.concat (same clip twice) -> 400,918 bytes MP4
audio.trim WAV 0-0.5s -> 408,421 bytes M4A
```

All four runs ended `completed` and returned artifact ids.

Still not covered by this adapter:

```text
arbitrary FFmpeg filters/formats
```

These remain explicit errors / future work; they do not silently fall back to
desktop FFmpeg.

## Stage 40 — Media3 audio mux and audio_to_video

Added the remaining Media3 node paths:

```text
si.media.video.mux_audio
si.media.audio_to_video
```

`mux_audio` uses two Media3 sequences (video-only + audio-only) in one
Composition. `audio_to_video` generates a black JPEG with the audio duration,
sets `MediaItem.Builder.setImageDurationMs`, builds a video sequence plus an
audio sequence, and exports MP4.

Real-phone verification:

```text
si.media.video.mux_audio
  sample MP4 + WAV -> 408,843 bytes MP4

si.media.audio_to_video
  WAV -> 160x120 black video at 10fps
  output 408,839 bytes MP4

si.media.video.extract_audio
  muxed MP4 -> 408,421 bytes M4A
```

All runs ended `completed` and registered artifact ids.

The Media3 test graph scene nodes were hidden again after verification; the
graphs themselves were kept.

## Stage 41 — Media3 audio concat and export regression

Additional real-phone verification:

```text
si.media.audio.concat
  two WAV clips -> 416,792 bytes M4A
  status=completed

si.media.video.export
  sample MP4 -> 417,679 bytes MP4
  status=completed
```

The audio concat path was corrected so audio-only inputs do not also remove
their audio track (`Audio and video cannot both be removed` was fixed by only
setting `removeAudio` for non-audio-only video concat).

Media3 test graph scene nodes were hidden again after verification; graphs were
kept.

## Stage 42 — desktop Wisdom map projection sync

The signed Wisdom snapshot now carries a read-only desktop map projection:

```text
core/services/wisdom_snapshot_service.py
  snapshot.map.tasks        first 24 yunchong tasks
  snapshot.map.facilities   first 4 base facilities
  snapshot.map.pets         first 4 user pets
  snapshot.map.refresh      refresh information
```

The phone stores the signed projection in:

```text
wisdom_map_cache
```

The local map endpoints now use that cache when no HZ read-only source is
configured:

```text
/yunchong/tasks
/yunchong/refresh-info
/base/facilities
/pet/list
```

HZ read-only proxy remains higher priority when enabled.

Real-phone verification after importing the new signed snapshot:

```text
users = 14
scenes = 24
tasks = 11
facilities = 4
pets = 0
manifests = 4
empty task hint = 0
```

The desktop database has 955 yunchong task rows but only 11 are currently
`available`; the snapshot carries the available projection. Pets are 0 on the
desktop database, so the phone also shows 0.

Credits are intentionally not copied into the local ledger; the phone still
shows local credits 0. This avoids mixing a desktop/HZ display balance with
the phone's local credit account.

## Stage 43 — read-only desktop credit display

The desktop Wisdom snapshot now includes the desktop user's current credits:

```text
snapshot.map.credits
```

The phone's local `/credits/balance` returns the cached value only as a
read-only display:

```json
{
  "balance": 3.0,
  "credits": 3.0,
  "source": "desktop_snapshot",
  "read_only": true
}
```

When the HZ read-only proxy is active, its balance response is labeled:

```text
source = hz_readonly
read_only = true
```

The H5 header shows:

```text
积分 · 桌面只读
```

The phone local credit ledger is not modified. This keeps the display value
separate from a future local/desktop/HZ credit authority.

Verified on the real phone:

```text
users = 14
scenes = 24
tasks = 11
facilities = 4
pets = 0
manifests = 4
credits display = 3
```

## Stage 44 — Wisdom map shows published node assets only

The Wisdom map no longer renders `scene_objects`. Internal node-editor
components such as image-composite and 3D boxes stay in the editor/3D scene
projection and do not appear on the Wisdom map.

Map nodes come from the published node workspace:

```text
/node-workspace/manifests
/node-workspace/recommend
```

Real-phone regression after the node-editor asset sync:

```text
users = 14
internal scene objects = 0
published manifest nodes = 4
tasks = 11
facilities = 4
```

Published-node actions:

```text
desktop right-click: 取消发布
phone long press:     取消发布
```

The node editor now has a `取消发布` action, and user-node palette entries
support desktop right-click and phone long press deletion. Publishing is
blocked until the graph has an output node, a completed latest run, a final
run result, and a run that is newer than the current graph edit.

## Stage 45 — mobile node editor return, touch connection, and autosave

The Wisdom map bottom-plus flow now returns to the Wisdom map when the
node-editor subpage closes. The intermediate "添加节点" page is skipped as a
back target (`replacePrevious: true` in the subpage open). The embedded
node-editor top "智维空间" button posts `sases-close-editor` to the parent and
closes the subpage immediately; it only asks for confirmation if the graph is
still dirty.

Touch connections were fixed for the mobile WebView. The drag end now resolves
the target by walking from the hit element up to the nearest
`g[data-node-id]`; dropping anywhere on the target node body connects, not only
on the 6px input port. Drag coordinates fall back to the last move coordinate
for touch pointer events.

Node dragging now marks the graph dirty and auto-saves through the existing
`PATCH /node-graphs/{graph_uid}` API. A before-unload prompt remains only for
an unsaved dirty graph.

Real-phone regression after the fix:

```text
return from editor -> title 智维空间, map present
touch drag output port -> target node body
edge created: box -> render (geometry)
node drag -> x=50.0, y=40.0
status -> 已保存
```

## Stage 46 — real-phone publish lifecycle

The phone publish gate now queries the local `node_graph_runs` table directly,
so it does not depend on importing the desktop run service into the APK.

Real-phone lifecycle verified:

```text
publish before run -> 400 请先运行节点项目，运行成功后才能发布
run-async          -> completed, si.output final present
publish            -> 200 manifest u.local.g_...
manifest present   -> true
unpublish          -> 200
manifest removed   -> true
delete project     -> 200
```

The test graph was removed after the run.

## Stage 47 — owner-local published content relay

`scripts/wisdom_hub.py` now supports a transient content relay without storing
drafts or permanently storing a published graph:

```text
POST /wisdom/node/content/request   caller creates a content request
POST /wisdom/node/content/poll      owner claims queued requests
POST /wisdom/node/content/result    owner reports the local public content
```

The owner desktop loop (`core/bootstrap.py: wisdom_content_loop`) polls those
requests, reads its local published snapshot with:
`node_workspace_service.read_content(..., allow_directory=False)`,
and reports it back.

The hub deletes the request row after it is served or expires; no graph is
stored on HZ. The client read path uses the already-existing local snapshot,
local graph, or Hive peers first, then falls back to this directory relay.

Hub relay test passed:

```text
manifest 200
poll 200 owner request claimed
report 200
caller receives graph 200
remaining directory_contents rows 0
```

Deployed to HZ on 2026-12-23: `/root/sases-unified/scripts/wisdom_hub.py`
runs as `sases-wisdom.service` on `127.0.0.1:8113`, behind Caddy at
`https://118-31-74-70.sslip.io/wisdom`. `/wisdom/health` returns 200 and
`/wisdom/directory` is reachable from the local client.

## Stage 48 — phone owner content polling

The phone local runtime now starts a background owner poll loop. When the
central Wisdom directory is configured, it polls content requests and serves
the local published snapshot with:

```text
node_workspace_service.read_content(..., allow_directory=False)
```

The loop reports success or an error through:

```text
wisdom_directory_client.report_content(...)
```

The phone APK still starts normally with the loop active; no directory URL is
configured in the current local test profile, so the loop is a no-op.

## Stage 49 鈥?content viewer and OBJ alignment

Added to the phone local prototype:

```text
si.3d.import  STL/OBJ -> normalized STL
si.3d.export  format stl/obj
content kinds model/cad/game/eda/document/code/midi/archive
content viewer STL/OBJ/text/PDF/download
content bundle ZIP
artifact/media preview routes
node editor OBJ preview
```

Verified on the real phone:

```text
APK lastUpdateTime 2026-12-24 08:03:16
g_5b88e399b2ce132a box -> export(obj) -> output
u.local.g_5b88e399b2ce132a content: model/stl + model/obj
bundle: 1890 bytes ZIP
content page OBJ canvas: present, no fallback
node editor OBJ preview: 5099 non-empty pixels
artifact route: HTTP 200, 388 bytes
```

Not ported to the phone yet:

```text
capability/worker framework
FFmpeg compose.video
full node editor UX sync
```

## Stage 50 鈥?mobile capability minimal alignment

Added to the phone local prototype:

```text
artifact_kind_service.py
capability_service.py (builtin sases.artifact.inspect)
si.capability.run official node
local runner capability branch
GET /capabilities
POST /capabilities/{id}/run
GET /capabilities/jobs/{id}
```

Verified:

```text
graph g_91c3fb021e20f354
image.load -> capability.run -> output
status completed

u.local.g_91c3fb021e20f354
content items: final JSON report only
bundle: 1565 bytes
```

Not ported yet:

```text
external HTTP worker
async capability submit/recovery
signature/replay protection
resource quota
```

Added operator install helper:

```text
scripts/adb_install_auto.py
requires --confirm
```

It clicked the vivo “继续安装” button once and installed the final APK:

```text
[install] Success clicked=1
lastUpdateTime=2026-12-24 08:11:28
```

## Stage 51 鈥?full mobile capability alignment

Replaced the mobile lite capability service with the desktop full implementation:

```text
capability_service.py full
node_job_service.py latest
upload_service.py minimal
```

Added phone APIs:

```text
POST /capabilities/{id}/submit
POST /capabilities/jobs/{id}/cancel
```

Verified with a host worker over `adb reverse tcp:8798 tcp:8798`:

```text
sases.http.long async worker:
  submit delay=3 -> succeeded
  submit delay=8 then cancel -> node job cancelled, worker cancelled
  submit delay=10, force-stop/restart app -> succeeded after recovery
```

Built-in regression:

```text
g_91c3fb021e20f354 image.load -> capability.run -> output
status=completed
```

The phone worker config was removed after testing; final phone runtime only
has the built-in `sases.artifact.inspect` capability.

Install helper used for final APK:

```text
scripts/adb_install_auto.py --confirm
[install] Success clicked=1
```

## Stage 52 鈥?phone image/audio compose video

Added native Media3 image/audio composition without FFmpeg:

```text
LocalMediaTransformer.composeImagesAudio
si.compose.video
```

Supported:

```text
multiple image inputs
optional audio input
contain/cover/stretch
background color
width/height/fps
duration / image_duration
audio_loop
```

Verified:

```text
g_64dd4639c869e234
2 images + WAV -> compose_...mp4
418,194 bytes, 160x120, 2 seconds
browser video readyState=4, duration=2
published content: only final MP4
```

## Stage 53 鈥?mobile node editor UX alignment

Added phone node editor UX:

```text
+ 新建 menu
component modal
personality modal
rich named ports
quote bar visible state
```

Added phone APIs:

```text
POST /node-assets/user
PUT  /user/personality
```

Verified in browser against phone server:

```text
5 nodes rendered
compose node: 2 input / 1 audio-capable input / 1 output
create menu and component creation work
personality saves
quote bar is visible
JS errors=0
```

Performance:

```text
graph read 4.7s -> 0.68s
results read 4.6s -> 0.59s
```

## Stage 54 鈥?external CAD capability

Verified phone -> host CadQuery worker over adb reverse:

```text
sases.cad.box -> STEP + STL + SVG + JSON
phone graph g_0f003923d36af1d4
content u.local.g_0f003923d36af1d4
items: cad/step, model/stl, image/svg, code/json
```

Phone worker config was removed after verification. The desktop CAD worker and
config remain available; see `workers/README.md`.

## Stage 55 鈥?external EDA capability

Verified phone -> host OSS CAD Suite worker:

```text
g_7a258bbead8fb7b6
u.local.g_7a258bbead8fb7b6
7 items including top.bin / top.asc / top.vcd
```

Phone external worker config was removed after verification. Desktop EDA worker
and config remain available; see `workers/README.md`.

## Stage 56 鈥?VCD waveform viewer

Content viewer now parses VCD and renders waveforms on canvas. Verified with
counter and UART VCD files; phone APK updated at 2026-12-24 09:12:02.

## Build

```powershell
$env:ANDROID_HOME='D:\Android\Sdk'
$env:ANDROID_SDK_ROOT='D:\Android\Sdk'
$env:ANDROID_AVD_HOME='D:\Android\avd'
$env:JAVA_HOME='D:\Android\jdk21\jdk-21.0.13.1+2'
$env:Path="$env:JAVA_HOME\bin;$env:Path"
cd C:\Users\xiaomai\sases\mobile\local-prototype
.\gradlew.bat clean assembleDebug
```

Build Python:

```text
D:\Android\Python313\python.exe
```

Python package:

```text
Pillow==11.0.0
```

## Verify on D-drive AVD

```powershell
$env:ANDROID_AVD_HOME='D:\Android\avd'
D:\Android\Sdk\emulator\emulator.exe -avd sases_debug -no-window -no-audio -no-snapshot
adb -s emulator-5554 install -r app\build\outputs\apk\debug\app-debug.apk
adb -s emulator-5554 shell am start -n com.sases.localprototype/.MainActivity
adb -s emulator-5554 logcat -d -s SASES_LOCAL:* SASES_LOCAL_WEB:*
```

Host API check (alternate port avoids a host-port conflict):

```powershell
adb -s emulator-5554 forward tcp:18765 tcp:8765
Invoke-WebRequest http://127.0.0.1:18765/health -UseBasicParsing
```

## Not done yet

```text
Full node_graph_run_service (media re-encode/concat, tool nodes)
si.media.* dependencies and non-normal image blend modes requiring numpy
Real model provider credentials and real AGI behavior
Local model deployment
Full H5 SASES feature coverage and remaining API routes
Hive manifest push / cross-node publish; Wisdom Discover UI regression
Full desktop dependency set with Python 3.13
```

The production APK was not changed.
