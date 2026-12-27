# Release and Hotfix Package Cleanup

Date: 2026-12-25

## Decision

Old release candidates, old client/hotfix packages, and old APK files are disposable. Current active update files and current server schema files are retained. Databases, uploads, configuration, source code, and DB backups were not deleted.

## HZ live downloads

Before:

- files: 381
- size: 7.4 GB
- portable release candidates: 65 files, about 7.29 GB
- client/hotfix packages: 85 files, about 229 MB
- manifests: 201 files, about 0.2 MB

Removed:

- 173 old package/APK files
- about 7,566 MB

Retained:

- all client_version*.json manifests (small audit/history metadata)
- current active package: sases-client-20261220.64-wisdomedit1.zip
- current server package: sases-server-20261224.f15.zip
- remote_b schema files and 主AGI.md
- latest APK sases-1.15.apk

After:

- files: 208
- size: about 8.4 MB

Note: historical manifests were retained, but the old packages they referenced were intentionally removed.

## HZ archive

- old /tmp/hz-server-backup-20261225/sases-unified.tar (7.5 GB) removed
- current-state archive: /tmp/hz-server-current-20261225/sases-unified-current.tar (80 MB, tar list valid)
- HZ health: 200 after cleanup
- current active package URL: 200

## Local live data

- old data/*.zip packages removed except current sases-client-20261220.64-wisdomedit1.zip
- before/delete/keep manifests saved under:
  D:\\sases-backups\\20261225\\release-package-cleanup
- D: immutable backups were not deleted

## Not deleted

- users.db and other databases
- uploads and artifacts
- .env and keys
- HZ /root/backups
- source code
- D: full/delta backup archives

## Verification

- HZ SASES health: 200
- HZ current package download: 200
- HZ current-state tar list: valid
- local current package retained
- old package cleanup manifests saved

## Local current-state archive

- copied from HZ: /tmp/hz-server-current-20261225/sases-unified-current.tar
- local path: D:\sases-backups\20261225\servers\hz\sases-unified-current-20261225.tar
- local bytes: 83,558,400
- local tar -tf: valid
- old 7.5 GB historical archive remains deleted from HZ

