# Hive Foundation v1

Status: foundation draft; password login remains the default; credit v2 disabled
until real peers/quorum, key management and security audit are complete.

2026-12-27 read-only deployment check: HZ is `node-C` / `master`, fence active
with leader `hz-127.0.0.1`, and no real multi-peer quorum exists. Remote-B is an
edge client, not a ledger peer; its client_ops heartbeat was fresh on 2026-12-27,
all 3 remote links were revoked, node-B/HK was retired, and node-A is a data
replica. See
[incidents/2026-12-27-remote-b-hz-risk-review.md](../incidents/2026-12-27-remote-b-hz-risk-review.md).

## 1. Purpose

Define the minimum identity and signing primitives required before:

- clients can authenticate without relying on HZ sessions
- private messages can be replicated
- credits can be signed and committed by a quorum
- a client can optionally become a relay or full Hive node

Private keys stay on the client. The server stores public keys only.

## 2. Protocol versions

```text
sases-identity-v1
sases-node-v1
sases-seed-v1
sases-message-v1
sases-credit-v2
```

## 3. Key hierarchy

```text
user key        proves ownership of a SASES user
device key      proves one client/device of that user
node key        proves a Hive service node
```

Existing node keys remain in `core/node/identity.py` and
`core/node_identity.py`.

New user/device key primitives are in
`core/services/user_identity_service.py`.

## 4. User device registration

Table:

```sql
CREATE TABLE identity_user_devices (
  device_id TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL,
  public_key TEXT NOT NULL,
  label TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'active',
  created_at TEXT NOT NULL,
  last_seen TEXT,
  revoked_at TEXT,
  UNIQUE(user_id, public_key)
);
```

Operations:

```text
generate_user_keypair() -> private, public
sign_payload(private, payload)
verify_payload(public, payload, signature)
register_device(user_id, public_key, device_id, label)
list_devices(user_id)
revoke_device(user_id, device_id)
verify_device_signature(device_id, payload, signature)
```

Rules:

```text
server never stores private keys
device_id cannot silently change its public key
revoked device cannot verify
signature covers canonical JSON / bytes
```

## 5. Credit event v2

Additive fields planned for `credit_ledger` / commit log:

```text
event_id
seq
prev_hash
hash
from_account
to_account
amount
asset_type
created_at
sender_user_id
sender_device_id
user_signature
node_id
node_signature
term/epoch
quorum_certificate
```

Commit flow:

```text
propose
-> validate signatures and balances
-> 2/3 nodes confirm
-> commit
-> update credit_accounts projection
-> anchor credit ledger head
```

No single node may mint or commit a credit event without quorum.

## 6. Message envelope v1

```text
message_id
sender_user_id
sender_device_id
recipient_user_id
ciphertext
sender_signature
created_at
expires_at
home_nodes
```

Nodes store ciphertext; content encryption stays client-side.
Private message bodies must not be copied into Hive in plaintext.

## 7. Seed list v1

```text
node_id
endpoint
public_key
role
epoch
expiry
quorum signatures
```

HZ must not be the only seed after M0.

## 8. Required acceptance before M0

```text
HZ off:
  client authenticates with user/device key
  private messages flow through node-A/node-B or relay
  credit writes need 2/3 signatures
  clients verify credit proofs
  HZ return does not fork the ledger
```

## 9. Out of scope for v1

```text
DHT
BFT
external main chain
L4 external anchor
mobile full node
all clients as validators
```

## 10. Migration order

```text
1. identity primitives and tests
2. challenge/registration API
3. replicate signed user/device directory
4. message envelope
5. credit v2 signing and quorum
6. HZ-off M0 test
7. relay nodes
8. full nodes
```

## 11. Challenge/registration API

Current API is additive; existing password login remains the default.

```text
POST   /identity/devices           authenticated device enrollment
GET    /identity/devices           authenticated device list
DELETE /identity/devices/{id}      authenticated device revocation
POST   /identity/challenge         public one-time challenge for active device
POST   /identity/verify            device signature login
```

Challenge rules:

```text
protocol: sases-identity-v1
signature payload: "sases-identity-v1:<challenge>"
TTL: 120 seconds
one-time use; replay returns 401
```

`/identity/verify` issues the same JWT format as the existing login path.
It does not replace password login and is not yet used by the desktop UI.

## 12. Replicated public device directory

`identity_user_devices` is local ownership metadata. The replicated directory is:

```text
user_device_directory
- sases_id
- device_id
- public_key
- status
- created_at
- revoked_at
```

Only public keys and revocation status are replicated. No private key,
password hash, session, or challenge is copied.

`core/ledger/ledger.py` includes `user_device_directory` in SYNC_TABLES.
`core/db.py` creates the table at node startup so slave sync can replace it.
`register_device` and `revoke_device` keep the local directory in sync.

Next required step: challenge verification must be able to resolve a device
through the replicated directory by `sases_id`, not only local `user_id`.

Implemented directory-only challenge path:

```text
local user_device active -> use local user_id
otherwise replicated user_device_directory active -> use sases_id
verify signature with directory public key
consume challenge once
/identity/verify resolves local user by sases_id
if missing, creates a device-key-only shadow user
```

Shadow users have `password_hash='shadow'` and cannot use password login.
They are a temporary local projection for device-key authentication; full
user profile and balance synchronization remains a later step.

## 13. Table naming and deployment status

Existing deployments already have an older `user_devices` table with a
different schema. The new identity module therefore uses:

```text
identity_user_devices   local user/device key ownership
user_device_directory   replicated public key directory
identity_challenges     one-time login challenges
```

Do not migrate or modify the legacy `user_devices` table for this feature.

Deployment status:

```text
HZ:      identity module + directory sync deployed
node-B:  identity module + directory sync deployed
node-A:  pending unified Hive server package
```

Current production status (2026-12-27): HZ is leader-only
(`HIVE_ROLE=master`, `HIVE_PEERS` empty); node-A is a data replica, not a
quorum peer; node-B was retired on 2026-12-25; remote-B is an edge client, not
a ledger node. Do not reactivate node-B or add peers from this draft.

HZ and node-B directory sync was verified with a temporary test device;
the temporary rows were removed and both nodes show zero directory rows.

node-A was migrated from the old custom server to the HZ Hive server code:

```text
ENABLE_HIVE=true
HIVE_ROLE=slave
HIVE_PEERS=127.0.0.1,127.0.0.2
HIVE_MASTERS=127.0.0.1
HIVE_TOKEN/HIVE_READ_TOKEN aligned to HZ
```

The election init for node-A was patched to respect HIVE_ROLE=slave, and the
current data directory stayed on the existing volume. The working container
and a patched image `nodea-server:20261220_121125-election` exist; the old
container `docker_sases_1_pre_hiveserver_*` is retained for rollback.

Verified directory/profile sync from HZ to node-A, then cleanup back to zero
rows. Message replication to node-A was then verified: an HZ-originated probe
message appeared in node-A's `message_envelopes`, and HZ's outbox cleared;
temporary probe rows were removed from both HZ and node-A.

node-A still needs a controlled recreate using the patched
`nodea-server:20261220_121125-election` image before any future deployment.

## 14. Minimal user profile directory

Replicated public profile fields:

```text
user_profile_directory
- sases_id
- username
- display_name
- status
- created_at
- updated_at
```

No password hash, email, credits, token, session, or private business data is
replicated. A profile row is created/updated when a device is registered.

`user_profile_directory` is in SYNC_TABLES and was verified HZ -> node-B:
the temporary profile appeared on both nodes and was removed on both nodes
after cleanup. node-A remains pending the unified Hive server package.

## 15. No-HZ identity verification

The global Hive fence middleware rejected `/identity/*` when HZ was down
with `stale leader`. Identity authentication is not a ledger write and must
be available independently of the Hive leader.

Added an explicit bypass:

```text
if path.startswith("/identity/"):
    return await call_next(request)
```

HZ and node-B both received the bypass.

Verified:

```text
HZ stopped
node-B directory/profile present
POST /identity/challenge on node-B -> 200
device signature over challenge
POST /identity/verify on node-B -> 200 + JWT
shadow user created on node-B
HZ restarted and fence restored
```

Temporary no-HZ test data was removed from HZ and node-B.

HZ also now has `sases-fence-lease.timer` to renew the fence after a restart.
This fixes the observed stale-leader regression after HZ restart, but only
the identity endpoints are currently exempt from the leader check. Message
and other business APIs still require the normal Hive leader/fence path.

## 16. Message envelope v1 foundation

New table `message_envelopes` stores ciphertext only:

```text
message_id
sender_sases_id
sender_device_id
recipient_sases_id
ciphertext
ciphertext_sha256
created_at
expires_at
payload_signature
acked_at
```

API:

```text
POST /messages/envelopes
GET  /messages/envelopes
POST /messages/envelopes/{message_id}/ack
```

Signature payload:

```json
{
  "protocol": "sases-message-v1",
  "message_id": "...",
  "sender_sases_id": "...",
  "sender_device_id": "...",
  "recipient_sases_id": "...",
  "ciphertext_sha256": "...",
  "created_at": "..."
}
```

The sender device public key is checked against the replicated device
directory. The server never decrypts or stores plaintext.

`/messages/envelopes` is exempt from the Hive leader fence, like `/identity/*`.
The module is deployed on HZ and node-B. Local API tests cover send, duplicate
detection, fetch, and ack. A two-user no-HZ message end-to-end test was
completed successfully using a local SSH tunnel to node-B:

```text
HZ stopped
node-B health 200
device challenge/verify A -> JWT
device challenge/verify B -> JWT
A sends encrypted envelope -> 200
B fetches envelope -> 1
B acks envelope -> 200
HZ restored; fence active
```

A second blocker found during the test was in `app_full.py`'s `forward_reads`
middleware: GET requests from node-B were forwarded to HZ even for identity
and message endpoints. `_SKIP` now includes `/identity` and
`/messages/envelopes`, so those endpoints work without HZ.

Message envelope replication is not yet in SYNC_TABLES.

## 17. Credit v2 proposal foundation

New tables:

```text
credit_v2_proposals
credit_v2_signatures
```

New endpoints (Hive token required):

```text
POST /hive/credit-v2/proposals
POST /hive/credit-v2/sign
GET  /hive/credit-v2/proposals/{proposal_id}
```

Each node signs the canonical proposal with its node Ed25519 key. The
proposer calls the other Hive peers and records valid signatures. With the
current 3-node topology `required=2`.

Verified live on HZ and node-B:

```text
status=quorum
required=2
signatures=node-B,node-C
```

node-A credit-v2 route was then deployed. With HZ stopped, node-B initiated a
proposal and received node-A's signature:

```text
status=quorum
required=2
signatures=node-A,node-B
```

This is the signing/quorum foundation only. The proposal does not yet debit or
credit `credit_ledger`; existing credit paths remain authoritative. HZ 22
security-group restriction is still pending, and M0 credit failover is not
complete until credit posting itself is quorum-driven.

An explicit commit endpoint was added:

```text
POST /hive/credit-v2/proposals/{proposal_id}/commit
```

It verifies the proposal signature set, requires quorum, and only runs when
the local Hive role is master. It posts through `credit_ledger_service` and
records `credit_v2_commits`. Local tests cover idempotent commit and balance
posting. The commit endpoint is now present on HZ, node-B, and node-A
(authenticated requests return 401 without a valid Hive token). Only HZ is
currently master; node-B/node-A commit calls are rejected by the master-only
guard. No production credit commit was executed in this round.

Replication is peer-push rather than master snapshot:

```text
message_replica_outbox(message_id, peer, attempts, last_error, created_at)
POST /messages/envelopes/replicate   (requires HIVE_TOKEN)
periodic_message_replication()       (background task)
```

Sending a local envelope enqueues every HIVE_PEERS endpoint. The background
task retries failed peers. A replicated envelope is stored without re-enqueueing
it, so it does not loop between peers.

Verified: an HZ-originated probe envelope was pushed to node-B and appeared in
node-B's `message_envelopes`. HZ's outbox retried node-A but node-A returned
409 because it is still the old custom server.

Home-node selection is now implemented:

```text
message_envelopes.home_nodes (JSON list)
select_home_nodes(recipient_sases_id)
  sorted unique HIVE_PEERS
  deterministic SHA-256 offset
  choose up to 2 peers
outbox enqueues only selected homes
```

The local node always retains its own copy. With the current 3-node topology,
each node sees 2 peers, so the selected 2 homes are still all peers. As the
Hive node set grows beyond 3, each recipient has a deterministic 2-home subset.
HZ and node-B schemas and services were updated; a home sample on HZ selected
both `127.0.0.2` and `127.0.0.3`. node-A still returns 409 until the unified
server package is deployed.

