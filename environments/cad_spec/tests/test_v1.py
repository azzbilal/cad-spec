"""0.6.0: the verifiers v1 taskset (verifiers 0.4 removed the v0 API).

Scoring is exercised offline: a Trace is built by hand with one sampled
assistant message and scored by the task, exactly as verifiers scores a
finished rollout, so no model is called. Truth comes from construction (the
reference answer is correct, prose is not code, the 0.4.0 / 0.5.0 behaviour of
the pocketed part is registered in test_scorer_versions.py) and from the v0
reward functions, which the adapter must reproduce signal for signal.

verifiers.v1 imports fcntl: these tests run on Linux (macOS untested). CI sets
CAD_SPEC_REQUIRE_V1=1 on the Linux lanes so a missing v1 fails instead of
skipping.
"""

from __future__ import annotations

import asyncio
import importlib
import os
import textwrap

import pytest

# verifiers 0.4 resolves verifiers.v1 names lazily, so probe a module that
# really loads the runtime stack (it is the one that needs fcntl).
if os.environ.get("CAD_SPEC_REQUIRE_V1") == "1":
    importlib.import_module("verifiers.v1.trace")  # fail loudly: the lane exists to run this file
pytest.importorskip("verifiers.v1.trace")
import verifiers.v1 as vf
from verifiers.v1.configs.agent import AgentConfig
from verifiers.v1.graph import MessageNode
from verifiers.v1.trace import AgentInfo, Trace, TraceTask
from verifiers.v1.utils import loaders

import cad_spec
import cad_spec.environment as env_mod
from cad_spec.environment import EVAL_SPECS, SPECS, TRAIN_SPECS, _rows, reward_functions
from cad_spec.prompts import system_prompt
from cad_spec.tasks import edit_source, reference_solution
from cad_spec.v1 import (
    CadSpecHarness,
    CadSpecTask,
    CadSpecTaskConfig,
    CadSpecTaskset,
    CadSpecTasksetConfig,
)

SPEC = EVAL_SPECS[0]
POCKETED = reference_solution(SPEC).rstrip() + (
    "\nresult = result.cut(cq.Workplane('XY').rect(2, 2).extrude(100))\n")


def _fenced(code: str) -> str:
    return f"Here is the part.\n\n```python\n{code.strip()}\n```\n"


def _task(spec_id: str = SPEC.id, tier: str = "L1", split: str = "eval", **task_cfg) -> CadSpecTask:
    cfg = CadSpecTasksetConfig(tier=tier, split=split, task=CadSpecTaskConfig(**task_cfg))
    return next(t for t in CadSpecTaskset(cfg) if t.data.spec_id == spec_id)


def _trace(task: CadSpecTask, text: str) -> Trace:
    """A finished one-turn rollout: the model's reply as one sampled message."""
    return Trace(
        task=TraceTask(type=type(task).__name__, data=task.data),
        agent=AgentInfo(config=AgentConfig()),
        nodes=[MessageNode(message=vf.AssistantMessage(content=text), sampled=True)],
    )


def _scored(task: CadSpecTask, text: str) -> Trace:
    trace = _trace(task, text)
    asyncio.run(task.score(trace))
    return trace


def _rewards(trace: Trace) -> dict[str, float]:
    return {name: r.value for name, r in trace.rewards.items() if r is not None}


def _v0(text: str, spec_id: str, tier: str, **kw) -> dict[str, float]:
    """The v0 functions called the way the v0 rubric calls them: the raw
    completion as a v0 message list (not the adapter's extracted text), one
    shared state."""
    funcs, _ = reward_functions(kw.pop("reward", "continuous"), kw.pop("metrics", True))
    state: dict = {}
    completion = [{"role": "assistant", "content": text}]
    info = {"spec_id": spec_id, "tier": tier}
    return {f.__name__: f(completion, answer=spec_id, info=info, state=state, **kw) for f in funcs}


# --- discovery: verifiers' own loaders resolve the taskset id -----------------

def test_taskset_id_resolves_to_the_package_exports():
    assert loaders.taskset_class("cad-spec") is CadSpecTaskset
    assert loaders.taskset_config_type("cad-spec") is CadSpecTasksetConfig
    assert loaders.default_harness_id("cad-spec") == "cad-spec"
    assert loaders.harness_class("cad-spec") is CadSpecHarness
    assert loaders.environment_class("cad-spec").__name__ == "SingleAgentEnv"
    assert cad_spec.CadSpecTaskset is CadSpecTaskset


def test_default_harness_runs_no_code():
    """The model answers in text; only the scorer runs the code."""
    assert CadSpecHarness.EXECUTES_CODE is False
    assert CadSpecHarness.NEEDS_CONTAINER is False


# --- rows: the same prompts as the v0 datasets, in the same order ------------

@pytest.mark.parametrize("split, specs", [("train", TRAIN_SPECS), ("eval", EVAL_SPECS)])
def test_rows_match_the_v0_datasets(split, specs):
    tiers = ["L2", "L4"]
    tasks = list(CadSpecTaskset(CadSpecTasksetConfig(tier=tiers, split=split, hints=True)))
    rows = _rows(specs, tiers, split)
    assert len(tasks) == len(rows) == len(specs) * 2
    for task, row in zip(tasks, rows, strict=True):
        assert task.data.prompt == row["question"]
        assert task.data.spec_id == row["answer"] == row["info"]["spec_id"]
        assert task.data.tier == row["info"]["tier"]
        assert task.data.system_prompt == system_prompt(True)
    assert len({t.key for t in tasks}) == len(tasks)


def test_knobs_do_not_shadow_verifiers_fields():
    """`metrics` and `rewards` on TaskConfig are verifiers' plugged-function maps;
    a cad-spec knob named `metrics` once replaced one with a bool."""
    cfg = CadSpecTaskConfig()
    assert cfg.metrics == {} and cfg.rewards == {} and cfg.diagnostics is True


def test_unknown_tier_and_version_are_refused():
    with pytest.raises(ValueError, match="unknown tier"):
        CadSpecTasksetConfig(tier="L9")
    with pytest.raises(ValueError, match="scorer_version must be one of"):
        CadSpecTaskConfig(scorer_version="0.3.0")


# --- scoring: same signals as the v0 functions --------------------------------

def test_reference_earns_full_marks_with_every_diagnostic():
    trace = _scored(_task(), _fenced(reference_solution(SPEC)))
    assert _rewards(trace) == {"spec_reward": 1.0}
    assert trace.reward == 1.0
    assert trace.metrics["built"] == 1.0 and trace.metrics["gates_passed"] == 1.0
    assert all(trace.metrics[f"m_{n.replace(':', '_')}"] == 1.0 for n in env_mod.CHECK_NAMES)


def test_prose_scores_zero():
    trace = _scored(_task(), "I would use a box with four holes.")
    assert _rewards(trace) == {"spec_reward": 0.0}
    assert trace.metrics["built"] == 0.0


@pytest.mark.parametrize("reward", ["continuous", "binary"])
@pytest.mark.parametrize(
    "case",
    ["reference", "rev_a", "pocketed", "prose", "indented_unfenced"],
)
def test_every_signal_equals_the_v0_function(reward, case):
    tier = "L4" if case == "rev_a" else "L1"
    if case == "indented_unfenced":
        # No fence, every line indented by four spaces: v0 dedents the raw text
        # and builds it. Stripping the reply first (trace.last_reply) would leave
        # the first line flush and the rest indented: an IndentationError.
        text = textwrap.indent(reference_solution(SPEC).strip(), "    ")
    else:
        code = {
            "reference": reference_solution(SPEC),
            "rev_a": reference_solution(edit_source(SPEC)),
            "pocketed": POCKETED,
            "prose": "no code here",
        }[case]
        text = _fenced(code)
    trace = _scored(_task(tier=tier, reward=reward), text)
    expected = _v0(text, SPEC.id, tier, reward=reward)
    main = "spec_reward" if reward == "continuous" else "all_pass_reward"
    if case == "indented_unfenced":
        assert expected[main] == 1.0  # truth: the reference part, which v0 builds
    got = {**_rewards(trace), **trace.metrics}
    assert got == expected
    assert set(_rewards(trace)) == {main}


def test_l4_rev_a_answer_fails_binary():
    """Construction: unedited rev A code is a different part (test_environment)."""
    trace = _scored(_task(tier="L4", reward="binary"), _fenced(reference_solution(edit_source(SPEC))))
    assert _rewards(trace) == {"all_pass_reward": 0.0}
    assert trace.metrics["spec_reward"] < 1.0


def test_scorer_version_is_honoured():
    """Registered behaviour: the pocketed part is full credit under 0.4.0 only."""
    legacy = _scored(_task(scorer_version="0.4.0"), _fenced(POCKETED))
    strict = _scored(_task(), _fenced(POCKETED))
    assert _rewards(legacy) == {"spec_reward": 1.0}
    assert _rewards(strict)["spec_reward"] == pytest.approx(0.9)
    assert strict.metrics["m_R9_no_other_features"] == 0.0


def test_diagnostics_off_records_only_the_reward():
    trace = _scored(_task(diagnostics=False), _fenced(reference_solution(SPEC)))
    assert _rewards(trace) == {"spec_reward": 1.0}
    assert dict(trace.metrics) == {}


def test_one_build_per_trace(monkeypatch):
    """Twelve signals, one scorer run per rollout; a second rollout builds again."""
    calls = []
    real = env_mod.score

    def counting(*args, **kwargs):
        calls.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(env_mod, "score", counting)
    task = _task()
    text = _fenced(reference_solution(SPEC))
    _scored(task, text)
    assert len(calls) == 1
    _scored(task, text)
    assert len(calls) == 2


def test_interleaved_rollouts_of_one_task_build_once_each(monkeypatch):
    """Codex review, v0.6.0: rollout B's diagnostics used to evict rollout A's
    cached build, so A's reward rebuilt (two builds, possibly disagreeing)."""
    calls = []
    real = env_mod.score

    def counting(text, *args, **kwargs):
        calls.append(text)
        return real(text, *args, **kwargs)

    monkeypatch.setattr(env_mod, "score", counting)
    task = _task()
    a = _trace(task, _fenced(reference_solution(SPEC)))
    b = _trace(task, "prose, no code")
    assert a.id != b.id

    async def interleaved():
        da, db = await task.diagnostics(a), await task.diagnostics(b)
        ra, rb = await task.reward(a), await task.reward(b)
        return da, db, ra, rb

    da, db, ra, rb = asyncio.run(interleaved())
    assert len(calls) == 2
    assert (ra, rb) == ({"spec_reward": 1.0}, {"spec_reward": 0.0})
    assert (da["built"], db["built"]) == (1.0, 0.0)


def test_star_import_resolves_every_advertised_name():
    namespace: dict = {}
    exec("from cad_spec import *", namespace)
    assert namespace["CadSpecTaskset"] is CadSpecTaskset


def test_taskset_fails_fast_when_the_scorer_cannot_run(monkeypatch):
    """As load_environment: no taskset with a dead scorer, never a 0 after the model ran."""
    import cad_spec.v1 as v1_mod
    from cad_spec.measure import ScorerUnavailableError

    def dead():
        raise ScorerUnavailableError("CadQuery is not importable (libGL.so.1 missing)")

    monkeypatch.setattr(v1_mod, "require_cadquery", dead)
    with pytest.raises(ScorerUnavailableError):
        CadSpecTaskset(CadSpecTasksetConfig())
    with pytest.raises(ScorerUnavailableError):
        CadSpecTaskset(config=CadSpecTasksetConfig())


def test_taskset_keeps_the_verifiers_05_contract(monkeypatch):
    """0.6.1: verifiers 0.5 refuses a Taskset subclass that defines __init__, so the
    fail-fast check lives in __new__. It runs once per construction and never for
    the views, which copy the taskset (copy.copy calls __new__ with no config)."""
    import cad_spec.v1 as v1_mod

    assert "__init__" not in CadSpecTaskset.__dict__
    calls = []
    monkeypatch.setattr(v1_mod, "require_cadquery", lambda: calls.append(1) or "test")
    cfg = CadSpecTasksetConfig(tier="L0", split="train")
    taskset = CadSpecTaskset(cfg)
    assert taskset.config is cfg and len(calls) == 1
    view = taskset.shuffle(seed=0)  # a copy in verifiers 0.3.1, 0.4 and 0.5
    assert view is not taskset
    assert sorted(t.data.spec_id for t in view) == sorted(s.id for s in TRAIN_SPECS)
    assert len(calls) == 1


def test_validate_scores_the_reference():
    for tier in ("L0", "L4"):
        task = _task(tier=tier, split="train", spec_id=TRAIN_SPECS[0].id)
        assert asyncio.run(task.validate(None)) is True
    assert TRAIN_SPECS[0].id in SPECS
