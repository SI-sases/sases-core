# Public endpoint configuration

This repository is a source release of SASES Core. It intentionally contains
no production HZ host, private topology, signing key, `.env` or backup. Values
such as `sases.example.invalid`, `203.0.113.70`, `10.200.0.x` and
`10.201.0.0/24` are documentation placeholders and must be replaced for a real
deployment.

## Server environment

The server reads its runtime endpoints from environment variables (see
`.env.example`). The main public-safe variables are:

| Variable | Purpose |
|---|---|
| `SASES_PORT` | SASES HTTP port (default 8001) |
| `SASES_PUBLIC_BASE_URL` | Public base URL used in generated share links |
| `SASES_AGI_URL` | Main AGI service base URL |
| `SASES_AGI_TARGET` | Target SASES API used by AGI runtime tools |
| `SASES_NODE_URL` / `SASES_PUBLIC_URL` | Node registration/public URL |
| `SASES_LINK_BASE` | SASES Link agent base URL |
| `SASES_WG_AGENT_URL` | WireGuard provisioning agent URL |
| `SASES_WG_ALLOWED_IPS` / `SASES_WG_CIDR` | WireGuard/link example network configuration |
| `DEEPSEEK_BASE_URL` / `DASHSCOPE_BASE_URL` | Model provider endpoints |
| `SASES_CDP_URL` | Optional browser CDP endpoint |
| `SASES_VISION_URL` / `SASES_VISION_KEY` | Optional vision provider; key is a secret |
| `SASES_VOICE_*_URL` | Optional voice provider endpoints |
| `SASES_AVATAR_MODERATION_URL` | Optional avatar moderation endpoint |

Set `SASES_SECRET_KEY` explicitly for multi-instance deployments; never commit
its value. A single local instance can generate `data/.jwt_secret` when the
variable is unset.

The default public source values are intentionally non-production placeholders.
No public deployment should reuse a private HZ address or backup path.

## Mobile build-time fields

The Android source release is not preconfigured for any production HZ service.
Set all of these before building an official APK:

- `mobile/android/app/src/main/java/com/sases/mobile/MainActivity.java`
  — HZ/remote web app URL;
- `mobile/android/app/src/main/java/com/sases/mobile/SasesSelfUpdate.java`
  — update-feed host and HTTPS feed/download URLs;
- `mobile/capacitor.config.json` — Capacitor server URL.

The public repository intentionally ships placeholder values. Self-update
checks remain restricted to the configured HTTPS feed host; do not add an
untrusted or plain-HTTP update source.

## Verification

Run before publishing:

```bash
python scripts/open_source_preflight.py
python scripts/open_source_preflight.py --history
```

The preflight flags private HZ/link network defaults, old public remote hosts,
credentials, personal paths and private production files. Endpoint changes
must be followed by a real browser or device smoke test using the intended
source/feed host. Production HZ topology, credentials, `.env`, ledger data and
backups must stay outside the public repository.
