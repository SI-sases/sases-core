import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


subagent = _load(ROOT / "harness_modules" / "subagent" / "main.py", "sases_subagent_budget_test")
run_python = _load(ROOT / "harness_modules" / "run_python" / "main.py", "sases_run_python_path_test")
test_run = _load(ROOT / "harness_modules" / "test_run" / "main.py", "sases_test_run_bridge")


def test_subagent_role_defaults_and_caps():
    assert subagent._step_budget({}, "code_reviewer") == (12, 180000)
    assert subagent._step_budget({}, "tester") == (10, 150000)
    assert subagent._step_budget({}, "log_analyst") == (8, 120000)
    assert subagent._step_budget({}, "") == (8, 120000)
    assert subagent._step_budget({"max_steps": 20}, "code_reviewer") == (20, 240000)
    assert subagent._step_budget({"max_steps": 99}, "code_reviewer") == (24, 240000)
    assert subagent._step_budget({"max_steps": 12, "budget_tokens": 50000}, "code_reviewer") == (12, 50000)


def test_subagent_manifest_matches_new_budget_defaults():
    manifest = json.loads(
        (ROOT / "harness_modules" / "subagent" / "manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["params"]["max_steps"]["default"] == 8
    assert manifest["params"]["budget_tokens"]["default"] == 150000


def test_run_python_can_read_tests_and_mobile():
    result = run_python.run({
        "code": "print(len(open('tests/test_node_editor_layers_timeline.py').read()))"
    })
    assert result["success"], result
    result = run_python.run({
        "code": "print(len(open('mobile/android/app/src/main/AndroidManifest.xml').read()))"
    })
    assert result["success"], result


def test_test_run_rejects_paths_outside_tests():
    result = test_run.run({"tests": ["../outside.py"]})
    assert result["ok"] is False


def test_run_python_read_roots_are_not_write_roots():
    probe = ROOT / "tests" / "_run_python_write_probe.tmp"
    probe.unlink(missing_ok=True)
    try:
        result = run_python.run({
            "code": "open('tests/_run_python_write_probe.tmp', 'w').write('x')"
        })
        assert not result["success"], result
        assert not probe.exists()
    finally:
        probe.unlink(missing_ok=True)
