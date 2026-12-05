"""Verifiers wrapper, v1 API (verifiers 0.4 and later; 0.3.1 ships it too).

verifiers 0.4 removed the v0 API that environment.py uses (Rubric,
SingleTurnEnv). Its v1 stack finds an environment by importing the package
named by the taskset id and reading its `__all__`: taskset id "cad-spec"
imports `cad_spec`, which exports CadSpecTaskset and CadSpecHarness lazily, so
`import cad_spec` still needs nothing but CadQuery.

Same judgement as the v0 environment: every signal comes from
environment.reward_functions, called with the same arguments, so a completion
earns the same reward and diagnostics under both APIs. One build per rollout:
the first signal computes them all and the rest reuse the result.

    vf-run cad-spec --env.taskset.tier L4 --env.taskset.task.reward binary
    vf-validate cad-spec     # model-free: each task's reference earns 1.0

verifiers.v1 imports fcntl, so this module cannot import on Windows (tested on Linux;
macOS is untested).
"""

from __future__ import annotations

import asyncio
import threading
from collections import OrderedDict
from collections.abc import Iterator
from typing import Any, Literal, Self

import verifiers.v1 as vf
from pydantic import field_validator
from verifiers.v1.harnesses.null import NullHarness

from .environment import _completion_text, _tiers, reward_functions
from .measure import require_cadquery
from .prompts import system_prompt
from .rubric import SCORER_VERSION, SUPPORTED_VERSIONS
from .tasks import prompt_for, reference_solution

__all__ = [
    "CadSpecData",
    "CadSpecHarness",
    "CadSpecTask",
    "CadSpecTaskConfig",
    "CadSpecTaskset",
    "CadSpecTasksetConfig",
]

# One scorer worker serves the process (measure.py). Scoring runs in a thread so
# the event loop stays free, and this lock keeps two rollouts off its pipe.
_SCORING = threading.Lock()


class CadSpecData(vf.TaskData):
    """One prompt: a plate spec at a tier, from the train or the eval split."""

    spec_id: str = ""
    tier: str = "L0"
    split: Literal["train", "eval"] = "train"


class CadSpecTaskConfig(vf.TaskConfig):
    """Run-time knobs, as in load_environment (`--env.taskset.task.*`)."""

    reward: Literal["continuous", "binary"] = "continuous"
    """continuous: k/n with the build floor (spec_reward). binary: all_pass_reward."""
    diagnostics: bool = True
    """Record the zero-weight diagnostics (built, gates, R1..R9, the other reward)."""
    scorer_version: str | None = None
    """None: the current scorer. "0.4.0" reproduces results published before 0.5.0."""

    @field_validator("scorer_version")
    @classmethod
    def _known_version(cls, value: str | None) -> str | None:
        if value is not None and value not in SUPPORTED_VERSIONS:
            raise ValueError(f"scorer_version must be one of {SUPPORTED_VERSIONS}, got {value!r}")
        return value


# Signals of rollouts being scored, by rollout. verifiers scores a trace's
# metrics before its rewards: the diagnostics leave the signals here and the
# reward takes them, so both come from one build even when rollouts of one
# task are scored concurrently. Bounded in case a scoring call dies between.
_PENDING: OrderedDict[tuple[Any, ...], dict[str, float]] = OrderedDict()
_PENDING_MAX = 4096


class CadSpecTask(vf.Task[CadSpecData, vf.State, CadSpecTaskConfig]):
    """Scores the reply's CadQuery code against the task's spec."""

    def _signals(self, trace_id: Any, text: str, *, keep: bool) -> dict[str, float]:
        """Every signal for one reply, by function name, from one build. `keep`
        leaves them for the next signal of the same rollout."""
        version = self.config.scorer_version or SCORER_VERSION
        key = (trace_id, text, self.data.spec_id, version, self.config.reward, self.config.diagnostics)
        with _SCORING:
            signals = _PENDING.pop(key, None)
            if signals is None:
                funcs, _ = reward_functions(self.config.reward, self.config.diagnostics)
                state: dict[str, Any] = {}  # the v0 per-rollout state: one build for all functions
                info = {"spec_id": self.data.spec_id, "tier": self.data.tier}
                signals = {
                    f.__name__: f(text, answer=self.data.spec_id, info=info, state=state, scorer_version=version)
                    for f in funcs
                }
            if keep:
                _PENDING[key] = signals
                while len(_PENDING) > _PENDING_MAX:
                    _PENDING.popitem(last=False)
            return signals

    def _split(self, signals: dict[str, float], weighted: bool) -> dict[str, float]:
        _, weights = reward_functions(self.config.reward, self.config.diagnostics)
        return {name: value for (name, value), w in zip(signals.items(), weights, strict=True) if (w > 0) == weighted}

    async def _all(self, trace: Any, *, keep: bool) -> dict[str, float]:
        # The v0 input: the rollout's model messages flattened by _completion_text,
        # unstripped (v0 joins every turn of its completion the same way; the
        # default harness answers in one turn). trace.last_reply strips, which
        # breaks extract_code's dedent of an unfenced, uniformly indented answer
        # (blind review, v0.6.0).
        text = _completion_text(trace.assistant_messages)
        return await asyncio.to_thread(self._signals, trace.id, text, keep=keep)

    @vf.reward
    async def reward(self, trace: Any) -> dict[str, float]:
        """The training reward, under its v0 name (spec_reward or all_pass_reward).
        Scored last for a trace: takes the signals the diagnostics left."""
        return self._split(await self._all(trace, keep=False), weighted=True)

    @vf.metric
    async def diagnostics(self, trace: Any) -> dict[str, float]:
        """The zero-weight diagnostics, under their v0 names (built, m_R1_length, ...)."""
        if not self.config.diagnostics:
            return {}
        return self._split(await self._all(trace, keep=True), weighted=False)

    @property
    def key(self) -> str:
        """Durable identity (the default hashes the data, autogenerated idx included)."""
        return f"{self.data.spec_id}/{self.data.tier}/{self.data.split}"

    async def validate(self, runtime: Any) -> bool:
        """Model-free check: the task's reference answer earns full marks."""
        from .environment import SPECS

        answer = reference_solution(SPECS[self.data.spec_id])
        signals = await asyncio.to_thread(self._signals, ("validate",), answer, keep=False)
        return next(iter(signals.values())) == 1.0


class CadSpecTasksetConfig(vf.TasksetConfig):
    """Which rows load (`--env.taskset.*`)."""

    task: CadSpecTaskConfig = CadSpecTaskConfig()
    tier: str | list[str] = "L0"
    """Prompt tier(s), see tasks.TIERS. Several give one taskset over all of them."""
    split: Literal["train", "eval"] = "train"
    """train: the 200 training specs. eval: the 30 held-out specs."""
    hints: bool = False
    """Append the CadQuery cheat-sheet to the system prompt (the registered hint arm)."""

    @field_validator("tier")
    @classmethod
    def _known_tiers(cls, value: str | list[str]) -> str | list[str]:
        _tiers(value)  # raises on an unknown tier
        return value


class CadSpecTaskset(vf.Taskset[CadSpecTask, CadSpecTasksetConfig]):
    """The cad-spec rows, in the order the v0 datasets use (tier, then spec)."""

    def __new__(cls, *args: Any, **kwargs: Any) -> Self:
        # Fail fast, as load_environment does: a scorer that cannot run must stop
        # the taskset from loading, not score every rollout 0 after the model ran.
        # Raises ScorerUnavailableError with the cause. In __new__, not __init__:
        # verifiers 0.5 refuses a Taskset subclass that overrides __init__ (0.4
        # allowed it). Only a construction passes the config; copy.copy (the
        # views: take, include, shuffle) passes nothing and, as before, skips it.
        if args or kwargs:
            require_cadquery()
        return super().__new__(cls)

    def load(self) -> Iterator[CadSpecTask]:
        from .environment import EVAL_SPECS, TRAIN_SPECS

        split = self.config.split
        specs = TRAIN_SPECS if split == "train" else EVAL_SPECS
        system = system_prompt(self.config.hints)
        # `id` and `name` exist on TaskData from verifiers 0.4; 0.3.1's v1 has neither.
        fields = CadSpecData.model_fields
        for tier in _tiers(self.config.tier):
            for spec in specs:
                labels = {"id": f"{spec.id}/{tier}/{split}", "name": f"{spec.id} {tier}"}
                data = CadSpecData(
                    prompt=prompt_for(spec, tier, split),
                    system_prompt=system,
                    spec_id=spec.id,
                    tier=tier,
                    split=split,
                    **{k: v for k, v in labels.items() if k in fields},
                )
                yield CadSpecTask(data, self.config.task)


class CadSpecHarness(NullHarness):
    """Plain chat, no tools and no code execution: the model answers in text and
    the scorer runs the code. Exported so the taskset's default harness is this
    one, not verifiers' `bash`."""
