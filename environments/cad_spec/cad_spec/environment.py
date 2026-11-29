"""Verifiers wrapper, v0 API (verifiers 0.3.x and earlier).

This and v1.py are the only files that depend on the verifiers API. verifiers
0.4 removed the v0 API this file uses (Rubric, SingleTurnEnv): under 0.4 and
later, load_environment raises and points to the v1 taskset in v1.py, which
judges with the same reward functions defined here.

Everything that carries engineering judgement lives in rubric.py and measure.py,
which are plain Python and testable without verifiers, a model, or an account.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from functools import wraps
from typing import Any

import verifiers as vf
from datasets import Dataset

from .measure import require_cadquery
from .prompts import SYSTEM_PROMPT, system_prompt
from .rubric import SCORER_VERSION, SUPPORTED_VERSIONS, Report, score
from .tasks import TIERS, Spec, make_splits, prompt_for

TRAIN_SPECS, EVAL_SPECS = make_splits()
SPECS: dict[str, Spec] = {s.id: s for s in TRAIN_SPECS + EVAL_SPECS}

# SYSTEM_PROMPT is imported from prompts.py, the one copy shared with the runner.
__all__ = ["SYSTEM_PROMPT", "load_environment"]

# Floor awarded to code that executes and yields a solid but satisfies nothing.
# It exists to give a near-zero baseline model a first rung to climb; folding it
# in as a floor (rather than an additive weighted term) keeps the reward scale
# exactly [0, 1] regardless of how any verifiers version combines functions.
PARSE_FLOOR = 0.05


def _completion_text(completion) -> str:
    """Flatten a completion into plain text.

    A rollout may arrive as a plain string, a list of dicts, or a list of
    message OBJECTS (AssistantMessage and friends). Handling only dicts
    silently yields an empty string and scores every rollout zero, which
    looks exactly like a model failure and is not one.
    """
    if isinstance(completion, str):
        return completion
    if completion is None:
        return ""

    parts: list[str] = []
    for message in completion:
        content = message.get("content") if isinstance(message, dict) else getattr(message, "content", None)
        if isinstance(content, str):
            parts.append(content)
        elif isinstance(content, list):
            # content blocks: [{"type": "text", "text": ...}, ...]
            for block in content:
                text = (
                    block.get("text")
                    if isinstance(block, dict)
                    else getattr(block, "text", None)
                )
                if isinstance(text, str):
                    parts.append(text)
    return "\n".join(parts)


def _spec_for(answer, info) -> Spec | None:
    spec_id = (info or {}).get("spec_id", answer)
    return SPECS.get(spec_id)


def _tiers(tier: str | Sequence[str]) -> list[str]:
    tiers = [tier] if isinstance(tier, str) else list(tier)
    for t in tiers:
        if t not in TIERS:
            raise ValueError(f"unknown tier {t!r}; expected one of {TIERS}")
    return tiers


def _rows(specs: Sequence[Spec], tiers: Sequence[str], split: str) -> list[dict]:
    return [
        {
            "question": prompt_for(spec, t, split),
            "answer": spec.id,
            # No top-level "task": verifiers (0.3.x legacy path, used by Hosted
            # Training) decodes a string task as a JSON task payload and rejects
            # every rollout (smoke run of 29 Sep 2026). The tier lives in info.
            "info": {"spec_id": spec.id, "tier": t},
        }
        for t in tiers
        for spec in specs
    ]


def _build_dataset(tiers: Sequence[str] = ("L0",)) -> Dataset:
    return Dataset.from_list(_rows(TRAIN_SPECS, tiers, "train"))


def _build_eval_dataset(tiers: Sequence[str] = ("L0",)) -> Dataset:
    return Dataset.from_list(_rows(EVAL_SPECS, tiers, "eval"))


_STATE_KEY = "_cad_spec_report"


def _report(text: str, spec_id: str, state: Any = None, version: str = SCORER_VERSION) -> Report:
    """One build per rollout, however many reward/metric functions read it.

    The report is shared through the rollout's own `state` dict, which
    verifiers passes to every reward function of that rollout. Before 0.4.0
    a process-wide cache keyed on (text, spec) was used, so two rollouts that
    produced identical code shared one execution; each rollout is now judged
    on its own build. Without a state dict (direct calls) nothing is cached.

    The scorer version is part of the cache key: a report made by one scorer
    is never handed to an environment that asked for another.
    """
    key = (text, spec_id, version)
    if isinstance(state, dict):
        cached = state.get(_STATE_KEY)
        if cached is not None and cached[0] == key:
            return cached[1]
    report = score(text, SPECS[spec_id], version)
    if isinstance(state, dict):
        state[_STATE_KEY] = (key, report)
    return report


def _version(kwargs: dict[str, Any]) -> str:
    """The scorer version an environment bound to this call (default: the current one)."""
    return kwargs.get("scorer_version") or SCORER_VERSION


def spec_reward(completion, answer="", info=None, **kwargs) -> float:
    """Single reward on a clean [0, 1] scale.

    reward = max(fraction of the requirements met, PARSE_FLOOR if a solid was built)

    1.0    every requirement met (ten under scorer 0.5.0: R1-R3, R4a, R4b, R5
           to R9; nine under 0.4.0, which has no R9)
    k/n    partial compliance (gates permitting)
    0.05   code that builds a solid but satisfies nothing or fails a gate
           (the floor also reaches gated-out cheats - they DID build)
    0.0    code that does not execute, times out, builds no solid (e.g. only
           a 2D sketch), or no code at all
    """
    spec = _spec_for(answer, info)
    if spec is None:
        return 0.0

    report = _report(_completion_text(completion), spec.id, kwargs.get("state"), _version(kwargs))
    return max(report.reward, PARSE_FLOOR) if report.parsed else 0.0


def all_pass_reward(completion, answer="", info=None, **kwargs) -> float:
    """Binary reward: 1.0 when every requirement is met (gates passed),
    else 0.0. Same build and same checks as spec_reward, no partial credit.

    For training (0.4.2): with plain group-mean advantages, the typical L4
    failure (change order not propagated to the hole pitch: R5 and R7 fail,
    7/9 = 0.78) sits only 0.22 below a correct answer; here the gap is 1.0,
    and the training reward equals the metric the claim is judged on.
    """
    spec = _spec_for(answer, info)
    if spec is None:
        return 0.0
    report = _report(_completion_text(completion), spec.id, kwargs.get("state"), _version(kwargs))
    return 1.0 if report.parsed and report.reward == 1.0 else 0.0


REWARDS = ("continuous", "binary")


def _check_metric(check_name: str) -> Callable[..., float]:
    """Zero-weight diagnostic: 1.0 if the named check passed on this rollout."""

    def metric(completion, answer="", info=None, **kwargs) -> float:
        spec = _spec_for(answer, info)
        if spec is None:
            return 0.0
        report = _report(_completion_text(completion), spec.id, kwargs.get("state"), _version(kwargs))
        return float(any(c.name == check_name and c.passed for c in report.checks))

    metric.__name__ = "m_" + check_name.replace(":", "_")
    return metric


def built(completion, answer="", info=None, **kwargs) -> float:
    """Zero-weight diagnostic: 1.0 if the code executed and produced a solid."""
    spec = _spec_for(answer, info)
    if spec is None:
        return 0.0
    return float(_report(_completion_text(completion), spec.id, kwargs.get("state"), _version(kwargs)).parsed)


def gates_passed(completion, answer="", info=None, **kwargs) -> float:
    """Zero-weight diagnostic: 1.0 if every anti-hacking gate passed."""
    spec = _spec_for(answer, info)
    if spec is None:
        return 0.0
    report = _report(_completion_text(completion), spec.id, kwargs.get("state"), _version(kwargs))
    gates = [c for c in report.checks if c.name.startswith("gate:")]
    return float(bool(gates) and all(c.passed for c in gates))


CHECK_NAMES = (
    "R1:length", "R2:width", "R3:thickness", "R4a:hole_count",
    "R4b:hole_diameter", "R5:hole_pattern", "R6:material", "R7:edge_margin",
    "R8:z_datum", "R9:no_other_features",
)


def reward_functions(
    reward: str = "continuous", metrics: bool = True
) -> tuple[list[Callable[..., float]], list[float]]:
    """The reward and diagnostic functions with their weights, in order.

    One list for both verifiers APIs (v0 here, v1 in v1.py), so the two judge
    a rollout with the same functions. Weight 1.0 is the training reward;
    weight 0.0 marks a diagnostic.
    """
    if reward not in REWARDS:
        raise ValueError(f"reward must be one of {REWARDS}, got {reward!r}")
    main, other = (spec_reward, all_pass_reward) if reward == "continuous" else (all_pass_reward, spec_reward)
    funcs: list[Callable[..., float]] = [main]
    weights = [1.0]
    if metrics:
        extra = [built, gates_passed] + [_check_metric(n) for n in CHECK_NAMES]
        if reward == "binary":
            extra = [other, *extra]  # continuous stays visible as a diagnostic
        funcs += extra
        weights += [0.0] * len(extra)
    return funcs, weights


def has_v0_api() -> bool:
    """True when the installed verifiers has the v0 API (Rubric, SingleTurnEnv)."""
    return hasattr(vf, "Rubric") and hasattr(vf, "SingleTurnEnv")


def load_environment(
    tier: str | Sequence[str] = "L0",
    eval_tier: str | Sequence[str] | None = None,
    metrics: bool = True,
    hints: bool = False,
    reward: str = "continuous",
    scorer_version: str | None = None,
    **kwargs,
) -> vf.Environment:
    """Build the environment.

    tier       prompt tier(s) for the training set, see tasks.TIERS.
               Default "L0" reproduces the 0.2 template task.
    eval_tier  prompt tier(s) for the eval set; defaults to `tier`. Pass
               several to get one eval over all of them, each row tagged
               with info["tier"] so results can be split per tier.
    metrics    add zero-weight per-check diagnostics (built, gates, R1..R7).
               They reuse the cached report: no extra builds.
    hints      append the packaged CadQuery cheat-sheet (cad_spec/hints.md) to
               the system prompt, for training AND evaluation alike. It is the
               hint arm of the registered experiment, byte for byte: API facts
               only, no spec numbers, so the reward still measures the design.
    reward     "continuous" (default, every published result): partial credit
               k/n with the build floor, spec_reward. "binary": all_pass_reward,
               1.0 only when every requirement is met. The scorer is the
               same either way; with metrics on, the other one is logged at
               zero weight, so both stay visible.
    scorer_version  which scorer judges the rollouts. Default: the current
               one (0.5.0, strict contract). "0.4.0" reproduces the scorer
               every result published before 0.5.0 was recorded under. Each
               environment owns its version: the reward functions it
               registers are bound to it, so environments with different
               versions can live in one process. It is also exposed as
               `env.scorer_version`.
    """
    if not has_v0_api():
        raise ImportError(
            f"verifiers {getattr(vf, '__version__', '?')} has no v0 API (Rubric, SingleTurnEnv), which "
            "load_environment needs; it was removed in verifiers 0.4. With verifiers 0.4 or later, use the "
            "v1 taskset: taskset id 'cad-spec' (cad_spec.v1.CadSpecTaskset), same scorer and rewards."
        )
    if reward not in REWARDS:
        raise ValueError(f"reward must be one of {REWARDS}, got {reward!r}")
    if scorer_version is not None and scorer_version not in SUPPORTED_VERSIONS:
        raise ValueError(f"scorer_version must be one of {SUPPORTED_VERSIONS}, got {scorer_version!r}")
    version = scorer_version or SCORER_VERSION
    # Fail fast (0.4.5): if the scorer cannot run, the environment must not
    # load. Hosted Training's verifiers catches reward-function exceptions and
    # substitutes 0.0, so a missing CadQuery otherwise scores every rollout 0
    # in silence (smoke run jkqd5k12g1g5kvqyhmfg012k). Raises
    # ScorerUnavailableError with the cause.
    require_cadquery()
    train_tiers = _tiers(tier)
    eval_tiers = _tiers(eval_tier) if eval_tier is not None else train_tiers
    funcs, weights = reward_functions(reward, metrics)

    def bind(func: Callable[..., float]) -> Callable[..., float]:
        """The same function, name and signature, judged by this environment's scorer."""
        @wraps(func)
        def bound(*args: Any, **reward_kwargs: Any) -> float:
            reward_kwargs["scorer_version"] = version
            return func(*args, **reward_kwargs)
        return bound

    # attr-defined: absent from verifiers >= 0.4 (guarded by has_v0_api above).
    rubric = vf.Rubric(funcs=[bind(f) for f in funcs], weights=weights)  # type: ignore[attr-defined]
    kwargs.setdefault("eval_dataset", _build_eval_dataset(eval_tiers))
    environment = vf.SingleTurnEnv(  # type: ignore[attr-defined]
        dataset=_build_dataset(train_tiers),
        system_prompt=system_prompt(hints),
        rubric=rubric,
        **kwargs,
    )
    environment.scorer_version = version
    return environment
