"""Expose the existing allowlisted AGI pytest runner to the main agent loop."""
import os
import sys


def run(params):
    repo_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    sys.path.insert(0, repo_root)
    os.environ.setdefault("SASES_FS_ROOT", repo_root)
    from agi.test_tools import run as run_tests
    return run_tests(params or {})
