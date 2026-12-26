"""The parts of the build that change the engine's code."""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if not (ROOT / "small_cc.py").exists():
    pytest.skip("only in a checkout", allow_module_level=True)
sys.path.insert(0, str(ROOT))
import small_cc  # noqa: E402

ONCE = 'define internal fastcc void @"blood$regex.parse$1"(ptr %0) align 64 #3 {\n'
ROWS = 'define internal fastcc void @"blood$rows.gather$1"(ptr %0) align 64 #3 {\n'


def test_only_functions_that_run_once_are_built_for_size():
    body = '  call fastcc void @"blood$regex.parse$1"(ptr %0)\n  ret void\n}\n'
    assert small_cc.shrink(ONCE + body + ROWS + body) == ONCE.replace("align 64 #3", "minsize optsize #3") + body + ROWS + body


def test_a_function_that_only_takes_such_a_type_keeps_its_level():
    line = 'define void @"blood$rows.each"(ptr @"blood$regex.parse$1") align 64 #3 {\n'
    assert small_cc.shrink(line) == line
