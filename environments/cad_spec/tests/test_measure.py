"""measure.py units: code extraction, exact hole classification, exec timeout."""


import pytest

from cad_spec.measure import (
    AREA_COMPLETENESS_MIN,
    AXIS_TOL,
    COAXIAL_DP,
    PROBE_INSET_FRACTION,
    PROBE_INSET_MIN_MM,
    BuildError,
    build,
    build_and_measure,
    extract_code,
    measure,
)

PLATE = """
import cadquery as cq
result = (cq.Workplane("XY").box(80, 60, 6)
          .faces(">Z").workplane()
          .rect(60, 40, forConstruction=True).vertices().hole(6.5))
"""

FILLETED = """
import cadquery as cq
result = (cq.Workplane("XY").box(80, 60, 6)
          .edges("|Z").fillet(3)
          .faces(">Z").workplane()
          .rect(60, 40, forConstruction=True).vertices().hole(6.5))
"""

COUNTERBORED = """
import cadquery as cq
result = (cq.Workplane("XY").box(80, 60, 6)
          .faces(">Z").workplane().rect(60, 40, forConstruction=True)
          .vertices().cboreHole(6.5, 11, 2))
"""

BLIND_DIMPLES = """
import cadquery as cq
result = (cq.Workplane("XY").box(80, 60, 6)
          .faces(">Z").workplane()
          .rect(60, 40, forConstruction=True).vertices().hole(6.5, depth=1.0))
"""

# Regression: hollow geometry used to report 8 phantom bores (four outer
# fillets d=6 whose axes sit in the cavity, four concave inner corner
# fillets d=4 that are locally bore-like). Zero is the correct answer.
SHELLED_FILLETED_BOX = """
import cadquery as cq
result = (cq.Workplane("XY").box(80, 60, 20)
          .edges("|Z").fillet(3)
          .faces(">Z").shell(-1.0))
"""

BOSS_ON_PLATE = """
import cadquery as cq
result = (cq.Workplane("XY").box(80, 60, 6)
          .faces(">Z").workplane()
          .circle(8).extrude(10))
"""


def _measure_inproc(monkeypatch, code):
    """Production scoring path minus the worker: as if CAD_SPEC_INPROC=1."""
    monkeypatch.setenv("CAD_SPEC_INPROC", "1")
    return build_and_measure(code)


def test_extract_code_prefers_largest_block():
    completion = "Here is a sketch:\n```python\nresult = 1\n```\nAnd the full answer:\n" + \
        "```python\n" + PLATE + "\n```"
    code = extract_code(completion)
    assert "Workplane" in code
    assert "result = 1" not in code


def test_extract_code_dedents_uniformly_indented_block():
    """A fenced block indented four spaces must come out runnable.

    This is the defect that zeroed most of the 0.2.0 baseline: the old
    `\\s*` after the fence ate the newline AND the first line's indentation,
    leaving line 1 at column zero and every later line indented -> a module
    that raises IndentationError before cadquery is ever touched.
    """
    body = "".join("    " + line + "\n" for line in PLATE.strip().splitlines())
    code = extract_code("```python\n" + body + "```")
    assert code.startswith("import cadquery as cq")
    assert "\n    " not in code.split("(", 1)[0]  # no orphaned indent on line 2
    compile(code, "<test>", "exec")  # the real assertion: it is runnable
    assert measure(build(code)).hole_count == 4


def test_extract_code_leaves_column_zero_block_unchanged():
    code = extract_code("```python\n" + PLATE.strip() + "\n```")
    assert code == PLATE.strip()
    compile(code, "<test>", "exec")


def test_unfenced_half_indented_completion_still_fails():
    """Genuinely broken input, and it must stay broken.

    An unfenced answer whose first line sits at column zero while the rest is
    indented has no common prefix, so textwrap.dedent is correctly a no-op.
    Nothing in extract_code can repair it without guessing at the model's
    intent. The fix lives upstream, in tasks.PROMPT_TEMPLATE, which no longer
    presents the example indented or asks for those exact lines back.
    """
    lines = PLATE.strip().splitlines()
    completion = lines[0] + "\n" + "".join("    " + ln + "\n" for ln in lines[1:])
    code = extract_code(completion)
    with pytest.raises(IndentationError):
        compile(code, "<test>", "exec")
    with pytest.raises(BuildError, match="IndentationError"):
        build(code)


def test_plain_plate_has_four_bores():
    m = measure(build(PLATE))
    assert len(m.holes) == 4
    assert all(h.diameter == 6.5 for h in m.holes)


def test_fillets_are_not_holes():
    m = measure(build(FILLETED))
    assert len(m.holes) == 4


def test_counterbore_is_two_coaxial_diameters():
    m = measure(build(COUNTERBORED))
    positions = {(h.x, h.y) for h in m.holes}
    assert len(positions) == 4
    for x, y in positions:
        stack = {h.diameter for h in m.holes if h.x == x and h.y == y}
        assert stack == {6.5, 11.0}


def test_blind_hole_depth_recorded():
    m = measure(build(BLIND_DIMPLES))
    assert m.holes
    assert all(abs(h.depth - 1.0) < 1e-6 for h in m.holes)


def test_shelled_filleted_box_has_no_bores(monkeypatch):
    """Hollow geometry: neither fillet group is a bore.

    Outer fillet walls probe as material just inside their surface (probe
    inset), and the concave inner corner fillets fail the full-cylinder
    area check at ~0.25 coverage.
    """
    assert _measure_inproc(monkeypatch, SHELLED_FILLETED_BOX).holes == []


def test_external_boss_is_not_a_bore(monkeypatch):
    """Convex proud geometry probes as material and stays excluded."""
    assert _measure_inproc(monkeypatch, BOSS_ON_PLATE).holes == []


def test_classifier_constants_are_pinned():
    """Drift guard for the classifier's bare-number contract."""
    assert AXIS_TOL == 1e-6
    assert COAXIAL_DP == 3
    assert PROBE_INSET_FRACTION == 0.05
    assert PROBE_INSET_MIN_MM == 1e-3
    assert AREA_COMPLETENESS_MIN == 0.99


def test_timeout_kills_runaway_code_and_worker_respawns(monkeypatch):
    monkeypatch.setenv("CAD_SPEC_EXEC_TIMEOUT", "2")
    with pytest.raises(BuildError, match="budget"):
        build_and_measure("while True: pass")
    m = build_and_measure(PLATE)
    assert m.solid_count == 1


# --- 0.3.0: datums, merged bore depth, partial bores -------------------------

from cad_spec.measure import _merge_intervals, sandbox_info  # noqa: E402

SYMMETRIC_CUTTER = """
import cadquery as cq
base = cq.Workplane("XY").box(80, 60, 6)
cutters = (cq.Workplane("XY")
           .pushPoints([(-30, -20), (-30, 20), (30, -20), (30, 20)])
           .circle(6.5 / 2).extrude(10, both=True))
result = base.cut(cutters)
"""

SHIFTED_STOCK = """
import cadquery as cq
result = (cq.Workplane("XY").box(80, 60, 6).translate((2, 0, 0))
          .faces(">Z").workplane()
          .rect(60, 40, forConstruction=True).vertices().hole(6.5))
"""

BREAKOUT = """
import cadquery as cq
result = (cq.Workplane("XY").box(80, 60, 6)
          .faces(">Z").workplane()
          .pushPoints([(38.5, -20), (-30, -20), (-30, 20), (30, 20)]).hole(6.5))
"""


def test_merge_intervals():
    assert _merge_intervals([(0, 3), (-3, 0)]) == [(-3, 3)]
    assert _merge_intervals([(0, 1), (2, 3)]) == [(0, 1), (2, 3)]
    assert _merge_intervals([(0, 2), (1, 3), (3, 4)]) == [(0, 4)]
    assert _merge_intervals([]) == []


def test_split_bore_wall_measures_full_depth():
    """P0-2: two stacked 3 mm faces are ONE 6 mm through bore."""
    m = measure(build(SYMMETRIC_CUTTER))
    assert len(m.holes) == 4
    for h in m.holes:
        assert h.depth == 6.0 and h.segments == 1
        assert (h.z_min, h.z_max) == (-3.0, 3.0)


def test_blind_bore_is_one_short_segment():
    m = measure(build(BLIND_DIMPLES))
    assert all(h.segments == 1 and h.z_max == 3.0 and h.z_min == 2.0 for h in m.holes)


def test_envelope_datums_are_recorded():
    """P0-1: sizes are translation-invariant; datums are not."""
    m = measure(build(SHIFTED_STOCK))
    assert (m.x_min, m.x_max) == (-38.0, 42.0)
    assert m.centre == (2.0, 0.0, 0.0)
    assert m.length == 80.0


def test_breakout_is_reported_not_silently_dropped():
    m = measure(build(BREAKOUT))
    assert m.hole_count == 3
    assert len(m.partial_bores) == 1
    pb = m.partial_bores[0]
    assert (pb.x, pb.y) == (38.5, -20.0)
    assert 0.3 < pb.coverage < 0.99


def test_fillets_are_not_reported_as_partial_bores():
    """Quarter-arc fillets sit below PARTIAL_REPORT_MIN: noise, not bores."""
    assert measure(build(FILLETED)).partial_bores == []


def test_whole_workplane_stack_is_measured():
    """Four loose tabs on the stack are four solids, not one tab."""
    code = """
import cadquery as cq
result = (cq.Workplane("XY")
          .pushPoints([(-35, -25), (35, -25), (-35, 25), (35, 25)])
          .box(10, 10, 6, combine=False))
"""
    m = measure(build(code))
    assert m.solid_count == 4
    assert (m.length, m.width) == (80.0, 60.0)


# --- 0.3.0: sandbox -----------------------------------------------------------

posix_only = pytest.mark.skipif(sandbox_info().get("mode") != "fork", reason="fork sandbox is POSIX-only")

TINY = "import cadquery as cq\nresult = cq.Workplane('XY').box(1, 1, 1)\n"


@posix_only
def test_rollouts_cannot_leak_python_state():
    """Rollout A sabotages cadquery; rollout B must not inherit it."""
    with pytest.raises(BuildError):
        build_and_measure("import cadquery as cq\ncq.Workplane.box = None\n" + TINY)
    assert build_and_measure(PLATE).hole_count == 4


@posix_only
def test_rollout_environment_is_scrubbed(monkeypatch):
    from cad_spec.measure import shutdown_worker

    monkeypatch.setenv("CAD_SPEC_TEST_SECRET", "hunter2")
    shutdown_worker()  # respawn so the worker inherits the secret
    try:
        build_and_measure("import os\nassert 'CAD_SPEC_TEST_SECRET' not in os.environ\n" + TINY)
    finally:
        shutdown_worker()


@posix_only
def test_relative_writes_land_in_a_deleted_temp_dir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    build_and_measure("open('side_effect.txt', 'w').write('x')\n" + TINY)
    assert not (tmp_path / "side_effect.txt").exists()


@posix_only
def test_memory_bomb_is_contained():
    with pytest.raises(BuildError, match=r"MemoryError|memory|crashed"):
        build_and_measure("x = bytearray(64 * 1024 ** 3)\n")
    assert build_and_measure(PLATE).hole_count == 4


@posix_only
def test_file_size_limit():
    with pytest.raises(BuildError):
        build_and_measure("open('big.bin', 'wb').write(b'0' * (64 << 20))\n" + TINY)


def test_sandbox_info_describes_mode(monkeypatch):
    monkeypatch.setenv("CAD_SPEC_INPROC", "1")
    assert sandbox_info() == {"mode": "inproc", "isolated": False}


# --- 0.4.0: trusted measurement, topology, sandbox fixes ----------------------

from cad_spec.measure import build_brep, load_brep  # noqa: E402

FAKE_RESULT = """
import cadquery as cq, math
class Result:
    wrapped = cq.Workplane("XY").box(1, 1, 1).val().wrapped
    def BoundingBox(self):
        return cq.Workplane("XY").box(80, 60, 6).val().BoundingBox()
    def Volume(self):
        return 80 * 60 * 6 - 4 * math.pi * 3.25 ** 2 * 6
result = Result()
"""


def test_brep_round_trip_preserves_the_part():
    m = measure(load_brep(build_brep(PLATE)))
    assert (m.length, m.width, m.thickness, m.hole_count) == (80.0, 60.0, 6.0, 4)
    assert m.valid and m.shell_count == 1 and m.loose_count == 0


def test_fake_result_object_is_measured_by_its_real_geometry():
    """Audit F03: the object's own BoundingBox/Volume are never called."""
    m = measure(build(FAKE_RESULT))
    assert (m.length, m.width, m.thickness, m.hole_count) == (1.0, 1.0, 1.0, 0)


def test_garbage_brep_is_rejected():
    with pytest.raises(BuildError):
        load_brep(b"not a brep file")


def test_membrane_is_not_open():
    m = measure(build(PLATE.replace(".hole(6.5)", ".hole(6.5, depth=5.995)")))
    assert m.hole_count == 4 and not any(h.open for h in m.holes)
    assert all(h.open for h in measure(build(PLATE)).holes)


def test_cavity_adds_a_shell_and_loose_face_is_counted():
    cavity = measure(build(PLATE + '\nresult = result.cut(cq.Workplane("XY").box(10, 10, 2))\n'))
    assert cavity.solid_count == 1 and cavity.shell_count == 2
    loose = measure(build(PLATE + "\nresult = cq.Compound.makeCompound("
                          "[result.val(), cq.Face.makePlane(5, 5, cq.Vector(0, 0, 0))])\n"))
    assert loose.loose_count > 0


def test_sketch_only_is_not_a_part():
    with pytest.raises(BuildError, match=r"no solid|no CadQuery shape"):
        measure(build("import cadquery as cq\nresult = cq.Sketch().rect(80, 60)\n"))


@posix_only
def test_fake_result_object_through_the_sandbox():
    m = build_and_measure(FAKE_RESULT)
    assert m.length == 1.0 and m.hole_count == 0


@posix_only
def test_child_cannot_reach_the_worker_pipe():
    """Audit F01: inherited descriptors are closed; writing to them fails."""
    probe = """
import os
open_fds = []
for fd in range(3, 256):
    try:
        os.fstat(fd)
        open_fds.append(fd)
    except OSError:
        pass
# Only the result pipe (and whatever the kernel itself opens) may remain.
assert len(open_fds) <= 3, open_fds
"""
    build_and_measure(probe + TINY)


@posix_only
def test_descendants_are_killed_with_the_rollout(tmp_path):
    """Audit F02: a process the rollout leaves behind dies with it."""
    import time

    marker = tmp_path / "grandchild.pid"
    code = f"""
import os, time
pid = os.fork()
if pid == 0:
    time.sleep(60)
    os._exit(0)
open({str(marker)!r}, "w").write(str(pid))
""" + TINY
    started = time.monotonic()
    build_and_measure(code)
    assert time.monotonic() - started < 5, "a finished rollout must not wait for its descendants"
    pid = int(marker.read_text())
    time.sleep(0.5)
    # Killed and gone, or a zombie awaiting reaping by init: never running.
    try:
        with open(f"/proc/{pid}/stat") as fh:
            state = fh.read().rsplit(")", 1)[1].split()[0]
    except FileNotFoundError:
        return
    assert state == "Z", f"descendant still running (state {state})"


@posix_only
def test_memory_limit_setting_is_honoured(monkeypatch):
    """Audit F08: CAD_SPEC_MEM_MB used to be erased before it was read."""
    from cad_spec.measure import shutdown_worker

    monkeypatch.setenv("CAD_SPEC_MEM_MB", "200")
    shutdown_worker()
    try:
        with pytest.raises(BuildError, match=r"MemoryError|memory|crashed|without a result"):
            build_and_measure("x = bytearray(600 * 1024 * 1024)\n" + TINY)
    finally:
        monkeypatch.delenv("CAD_SPEC_MEM_MB")
        shutdown_worker()
    assert build_and_measure(PLATE).hole_count == 4


# --- 0.4.1: a scorer that cannot run must never produce a score ---------------

def test_missing_cadquery_is_scorer_unavailable_not_a_score(monkeypatch):
    """Sept 2026: without the venv, every answer was scored as unbuildable."""
    import builtins
    import sys

    from cad_spec.measure import ScorerUnavailableError, require_cadquery
    from cad_spec.rubric import score
    from cad_spec.tasks import TASKS, reference_solution

    real_import = builtins.__import__

    def no_cadquery(name, *args, **kwargs):
        if name == "cadquery" or name.startswith("cadquery."):
            raise ImportError("No module named 'cadquery'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setenv("CAD_SPEC_INPROC", "1")
    monkeypatch.setattr(builtins, "__import__", no_cadquery)
    monkeypatch.delitem(sys.modules, "cadquery", raising=False)
    with pytest.raises(ScorerUnavailableError, match="Activate the environment"):
        require_cadquery()
    with pytest.raises(ScorerUnavailableError):
        score(reference_solution(TASKS[0]), TASKS[0])  # must raise, not return 0


def test_scorer_unavailable_is_not_a_build_error():
    from cad_spec.measure import ScorerUnavailableError

    assert not issubclass(ScorerUnavailableError, BuildError)


# --- failure analysis: record where an error was raised (never scored) ------

def test_error_records_where_it_was_raised():
    from cad_spec.measure import _exec_result

    with pytest.raises(BuildError, match=r"^execution failed \[raised in model code\]: ValueError"):
        _exec_result("n = int('abc')")
    cq_origin = r"^execution failed \[raised in cadquery: [\w.]+\]: .*No pending wires"
    with pytest.raises(BuildError, match=cq_origin):
        _exec_result("import cadquery as cq\nresult = cq.Workplane('XY').extrude(5)")


def test_origin_tag_survives_the_error_cap():
    """Through the real sandbox, where error text is capped: a long pybind
    message (every accepted signature listed) must keep its origin tag."""
    code = ("import cadquery as cq\nresult = cq.Workplane('XY').box(20, 20, 4)"
            ".faces('>Z').workplane().hole(11.0, 'through')")
    with pytest.raises(BuildError) as info:
        build_and_measure(code)
    assert str(info.value).startswith("execution failed [raised in cadquery"), str(info.value)[:120]


# --- diagnostics: bores along the wrong axis (never scored) -----------------

def test_off_axis_bores_are_counted_not_scored():
    import cadquery as cq

    from cad_spec.measure import measure

    side = cq.Workplane("XY").box(40, 30, 10).faces(">X").workplane().hole(4).val()
    m = measure(side)
    assert m.off_axis_bores == 1 and m.hole_count == 0
    twice = cq.Workplane("XY").box(40, 30, 10).faces(">X").workplane().pushPoints([(-6, 0), (6, 0)]).hole(3).val()
    assert measure(twice).off_axis_bores == 2
    rounded = cq.Workplane("XY").box(40, 30, 10).edges("|X").fillet(2).val()
    assert measure(rounded).off_axis_bores == 0  # convex rounds are not bores
    plate = cq.Workplane("XY").box(40, 30, 10).faces(">Z").workplane().rect(20, 10, forConstruction=True)
    normal = measure(plate.vertices().hole(4).val())
    assert normal.off_axis_bores == 0 and normal.hole_count == 4


# --- 0.6.0: retry once on a fresh worker after a scorer-side fault ------------
#
# A rare Windows "worker fault: MemoryError" came from system commit exhaustion,
# not from the answer (diagnosis of 27 Nov 2026). An answer whose run ends in a
# scorer-side fault label ("worker fault:", "scorer worker died", "isolated
# scorer failed") is run once more on a fresh worker; a second failure keeps
# the error text unchanged. Model failures and budget overruns are never rerun.
#
# The model code below counts its own runs in a file at an absolute path (the
# fork child keeps write access to it) and faults on the runs it is told to.
# The fault is a `wrapped` property that raises RuntimeError: it escapes the
# "execution failed" wrapper (which covers only the exec of the code) and is
# reported as "worker fault: RuntimeError: transient fault" in both modes.
# Truth comes from construction: the counter is written by the model code, the
# plate is PLATE (80 x 60 x 6, four through holes) or the task's reference.

import os  # noqa: E402
import textwrap  # noqa: E402

_FAULT_TEXT = "worker fault: RuntimeError: transient fault"

_MODES = [
    pytest.param("reuse", id="reuse"),
    pytest.param(
        "fork", id="fork", marks=pytest.mark.skipif(not hasattr(os, "fork"), reason="fork sandbox is POSIX-only")
    ),
]


@pytest.fixture
def sandbox(request, monkeypatch):
    """A fresh worker in the requested sandbox mode, stopped afterwards."""
    from cad_spec.measure import shutdown_worker

    monkeypatch.setenv("CAD_SPEC_SANDBOX", request.param)
    monkeypatch.delenv("CAD_SPEC_INPROC", raising=False)
    shutdown_worker()
    assert sandbox_info()["mode"] == request.param
    yield request.param
    shutdown_worker()


def _counted(counter, body: str, *, fault_runs: int, fault: str = "raise") -> str:
    """Model code that appends one byte to `counter` per run, then runs `body`
    and, on runs 1..fault_runs, replaces the result with a faulting object
    ("raise") or kills its own process ("exit")."""
    faults = {
        "raise": (
            "    class _Faulty:\n"
            "        @property\n"
            "        def wrapped(self):\n"
            "            raise RuntimeError('transient fault')\n"
            "    result = _Faulty()\n"
        ),
        "exit": "    os._exit(1)\n",
    }
    head = (
        "import os\n"
        f"with open({str(counter)!r}, 'a') as _fh:\n"
        "    _fh.write('x')\n"
        f"with open({str(counter)!r}) as _fh:\n"
        "    _run = len(_fh.read())\n"
    )
    return head + textwrap.dedent(body).strip() + "\n" + f"if _run <= {fault_runs}:\n" + faults[fault]


def _runs(counter) -> int:
    return len(counter.read_text()) if counter.exists() else 0


@pytest.mark.parametrize("sandbox", _MODES, indirect=True)
def test_worker_fault_is_retried_once_on_a_fresh_worker(sandbox, tmp_path):
    import cad_spec.measure as measure_mod

    build_and_measure(TINY)  # a warm worker that the fault leaves alive
    before = measure_mod._worker.proc.pid
    counter = tmp_path / "runs.txt"
    m = build_and_measure(_counted(counter, PLATE, fault_runs=1))
    assert _runs(counter) == 2
    assert measure_mod._worker.proc.pid != before, "the rerun must run on a fresh worker"
    assert m.hole_count == 4 and m.solid_count == 1
    assert (round(m.length, 6), round(m.width, 6), round(m.thickness, 6)) == (80.0, 60.0, 6.0)


@pytest.mark.parametrize("sandbox", _MODES, indirect=True)
def test_worker_fault_every_time_keeps_the_error_text(sandbox, tmp_path):
    counter = tmp_path / "runs.txt"
    with pytest.raises(BuildError) as info:
        build_and_measure(_counted(counter, PLATE, fault_runs=99))
    assert str(info.value) == _FAULT_TEXT
    assert _runs(counter) == 2  # one retry, never more


@pytest.mark.parametrize("sandbox", _MODES, indirect=True)
def test_retry_reaches_the_reward(sandbox, tmp_path):
    """Through the rubric: fault once -> the reference scores 1.0; fault every
    time -> reward 0, not parsed, with the unchanged error text."""
    from cad_spec.rubric import score
    from cad_spec.tasks import TASKS, reference_solution

    spec = TASKS[0]
    once = score(_counted(tmp_path / "once.txt", reference_solution(spec), fault_runs=1), spec)
    assert once.parsed and once.reward == 1.0
    always = score(_counted(tmp_path / "always.txt", reference_solution(spec), fault_runs=99), spec)
    assert always.reward == 0.0 and not always.parsed
    assert always.error == _FAULT_TEXT


def test_dead_reuse_worker_is_retried_once(monkeypatch, tmp_path):
    """Reuse mode: model code that kills the worker process mid-run."""
    from cad_spec.measure import shutdown_worker

    monkeypatch.setenv("CAD_SPEC_SANDBOX", "reuse")
    monkeypatch.delenv("CAD_SPEC_INPROC", raising=False)
    shutdown_worker()
    counter = tmp_path / "runs.txt"
    try:
        m = build_and_measure(_counted(counter, PLATE, fault_runs=1, fault="exit"))
    finally:
        shutdown_worker()
    assert _runs(counter) == 2 and m.hole_count == 4


@pytest.mark.parametrize("sandbox", _MODES, indirect=True)
def test_model_failure_is_not_retried(sandbox, tmp_path):
    """P30: only scorer-side faults are rerun. An exception in model code is
    the answer's own failure and runs exactly once."""
    counter = tmp_path / "runs.txt"
    with pytest.raises(BuildError) as info:
        build_and_measure(_counted(counter, "raise ValueError('model bug')", fault_runs=0))
    assert str(info.value) == "execution failed [raised in model code]: ValueError: model bug"
    assert _runs(counter) == 1


@pytest.mark.parametrize("sandbox", _MODES, indirect=True)
def test_budget_overrun_is_not_retried(sandbox, tmp_path, monkeypatch):
    monkeypatch.setenv("CAD_SPEC_EXEC_TIMEOUT", "2")
    counter = tmp_path / "runs.txt"
    with pytest.raises(BuildError) as info:
        build_and_measure(_counted(counter, "while True:\n    pass", fault_runs=0))
    assert str(info.value) == "model code exceeded 2s execution budget"
    assert _runs(counter) == 1


class _StubWorker:
    """Replays scripted outcomes for build_and_measure's retry logic: an
    exception instance is raised, anything else is returned."""

    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = 0
        self.events = []  # "call" and "shutdown", in order

    def call(self, code, *, strict=False):
        self.calls += 1
        self.events.append("call")
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


def _stub(monkeypatch, outcomes):
    import cad_spec.measure as measure_mod

    stub = _StubWorker(outcomes)
    monkeypatch.delenv("CAD_SPEC_INPROC", raising=False)
    monkeypatch.setattr(measure_mod, "_get_worker", lambda: stub)
    monkeypatch.setattr(measure_mod, "shutdown_worker", lambda: stub.events.append("shutdown"))
    return stub


@pytest.mark.parametrize(
    "first",
    [
        BuildError("worker fault: MemoryError: "),
        BuildError("scorer worker died while executing model code"),
        RuntimeError("pipe glitch"),  # becomes "isolated scorer failed: RuntimeError: pipe glitch"
    ],
    ids=["worker-fault", "worker-died", "isolated-scorer-failed"],
)
def test_each_fault_label_gets_one_retry(monkeypatch, first):
    sentinel = object()
    stub = _stub(monkeypatch, [first, sentinel])
    assert build_and_measure("result = 1") is sentinel
    assert stub.calls == 2
    assert stub.events[-2:] == ["shutdown", "call"]  # the rerun goes to a fresh worker


def test_second_failure_is_raised_unchanged(monkeypatch):
    """The retry's own outcome is the verdict: its error text is kept as is."""
    stub = _stub(monkeypatch, [RuntimeError("pipe glitch"), RuntimeError("pipe glitch")])
    with pytest.raises(BuildError) as info:
        build_and_measure("result = 1")
    assert str(info.value) == "isolated scorer failed: RuntimeError: pipe glitch"
    assert stub.calls == 2


@pytest.mark.parametrize(
    "text",
    [
        "execution failed [raised in model code]: MemoryError: ",
        "model code exceeded 10s execution budget",
        "model code exceeded the memory budget",
        "rollout process exited without a result",
        "code did not define `result`",
    ],
)
def test_model_failure_labels_get_no_retry(monkeypatch, text):
    stub = _stub(monkeypatch, [BuildError(text)])
    with pytest.raises(BuildError) as info:
        build_and_measure("result = 1")
    assert str(info.value) == text
    assert stub.events == ["call"]  # no rerun, worker kept


def test_unavailable_scorer_on_retry_is_not_a_score(monkeypatch):
    from cad_spec.measure import ScorerUnavailableError

    _stub(monkeypatch, [BuildError("worker fault: MemoryError: "), ScorerUnavailableError("no kernel")])
    with pytest.raises(ScorerUnavailableError):
        build_and_measure("result = 1")
