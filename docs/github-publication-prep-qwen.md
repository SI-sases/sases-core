# GitHub Publication Preparation — Local Qwen Deployment

Status: **prepared, not pushed**. Public push requires explicit approval.

## Target

- Repository: `SI-sases/sases`
- Current local branch: `fix/hive-cloud-deployment`
- Document: `docs/local-qwen-sases-deployment.md`
- Document SHA-256: `2E89875AC08FADDA5BE484F361B697E3643EAE2F3DA9A13E44FFC50EC0446AB1`

## Scope

Publish only the generalized deployment guide and, optionally, redacted helper
scripts. Do not publish the rest of the current dirty worktree.

## Verified statements in the guide

- Ollama local model listing and model test work.
- A simple fast/tool-free local-model request can work.
- The API-key model path can complete a normal agent/tool task.
- The reference Qwen2.5-3B strict SASES agent loop returned HTTP 502 from
  `http://127.0.0.1:11434/v1/chat/completions`, and this remains unresolved.
- RTX 3060 hardware and CUDA detection were observed, but `/api/ps` reported
  `size_vram=0`; no claim of Qwen full-chain GPU productivity is made.

## Files allowed in the publication commit

- `docs/local-qwen-sases-deployment.md`
- Optional redacted scripts explicitly listed in the PR body.

## Must not be published

- `.env`, `users.db`, backups, tokens, JWTs, API keys, WireGuard configs
- private hostnames/IPs, internal node topology, user names, SASES IDs
- raw operation history, incident logs, screenshots with account IDs
- model weights unless their license permits redistribution

## Recommended next action

1. Review the guide and this checklist.
2. Approve the exact file list and target branch.
3. Create a dedicated documentation branch from the current repository state.
4. Commit only the approved public files.
5. Push and open a pull request with the verification status and known Qwen
   strict-502 limitation recorded in the PR body.

No push has been performed.
