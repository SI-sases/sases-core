"""Credit v2 proposal/sign endpoints. Requires Hive token for mutation."""
import os

from fastapi import APIRouter, Header, HTTPException

from core.services import credit_consensus_service as consensus

router = APIRouter(prefix="/hive/credit-v2", tags=["credit-v2"])


def _require_hive_token(authorization: str) -> None:
    expected = os.environ.get("HIVE_TOKEN", "")
    if expected and authorization != "Bearer " + expected:
        raise HTTPException(status_code=401, detail="invalid hive token")


@router.post("/proposals")
async def create_proposal(body: dict, authorization: str = Header("")):
    _require_hive_token(authorization)
    try:
        return await consensus.create_proposal(body.get("event") or body)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/sign")
def sign_proposal(body: dict, authorization: str = Header("")):
    _require_hive_token(authorization)
    try:
        return consensus.sign_peer_proposal(
            str(body.get("proposal_id") or ""),
            str(body.get("proposer_node") or ""),
            body.get("event") or {},
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/proposals/{proposal_id}")
def get_proposal(proposal_id: str, authorization: str = Header("")):
    _require_hive_token(authorization)
    result = consensus.get_proposal(proposal_id)
    if not result:
        raise HTTPException(status_code=404, detail="proposal not found")
    return result


@router.post("/proposals/{proposal_id}/commit")
def commit_proposal(proposal_id: str, authorization: str = Header("")):
    _require_hive_token(authorization)
    try:
        return consensus.commit_proposal(proposal_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
