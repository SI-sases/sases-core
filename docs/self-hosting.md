# Self-hosting SASES on a cloud server

This guide is for running SASES on your own Linux server. It does not require
access to any private deployment.

This page covers the **public single-node Docker deployment**. For the private
Hive deployment (HZ leader, peers, Hive timers, fence, and private network
binding), use [private-hive-deployment.md](private-hive-deployment.md).

## Requirements

- Ubuntu 22.04 or 24.04
- 2 vCPU / 4 GB RAM minimum
- 20 GB disk
- A domain name (recommended)
- A model API key (for example DeepSeek)

## Quick start with Docker

```bash
git clone https://github.com/SI-sases/sases-core.git
cd sases/deploy/docker
cp .env.example .env
nano .env
docker compose up -d --build
curl http://127.0.0.1:8001/version
```

The service listens on `127.0.0.1:8001` only. Put a reverse proxy in front of it.

Use Docker Compose v2 (`docker compose`). The legacy `docker-compose` v1 CLI is
not supported on current Docker releases and can fail with `ContainerConfig`.

The public Docker Compose service is a **single-node application deployment**.
It does not install the seven Hive maintenance timers, does not initialize a
single-writer fence, and does not include the local avatar ONNX model. Do not
use it as a complete private HZ leader replacement. See
[private-hive-deployment.md](private-hive-deployment.md) for that topology.

If Docker Hub or PyPI is slow or blocked, pass a mirror before building:

```bash
PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple \
  docker compose up -d --build
```

Some cloud networks block Docker Hub or GitHub entirely. Symptom examples:

```text
GnuTLS recv error (-110): The TLS connection was non-properly terminated.
dial tcp ...:443: i/o timeout
```

In that case:

- configure a Docker registry mirror in `/etc/docker/daemon.json`; and
- pass a base image through `BASE_IMAGE` if the mirror uses a different image
  name:

```bash
BASE_IMAGE=registry.example.com/library/python:3.12-slim \
  docker compose build
```

`deploy/docker/docker-compose.yml` forwards `BASE_IMAGE` to the Dockerfile.
Verify the actual deployed commit through `/version`, because a source archive
can contain a stale `BUILD_INFO.json` (see [Build metadata](#build-metadata)).

The image is based on `python:3.12-slim` and does not install `curl`. Its
healthcheck uses Python, so do not override it with a curl-based check.

## Configuration

| Variable | Description |
|---|---|
| `SASES_NODE_ID` | Any stable name for this instance |
| `SASES_DB_PATH` | SQLite path inside the container (`/data/users.db`) |
| `SASES_DISABLE_LOCAL_EMBEDDING` | Set to `1` on cloud servers |
| `EMBEDDING_MODE` | `api` |
| `DEEPSEEK_API_KEY` | Model provider key |
| `SASES_BASE_URL` | Public HTTPS URL |

Do not commit `.env`.

## Build metadata

`/version` reports the commit from `BUILD_INFO.json`. If you deploy from a
source archive instead of a built image, that file can be stale (for example,
it may still name an older branch or commit). Generate it for the exact
checkout/commit you are running:

```bash
python scripts/write_build_info.py
```

The Docker CI workflow runs this step before building. For a source archive
without `.git`, pass explicit values:

```bash
python scripts/write_build_info.py --commit <commit> --branch <branch>
```

Then verify:

```bash
curl -fsS http://127.0.0.1:8001/version
```

Do not treat a successful `/health` as proof that the intended commit is
running. On a cluster node, record the deployed commit with the deployment.

## Local avatar model

The public Dockerfile removes `/app/models/nsfw` and uninstalls `onnxruntime`
to keep the community image small. Local avatar moderation is therefore not
provided by the default public image. If you need it, use the private Hive
deployment and provide the model and runtime explicitly.

## HTTPS with Caddy

Copy `Caddyfile.example` to `Caddyfile`, replace the domain, then run Caddy
with ports 80 and 443. Caddy obtains and renews certificates automatically.

## First login

Open `https://your-domain/` and create the first account. Configure the model
API key in Settings if it is not already provided by `.env`.

## Data and backups

The SQLite database lives in the `data/` volume.

```bash
docker compose stop sases
tar czf sases-backup-$(date +%F).tgz data .env
docker compose start sases
```

A fresh database is not a backup. Starting a new node with an empty database
does not automatically restore users, messages, events, or node state from
another node. Before replacing an existing node, take a backup and explicitly
choose between a clean initialization and a restore. For private Hive nodes,
also check `/hive/reconcile` and `/events`, not only `/nodes`.

To restore, stop the service, extract the archive in place, and start again.

## Upgrade

Back up first. The database is migrated automatically on startup, so a backup is
the only reliable rollback path.

```bash
cd /opt/sases

# 1. Back up the database and environment file
cd deploy/docker
tar czf ../sases-backup-$(date +%F-%H%M).tgz data .env

# 2. Fetch the release you want to run
cd /opt/sases
git fetch --tags
git checkout "$(git describe --tags --abbrev=0)"

# 3. Review configuration changes
cd deploy/docker
diff -u .env.example .env || true

# 4. Rebuild and recreate the container
docker compose up -d --build

# 5. Verify
curl -fsS http://127.0.0.1:8001/version
docker compose ps
docker compose logs --tail=100 sases
```

`git describe --tags --abbrev=0` selects the latest release tag; replace it with the tag you intend to run if needed. If the server cannot reach
Docker Hub or PyPI, set a build mirror before rebuilding:

```bash
PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple \
  docker compose up -d --build
```

Do not use `docker compose down -v`: `-v` deletes the database volume.

### Rolling back

```bash
cd /opt/sases
git checkout <previous-tag>
cd deploy/docker
docker compose up -d --build
```

If the new version has already migrated the database, also restore the backup
taken before the upgrade. Do not assume an older binary can read a newer schema.

### Notes for cloud servers

- Back up to object storage or another machine, not only the same disk.
- Keep `8001` private; expose only `80/443` through Caddy or Nginx.
- Open `22/80/443` in the cloud security group, not just `ufw`.
- Watch disk usage: Docker images and `data/` both grow.
- Run upgrades in a maintenance window and verify `/version` afterwards.

## Firewall

```bash
ufw allow 22/tcp
ufw allow 80/tcp
ufw allow 443/tcp
ufw enable
```

Do not expose port 8001 publicly.

On a cloud VM, also configure the provider security group: allow `22/80/443`
inbound, and keep `8001` closed to the internet. `ufw` alone is not enough if
the security group still allows `8001`.

## Troubleshooting

```bash
docker compose logs -f sases
docker compose ps
curl -v http://127.0.0.1:8001/version
```

If the container exits, check `.env` and the logs first.

## Security notes

- Keep `.env` at mode 600.
- Never commit API keys, databases, or node identities.
- Use HTTPS.
- Take regular backups.
- Restrict registration if the instance is public.
