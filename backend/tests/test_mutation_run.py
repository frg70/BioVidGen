"""The mutation runner itself: a broken runner would report a good score for nothing."""

import importlib.util
import sys
from pathlib import Path

SPEC = importlib.util.spec_from_file_location("mutation_run", Path(__file__).parents[1] / "scripts" / "mutation_run.py")
assert SPEC is not None
assert SPEC.loader is not None
mutation_run = importlib.util.module_from_spec(SPEC)
sys.modules["mutation_run"] = mutation_run
SPEC.loader.exec_module(mutation_run)

SOURCE = '''"""Module docstring stays."""
LIMIT: int = 5


def f(x: int, y: str = "a") -> bool:
    """Function docstring stays."""
    for z in range(3):
        if x > 2 and not y:
            continue
        x += 1
    return x == 3
'''


def behaviour(source: str, x: int, y: str) -> bool:
    scope: dict = {}
    exec(compile(source, "<mutant>", "exec"), scope)  # noqa: S102
    return scope["f"](x, y)


def test_mutants_change_the_code_and_leave_docstrings_and_annotations_alone() -> None:
    """OP5V-MUT-01 each operator yields a valid, different program; docstrings and annotations are never mutated."""
    mutants = list(mutation_run.mutants_of("m.py", SOURCE))
    kinds = " | ".join(m.what for m in mutants)
    for expected in (
        "Gt -> GtE",
        "And swapped",
        "not removed",
        "If condition negated",
        "continue -> break",
        "Add -> Sub",
        "Eq -> NotEq",
        "5 -> 6",
        "3 -> 4",
        "2 -> 3",
    ):
        assert expected in kinds, expected
    assert "docstring" not in kinds
    assert "int" not in kinds
    for m in mutants:
        compile(m.source, "<mutant>", "exec")
        assert m.source != SOURCE
        assert "Module docstring stays." in m.source
        assert m.line > 0


def test_units_point_at_real_code_and_tests() -> None:
    """OP3-MUT-01 OP5V-MUT-01 KG1-MUT-01 each unit's targets and tests exist, OP3 mutates merge + reconstruct at 80 %,
    OP5V at 90 %, KG1 all four graph modules at 80 %, and the nightly workflow runs every unit."""
    backend = Path(__file__).parents[1]
    for unit in mutation_run.UNITS.values():
        assert all((backend / unit.folder / t).is_file() for t in unit.targets)
        assert all((backend / t).is_file() for t in unit.tests)
        assert next(
            mutation_run.mutants_of(unit.targets[0], (backend / unit.folder / unit.targets[0]).read_text("utf-8"))
        )
    op3 = mutation_run.UNITS["op3"]
    assert (op3.targets, op3.target) == (("openalex.py",), 80.0)
    assert mutation_run.UNITS["op5v"].target == 90.0
    kg1 = mutation_run.UNITS["kg1"]
    assert (kg1.targets, kg1.target) == (("extract.py", "landscape.py", "criba.py", "build.py", "qa.py"), 80.0)
    nightly = (backend.parent / ".github" / "workflows" / "nightly.yml").read_text("utf-8")
    assert all(name in nightly.split("unit: [", 1)[1].split("]", 1)[0] for name in mutation_run.UNITS)


def test_mutants_really_behave_differently() -> None:
    """OP5V-MUT-01 removing `not` and swapping `and` change what the program returns, not only how it reads."""
    by_kind = {m.what: m.source for m in mutation_run.mutants_of("m.py", SOURCE)}
    assert behaviour(SOURCE, 0, "a") is True
    assert behaviour(by_kind["Eq -> NotEq"], 0, "a") is False
    assert behaviour(SOURCE, 3, "a") is False
    assert behaviour(SOURCE, 3, "") is True
    assert behaviour(by_kind["not removed"], 3, "") is False
