import base64

from core.security import decrypt_api_key, encrypt_api_key
from core.services.swarm import prompts


def test_api_key_fernet_roundtrip_and_legacy_compat():
    encrypted = encrypt_api_key("sk-test-account-sync")
    assert encrypted.startswith("v2:")
    assert decrypt_api_key(encrypted) == "sk-test-account-sync"
    legacy = base64.b64encode(b"legacy-key").decode()
    assert decrypt_api_key(legacy) == "legacy-key"


def test_legacy_commander_prompt_is_compacted():
    assert len(prompts.COMMANDER_SYSTEM_PROMPT) < 10000
    assert "---STEPS---" in prompts.COMMANDER_SYSTEM_PROMPT
    assert "file_write 铁律" not in prompts.COMMANDER_SYSTEM_PROMPT


def test_main_agi_contract_is_present_and_natural():
    assert "用户把目标委托给主 AGI" in prompts.MAIN_AGI_CONTRACT
    assert "情感陪伴" in prompts.MAIN_AGI_CONTRACT
    assert "子 AGI 是执行资源" in prompts.MAIN_AGI_CONTRACT
