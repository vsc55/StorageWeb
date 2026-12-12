"""El informe de la prueba del navegador (tests/integration/web/test_browser.py): cuando falla, dice qué escenarios."""
from __future__ import annotations

from tests.integration.web.test_browser import failures

TAP = """TAP version 13
# Subtest: uno
ok 1 - uno
# Subtest: dos
not ok 2 - dos
  ---
  error: 'Expected values to be strictly equal'
  actual: 'unknown'
  ...
# Subtest: tres
ok 3 - tres
# tests 3
# pass 2
# fail 1
"""

SPEC = """\u2714 uno (10ms)
\u2716 dos (20ms)
  AssertionError: actual 'unknown'
\u2716 failing tests:
"""


def test_the_failing_scenarios_come_first():
    found = failures(TAP)
    assert found.startswith("not ok 2 - dos") and "actual: 'unknown'" in found and "ok 1 - uno" not in found
    spec = failures(SPEC)
    assert spec.startswith("\u2716 dos") and "failing tests" not in spec.splitlines()[0]
    assert failures("ok 1 - uno\n") == ""
