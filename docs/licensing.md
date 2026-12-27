# SASES licensing decision

## Decision

SASES Project chose a dual-licensing model on 2026-12-22:

```text
sases-core (public core): AGPL-3.0-only
  includes credits code and credit v2 code; v2 remains disabled pending
  real peers/quorum, key management and security audit
sases-desktop (PyQt6 desktop): GPLv3, separate public repository
private production state: ledger data, balances, signing private keys,
  .env, HZ topology, backups and admin credentials
closed-source commercial use: written SASES Commercial License required
closed-source commercial desktop: separate SASES and PyQt6 commercial licenses
```

The licensor recorded for commercial authorization is:

```text
SASES Project (SASES 项目方)
lhs1527959260@gmail.com
```

The commercial framework is in [COMMERCIAL-LICENSE.md](../COMMERCIAL-LICENSE.md).
It is a draft framework, not a standalone license grant. A paid engagement
requires a written Commercial License Order accepted by SASES Project.

## Why AGPL-3.0 instead of Apache-2.0

Apache-2.0 is permissive and permits closed-source commercial use without a
separate permission. That does not match the project requirement that
closed-source commercial use must be authorized.

AGPL-3.0 keeps the community edition open source while requiring source-code
compliance for network use and modified distributions. Closed-source use is
then available only under the separate commercial license. AGPL-3.0 does not
restrict commercial use that complies with AGPL; it restricts the closed-source
alternative.

## Current repository visibility

The production repository `SI-sases/sases` was switched to private on
2026-12-22. The remote branch/history still predates this local AGPL and
commercial-license work; no local commits or pushes were made by that change.
The public community repository has not yet been created from clean history.

## Relationship to the current repository

The repository currently still contains a mixed production layout:

```text
launcher/       PyQt6 desktop code
core/           community core and some private service code
mobile/         mobile prototype and production shell
docs/           public and private operational documentation
```

The current root has been switched to AGPL-3.0-only. The previous MIT license
is retained outside the working tree as a release backup for audit. The public
release must still use a clean repository and the planned split:

```text
sases-core  AGPL-3.0-only
sases-desktop    GPLv3
sases-cloud      private
sases-infra      private
```

Do not publish the current production Git history. The open-source preflight
still reports:

```text
license.json
docs/private-hive-deployment.md
```

in history. Public publication requires a clean-history repository.

## Attribution to common dual-licensing models

The structure is informed by common open-source/commercial dual-licensing
practices, including:

- MySQL: GPL community license plus commercial licensing;
- Qt: open-source LGPLv3/GPLv3 plus commercial licensing;
- Grafana: AGPLv3 community edition plus commercial/enterprise offerings.

The SASES commercial framework is original to SASES Project and is not copied
from those projects. Their terms are referenced only as licensing-structure
examples. Commercial terms still need review by qualified counsel before a
paid engagement.

## Names that must not be confused

- [LICENSE](../LICENSE): project license text, now AGPL-3.0-only.
- [COMMERCIAL-LICENSE.md](../COMMERCIAL-LICENSE.md): commercial framework and
  ordering contact.
- `license.json`: a local device-authorization data file, not the project
  license. It must never be published or committed.
