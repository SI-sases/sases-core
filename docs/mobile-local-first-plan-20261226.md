# SASES mobile review and plan — local-first agent, credits, sync, accessibility

Date: 2026-12-26
Status: 1.22 production released and installed (H76); original priorities
verified. Optional sync follow-ups remain listed at the end.
Owner: SASES admin (review / architecture proposal)

## 0. Product constraints from the developer

1. CDK stays off; current content must not be locked behind CDK; enabling
   CDK is a future decision.
2. The phone must own its model API-key agent. Configuring an API key on the
   phone must not make the phone depend on a server-side model call.
3. The credit shown in Wisdom Space must have one clear, correct source.
4. Sync must be automatic and invisible. Do not show a sync-status button in
   SASES/Wisdom Space or the node editor. A button is not the goal; background
   sync is.
5. The vivo account verification gate for the accessibility service must be
   documented and handled without bypassing Android/vivo security.

## 1. Current findings

### 1.1 CDK

- HZ has no `SASES_CDK_ENFORCE` and no `SASES_ENABLE_CDK` environment value;
  enforcement is off.
- At review time HZ `/features` returned `enforce:false` with only
  `node_editor` open. H63 implemented the product rule that all feature flags
  are effectively open while CDK enforcement is off. HZ now returns:

```json
{
  "enforce": false,
  "flags": {
    "node_editor": true,
    "merchant_nodes": true,
    "marketplace": true,
    "credit_redeem": true
  }
}
```

- Stored `feature_flags` rows are preserved for a future CDK rollout; only
  effective flags are open while enforcement is off.
- Decision: CDK itself remains off. Revisit the stored flags only when the CDK
  business rules are approved.
- The local prototype's `/features` handler initially hardcoded the old
  merchant/marketplace/credit_redeem values. H65 aligned it: while enforcement
  is off it now returns all four features open. Its node editor was already
  open and it had no visible CDK lock.

### 1.2 Two different phone apps

The phone currently has two relevant apps:

1. `com.sases.mobile` 1.21 (the "SASES" remote WebView shell): 3,418,989 bytes,
   versionCode 22. It loads the HZ Web app and contains native accessibility,
   foreground-service and mobile-control code.
2. `com.sases.localprototype` 0.1 (the full local app): 72,020,278 bytes after
   H65, versionCode 1, debug build. It contains the Python 3.13 runtime, local
   database, node editor, local chat/agent, local API-key Keystore and local
   HTTP server on 127.0.0.1:8765.

The HZ download history (`sases-1.14` through `sases-1.21`) contains only the
3.4 MB main-package shell; no tens-of-megabytes main-package APK was found.
The only tens-of-megabytes full APK found is the local prototype. This
distinction is the root of the API-key and credit confusion. The remote shell
and the local prototype do not use the same model/agent path.

H65 rebuilt and installed the full local app with all-open effective feature
flags and HZ-only credit authority. The main package has not yet been replaced
by the full app.

### 1.3 Mobile API key

Remote shell (`com.sases.mobile`):

- `static/modules/me_models.js` posts `/models/api-key` to the connected HZ
  server.
- HZ stores the key in `model_configs.api_key_encrypted` for the user. The
  current helper is base64 obfuscation, not strong encryption.
- The HZ server-side DeepSeek call was tested with `/models/<id>/test`; it
  returned `OK`. So the remote flow can chat, but the agent call is made by HZ,
  not by the phone.
- The model page previously claimed API Keys were "encrypted and stored
  locally, never uploaded to SASES servers", which was false for the remote
  shell. H63 corrected this copy to state that the web/remote client stores the
  key on the connected HZ server and that the local mobile version uses Android
  Keystore.

Local prototype (`com.sases.localprototype`):

- The local model path stores API keys through the Android Keystore helper
  (`_secure_encrypt`), in the app-private local database.
- Local chat was tested on the phone: `POST /messages/stream` returned
  `mode: local` and `model_called: true` with a real DeepSeek reply.
- It has local model/agent/chat/node-runner infrastructure. This is the
  existing mobile-owned agent capability.
- Test residue: two duplicate "DeepSeek API (local agent)" model records and
  one test conversation exist in the local prototype. They are not production
  keys in the repository.

Conclusion:

- "Phone configures API key" currently means "phone uploads key to HZ" in the
  remote shell. That does not satisfy the local-first requirement.
- The correct base for the official mobile agent is the local prototype's
  runtime, not the remote shell.
- Recommended direction: make the local prototype (or its local Python
  runtime + local server + Keystore) the official phone foundation. The remote
  WebView shell can remain as an HZ console while migration is in progress, but
  its API-key form must not be presented as a local mobile capability.

### 1.4 Credits

Remote shell:

- Wisdom Space top-left "积分" calls HZ `/credits/balance`.
- That endpoint calls `credit_service.get_balance()` which reads the legacy
  `users.credits` field (seed points), not the newer ledger projection.
- For the current test account, `users.credits` is 0, so both the "我的" seed
  points and Wisdom Space show 0.
- The account currently has no `credit_accounts` ledger row (`user:<id>`).
- The account has `source_credit_state.carry_tokens = 14257` and source-credit
  ledger entries. That is a different asset and is not the value displayed by
  the map-wide `/credits/balance` endpoint. There is no `user_compute_balance`
  row for this account.

Local prototype:

- HZ read-only source is configured and enabled.
- `/credits/balance` returns `{"balance": 0, "source": "hz_readonly",
  "read_only": true}`. The HZ read succeeded and `last_read_at` advanced.
- Its local `wisdom_map_cache` contains an older desktop snapshot credit of
  3.0, updated 2026-12-22. While the HZ read-only source is active, HZ takes
  precedence and the map shows HZ's 0, not the cached 3.0.
- The old 3.0 desktop credit is not synced to HZ. It is stale and hidden.

Conclusion:

- Currently the phone is displaying the HZ account's legacy seed-point field
  (0), not a phone-local account credit.
- The 3.0 desktop snapshot credit is stranded in the local map cache. If it is
  supposed to be the user's real balance, it must be reconciled into HZ; that
  is a production credit-data change and needs explicit approval.
- The product must define one authoritative field for "the credit shown in
  Wisdom Space" (seed points, ledger credits, or source credits). Recommendations:

  1. Use one HZ authoritative balance endpoint with an explicit `source`
     and `as_of` timestamp.
  2. Decide whether the legacy seed points or the ledger projection is the
     product-visible credit; do not silently mix the two.
  3. Show the phone-local cache only as last-known data while offline, clearly
     labelled with source and time; never let a stale desktop snapshot silently
     override HZ.

### 1.5 Sync

Remote shell:

- `/sync/effective` shows 11 items from a desktop device (agents, devices,
  models, profile, settings). There are 56 sync changes.
- The desktop hub pushes this base data; the phone remote shell is a reader.
  The floating "同步状态" control was only a read-only status viewer, not a
  sync trigger.
- Messages/conversations in the remote shell are HZ-backed; clients using HZ
  already share that data without a manual button.

Local prototype:

- HZ read-only reads work (credits/tasks/facilities/pets).
- The "wisdom sync" source for desktop snapshots is not configured
  (`configured: false, enabled: false`). The prototype only starts automatic
  source polling after a manual URL/token configuration.
- HZ's `/wisdom-space/snapshot/events` and `/wisdom-space/snapshot/sync`
  endpoints expect the server-global `SASES_WISDOM_SYNC_TOKEN` configured by the
  desktop/operator. That shared secret is not appropriate for distribution to
  phones. A phone sync path needs a user/device-scoped credential or a new
  authenticated endpoint.
- The HZ `/sync/*` control plane has user-authenticated bootstrap/changes/push
  endpoints and per-device cursors; it can be the base-config sync transport,
  but the phone local runtime has no automatic worker for it yet.
- The phone local app's current remote HZ read path is on-demand, not a
  WeChat-style continuous sync.

Device/OS constraints found on this vivo:

- Package updates (installs) disabled the accessibility service.
- Force-stopping the app also disabled the accessibility service.
- Swiping the app out of recents killed the app process and its foreground
  service; therefore background polling or sync requires the app to remain in
  the background, plus vendor background permissions.
- These are environment constraints, not SASES sync code failures.

### 1.6 UI requirement from this review

The global floating "同步状态" button was injected by `sync_status.js` into the
shared app shell. It was not a sync control and did not belong in Wisdom Space
or the node editor. It has been removed from `static/app.html` and from the
service-worker pre-cache (H62, cache v197). The real phone has been verified:
"我的" and Wisdom Space show no floating sync button, and the node editor's
embedded view shares that shell. The standalone node editor never loaded the
script.

This matches the UX rule: background sync should be automatic and invisible;
any diagnostic should be available only as a hidden support/developer path,
not as a user-facing button. The local prototype's manual "智维同步" setup UI
should be removed in the same later phase, once automatic HZ provisioning is
implemented.

## 2. Proposed architecture

### Target shape

```text
phone (local Python runtime + local DB + Keystore)
  ├─ local agent / chat / node runner (mobile-owned; API keys stay local)
  ├─ HZ account binding (user/device credential)
  ├─ automatic read sync: credits, profile, tasks, facilities, pets
  ├─ automatic base-config sync: profile/settings/models/agents/devices
  ├─ automatic wisdom scene/node-graph sync
  └─ background worker + push events (no visible sync button)
                    │
                    ▼
                 HZ hub
  ├─ user-authenticated sync control plane (/sync/*)
  ├─ credit source of truth
  ├─ scene snapshots and events
  └─ server-side agents/desktop (API keys for server agents stay server-side)
```

### Rules

- API keys, tokens, passwords and other secrets are local-only on the phone.
  They must never be synced through `/sync` (the service already rejects
  secret-shaped fields; the client must enforce the same rule).
- Credits are HZ-authoritative. Phone cache may be shown when offline, with
  source and last-sync time.
- Automatic sync must not require the user to open a status panel or press a
  button. Status, retries and last-sync time are internal state; a hidden
  developer screen is acceptable, a user-facing sync button is not.
- The phone must not receive the desktop/operator shared scene-sync secret.
- Keep existing server/desktop agents working; do not migrate or delete
  production API keys/credits without explicit approval.

## 3. Phased implementation plan

### Phase 0 — decisions and guardrails

- Decisions recorded (developer, 2026-12-26): the local prototype runtime is
  the official mobile base; the official package remains `com.sases.mobile`
  (the local runtime is integrated into that package); HZ's 0 seed credit is
  authoritative and the old 3.0 desktop snapshot is not migrated.
- The remote shell remains an HZ console while migration is in progress; its
  API-key wording is already corrected. Do not describe it as local BYOK.
- CDK remains off; effective feature flags are all open on HZ while enforcement
  is off. The local prototype's flags are aligned in the next build.
- Do not migrate the old 3.0 desktop credit into HZ. It must not be shown as
  the current balance.

### Phase 1 — account binding and automatic read sync

- Add a phone-side HZ account linking step (QR/device pairing or login) that
  stores a device/user token in Android Keystore.
- Auto-provision the HZ base URL/token for read-only credits, tasks, facilities
  and pets; remove manual URL/token entry.
- Keep the remote-read allowlist; add the user-authenticated endpoints needed
  for explicit credit/profile reads.
- Do not ship a sync button. Start the read refresh automatically on app
  resume, connectivity changes, and a background interval.

Acceptance: after one-time login, the map credit and tasks update without user
action; offline shows the last HZ value with timestamp; a stale desktop cache
never silently replaces HZ.

### Phase 2 — automatic base-config sync

- Use the existing user-authenticated `/sync/bootstrap`, `/sync/changes`,
  `/sync/push` and `/sync/status` with a stable phone device ID and cursor.
- Sync profile/settings/models/agents/devices; exclude secrets and API keys.
- Add revision/conflict handling and retry/backoff. Status is internal.
- Keep desktop hub compatibility; existing devices keep working.

Acceptance: a change on the phone or PC appears on the other side without a
manual button; no duplicate device rows; no secret fields in `sync_entities`;
offline changes reconcile after reconnect.

### Phase 3 — wisdom scene/node-graph automatic sync

- Add a user/device-authenticated snapshot path for phone use; do not put
  `SASES_WISDOM_SYNC_TOKEN` on the phone.
- Pull exported scenes and events on resume/interval/push; push phone-owned
  changes back to HZ only after conflict policy is defined.
- Use revisions/ETags already present on the snapshot endpoints where possible.
- The phone must not lose local-only work; conflict resolution should be
  explicit per entity.

Acceptance: phone and PC see the same scenes after both are online; offline
phone edits are not overwritten silently; no shared operator token is exposed.

### Phase 4 — conversations/messages and WeChat-like continuity

- Decide the message hub: HZ as hub (recommended for cross-device history) or
  phone-primary relay.
- Use the existing sync collections or a dedicated message sync endpoint with
  device cursors and server-side history.
- Conversation list/read state/last message sync automatically; attachments
  follow the same rules.
- Keep secrets/API keys out of this path.

Acceptance: phone and PC show the same conversation history and read state
without a manual sync action; offline/online transitions recover.

### Phase 5 — background reliability and invisible UI

- Run the sync loop in the local app's foreground/background worker; add
  retry/backoff and network change triggers.
- On vivo, guide/request the necessary background permissions (auto-start,
  background high power, battery optimization exemption); do not promise
  reliability on a force-stopped/swiped task. Document that a swipe may stop
  background work.
- Remove the local prototype's manual "智维同步" setup entry after automatic
  provisioning lands.
- Keep a hidden support/developer diagnostic (for example a query-parameter or
  developer-only page), not a floating user button.

Acceptance: no sync button appears in SASES/Wisdom Space/node editor; sync
runs in the background with quiet status; only explicit errors are surfaced.

### Phase 6 — app consolidation and release

- Keep the official `com.sases.mobile` package and integrate the local runtime
  into it; H67 proved the local runtime and full UI can start from the main
  package in a debug build. Choose and switch the final primary launcher/UI
  (currently both remote and local entries exist in the debug test).
- Migrate native accessibility, foreground service, mobile-control UI and HZ
  account/token provisioning into the local full mode.
- Retire the remote shell's API-key form (keep server-side agent management on
  the server/desktop).
- Update legal/privacy text to match actual storage.
- Remove the debug `.fulltest` suffix, bump version, build/sign the release,
  publish the full APK and verify with a fresh vivo accessibility re-enable.
  H71 produced the signed 1.22 candidate and tested it as a separate staging
  package; H76 completed the production publication, official install, vivo
  re-enable and legacy-app retirement after explicit confirmation.

## 4. Accessibility vivo re-enable plan

Current state: enabled and connected. This was rechecked with:

```text
settings get secure enabled_accessibility_services
  -> com.sases.mobile/com.sases.mobile.SasesAccessibilityService
settings get secure accessibility_enabled
  -> 1
dumpsys accessibility
  -> Bound services: Service[label=SASES ...]
```

Causes of the vivo account verification prompt:

- APK updates can disable accessibility services.
- Force-stopping the app can also disable the accessibility service.
- On this vivo device, re-enabling then requires the system's "complete control"
  confirmation and a vivo account verification. Android/vivo security must not
  be bypassed.

Manual re-enable procedure:

1. Keep the phone unlocked and online.
2. Open Settings → 快捷与辅助 → 无障碍 → 已下载的服务 → SASES.
3. Turn the SASES switch on.
4. Confirm the "完全控制此设备" prompt with "允许".
5. If vivo's account verification appears, enter the developer-provided vivo
   account password and confirm.
6. Wait until the dialog closes and the SASES switch stays on.
7. Verify:
   - `settings get secure enabled_accessibility_services` contains
     `com.sases.mobile/com.sases.mobile.SasesAccessibilityService`;
   - `settings get secure accessibility_enabled` is `1`;
   - `dumpsys accessibility` lists SASES under Bound services;
   - optionally refresh the mobile-control page to see `connected=true`.

Operational rules:

- Do not force-stop the app if accessibility/background control is needed
  (force-stop was observed to disable accessibility). Do not swipe the app out
  of recents either: it was observed to kill the app process and its foreground
  service, which breaks background sync/control until the app is reopened.
- Plan one final APK update and re-enable once after all installs, rather than
  disabling/re-enabling repeatedly.
- If the password verification fails, do not retry repeatedly; check the vivo
  account identity/recovery flow and use the account password reset path.
- A planned UX improvement is an in-app "打开系统无障碍设置" button that only
  opens the system page; the app itself must never attempt to enable
  accessibility programmatically.

## 5. Already executed in this review

- H61 released: Android background polling implementation, APK 1.21/22, HZ
  static/APK deployment and verification.
- H62 released: removed the global floating sync-status button from the app
  shell and service-worker pre-cache; cache v197. Verified in a real HZ browser
  and on the phone in "我的" and Wisdom Space.
- H63 released: effective feature flags are all open while CDK enforcement is
  off; the remote shell's API-key notice now states server storage instead of
  the false local-only claim; frontend cache v198. Real-browser verification
  passed. HZ backend restart took about 90 seconds before the new process was
  healthy.
- H64 hardened the sync diagnostic: `sync_status.js` no longer creates a
  button even if loaded; it can only open the read-only panel via the explicit
  hidden support path. Real-browser check passed.
- H65 rebuilt and installed the 72.02 MB full local app with all-open local
  feature flags and HZ-only credit authority. The APK identity audit confirmed
  the 3.4 MB main package is the remote shell and the tens-of-megabytes full
  app is the local prototype.
- H66 added automatic HZ credit refresh and local HZ credit caching in the full
  app: a 60-second loop runs while the app process is alive; live HZ remains
  the source, cached HZ is labelled "HZ缓存" on failure, and the desktop
  snapshot 3.0 is never used. Verified with the app in the background.
- H67 integrated Chaquopy/Python, the full local runtime and local web assets
  into the main app project as a secondary `LocalFullActivity` in a separate
  debug package `com.sases.mobile.fulltest`. Verified local server, local UI,
  HZ read and local API-key chat (`model_called:true`). The debug test package,
  its temporary token/API-key copy and the `.fulltest` package were removed
  after verification; official `com.sases.mobile` remained 3.42 MB and
  accessibility stayed enabled.
- H68 added a login-token bridge: the remote HZ login's
  `SASESNative.startBackground(token, baseUrl)` now starts the local runtime and
  binds the token into the local HZ source; `stopBackground()` clears it. The
  bridge was verified in the debug package. The local runtime uses the standard
  ports 8765/8766, so the legacy local prototype app must be stopped/retired
  when the main full app runs.
- H69 made the local mode the `SASES` launcher label and retained the remote
  HZ/console entry as `SASES 远程`. The local runtime now restores the HZ
  login from the main app's persisted background preferences on startup; this
  was verified after a force-stop and direct local launch. Official application
  id/signing must stay unchanged for that migration to work.
- H70 added automatic HZ → phone Wisdom snapshot pull with the user token,
  excluding the legacy shared sync token and any visible button. Because the
  HZ snapshot `revision` changes every second through its volatile map
  projection, change detection now uses a stable content hash over
  graphs/scenes/assets. Verified: the background loop imported HZ's 2 graphs
  (local counts 1 → 3) without a manual trigger; repeat syncs returned
  `unchanged:true`. A conservative local-edit guard skips remote overwrite when
  local graph/scene work changed. Phone→HZ scene push and per-entity conflict
  resolution are still pending.
- H71 bumped the full app to 1.22 / versionCode 23, added a release-like
  staging build type, and built a signed release candidate (72,484,793 bytes,
  sha256 c2166d69...e51927b) with the same official release certificate as the
  installed 1.21 shell. A separate staging package verified the release-variant
  local runtime (`/health` / `/features`). The release candidate is not
  published; HZ still serves 1.21. Production publication needs explicit
  developer confirmation.
- H72 made local primary mode start the existing native background
  foreground service when an HZ login exists, so Python sync keeps running
  when the app is backgrounded. Verified: after a force-stop the service and
  local runtime started from direct local launch, survived HOME, read HZ
  credits in the background, and automatically imported HZ snapshots while
  backgrounded. The 1.22 candidate was rebuilt to include this (sha256
  `9b02af82...50fa40c`). Still unpublished; H71 report marked superseded.
- H73 ran end-to-end QA on the final release-like staging package (H72 build):
  local `/health` and `/features` passed, a temporary HZ user token read
  credits, manual snapshot import brought in the user's 2 graphs/2 scenes, and
  a temporary local DeepSeek key produced a real local chat
  (`mode:local`, `model_called:true`, reply `OK`). Test package/token/key were
  removed; official app and accessibility unchanged. Production publication
  remains gated on confirmation.
- H74 added an in-app `SASES 远程 / HZ / 手机控制` settings entry in local mode,
  backed by a native `openRemoteMode` bridge that opens the existing
  `MainActivity`. Verified via real WebView DevTools: entry appeared and click
  opened the remote activity. Candidate rebuilt with H74 (release sha256
  `b987b0f3...944429f`); H71/H72/H73 report hashes/status updated.
- H75 added a first-run local model/API-key setup card in the Messages page when
  no local models exist; `去配置` opens model management and the card disappears
  once a model exists. Verified via real WebView DevTools. The candidate was
  rebuilt again (release sha256 `1f617cd7...d6ebd1`); H74 report marked
  superseded. Still no production publication.
- H76 shipped production 1.22 after explicit developer authorization:
  - single `SASES` launcher / remote mode via in-app settings;
  - final APK `7d4f0d1c...bf5208`, HZ feed and APK updated;
  - installed over official 1.21; local runtime, HZ token migration, HZ sync,
    background service and local API-key chat verified;
  - HZ DeepSeek key migrated to a clean primary local model `DeepSeek (Local)`;
  - vivo accessibility re-enabled through the system UI and verification;
  - legacy `com.sases.localprototype` backed up and uninstalled.
  Production release details and remaining optional follow-ups are in
  `incidents/2026-12-26-release-1.22-production.md`.
- Re-enabled accessibility and verified it is bound/connected. No credentials
  are stored in this repository.
- Local prototype API-key chat verified; HZ read-only credit path verified.
- Test controller revoked; phone authorization revoked; control switch off;
  test browser controller keys cleared.

## 6. Decisions resolved

1. Official mobile base: the local prototype runtime is the SASES phone
   foundation. The remote shell is not the long-term phone base; its HZ access
   and mobile-control features will be migrated into the local app.
2. Desktop snapshot credit: HZ's 0 is authoritative. The old 3.0 desktop
   snapshot is not migrated and must not be used as the current credit balance;
   it may remain only as historical cache data.
3. Official package/upgrade path: keep `com.sases.mobile` and integrate the
   local runtime into it. H67 was the first debug integration; H71 built the
   signed 1.22 full-app release candidate; H76 published 1.22, installed it over
   the official 1.21 shell, and retired the legacy full app. Final launcher is
   single `SASES`; HZ remote/control is reached from the in-app settings entry.

## 7. Execution order

1. Complete mobile-base consolidation: align the local prototype's feature
   flags, make HZ the only credit source, then migrate HZ account binding,
   sync, and app identity. (The remote-shell API-key copy is already corrected
   in H63.)
2. Phase 1 + Phase 2: HZ account binding, automatic read/base-config sync,
   one authoritative credit display with source/time.
3. Phase 3: authenticated scene sync; remove the manual "智维同步" UI.
4. Phase 4: conversation/message continuity.
5. Phase 5/6: background reliability, app consolidation, release verification.
