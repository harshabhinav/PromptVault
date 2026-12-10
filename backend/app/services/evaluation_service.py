"""
Prompt Evaluation Engine.

Two modes:
  - static:      judge the two prompts on 10 rubric parameters, no execution.
  - performance: run the two prompts against user-supplied test inputs,
                 then judge the generated outputs on quality.

Position bias is handled by shuffling which real prompt gets labeled "A" / "B"
inside the judge prompt, then translating the verdict back.

If the inference provider returns malformed JSON, we retry once; if it still
won't produce valid JSON, the evaluation fails with a clear error rather than
inventing scores.
"""
from __future__ import annotations

import json
import logging
import random
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from sqlmodel import Session

from app.services.providers.evaluation_inference import (
    EvaluationInference,
    InferenceResult,
    ProviderUnavailableError,
    evaluation_inference,
)

logger = logging.getLogger("EvaluationService")


DEFAULT_PARAMETERS: List[str] = [
    "Clarity",
    "Specificity",
    "Context Quality",
    "Instruction Quality",
    "Completeness",
    "Constraint Handling",
    "Output Formatting",
    "Ambiguity",
    "Consistency",
    "Task Alignment",
]

# Default is equal weight. The engine accepts overrides per request.
DEFAULT_WEIGHTS: Dict[str, float] = {p: 0.10 for p in DEFAULT_PARAMETERS}

PARAMETER_RUBRIC: Dict[str, str] = {
    "Clarity": "How clearly and unambiguously the instructions read. 10 = crystal clear, 1 = confusing.",
    "Specificity": "How concretely the prompt defines what it wants. 10 = highly specific, 1 = vague.",
    "Context Quality": "How well relevant background, examples, or data are supplied.",
    "Instruction Quality": "How well the directives guide the model to the intended behaviour.",
    "Completeness": "Whether all information needed to produce a good response is present.",
    "Constraint Handling": "How well the prompt expresses constraints (length, tone, format, forbidden content, etc).",
    "Output Formatting": "How well the prompt specifies the shape of the expected output.",
    "Ambiguity": "INVERTED: 10 = completely unambiguous, 1 = highly ambiguous. Higher is always better.",
    "Consistency": "Internal consistency of the instructions (no contradictions).",
    "Task Alignment": "How well the prompt aligns with the stated underlying task / goal.",
}


# ---------- public dataclasses -----------------------------------------------


@dataclass
class PromptPayload:
    """Simplified prompt for the judge: system + user prompt strings only."""
    system: str
    user: str


@dataclass
class ParameterVerdict:
    parameter: str
    score: float
    explanation: str
    strengths: List[str]
    weaknesses: List[str]


@dataclass
class PromptReport:
    label: str              # "A" | "B"
    parameter_scores: List[ParameterVerdict]
    overall_score: float    # 0..100 after weighting
    strengths: List[str]
    weaknesses: List[str]
    improvement_suggestions: List[str]


@dataclass
class EvaluationOutcome:
    mode: str                                     # "static" | "performance"
    provider: str
    judge_model: str
    completion_model: Optional[str]
    parameters: List[str]
    weights: Dict[str, float]
    prompt_a_report: PromptReport
    prompt_b_report: PromptReport
    winner: str                                   # "A" | "B" | "tie"
    score_difference: float
    confidence: str                               # "low" | "medium" | "high"
    verdict: str                                  # short markdown summary
    detailed_report: Dict[str, Any]                # full structured report for the frontend
    test_inputs: Optional[List[str]] = None
    outputs: Optional[Dict[str, List[str]]] = None   # {"A": [...], "B": [...]}


# ---------- public service ---------------------------------------------------


class EvaluationService:
    def __init__(self, inference: Optional[EvaluationInference] = None) -> None:
        self.inference = inference or evaluation_inference

    # --------- configuration ------------------------------------------------

    def is_configured_for(self, session: Session, user_id: str) -> bool:
        return self.inference.is_configured_for(session, user_id)

    def provider_status(self, session: Session, user_id: str) -> Dict[str, Any]:
        configured = self.inference.is_configured_for(session, user_id)
        return {
            "configured": configured,
            "providers": ["gemini"] if configured else [],
            "judge_model": self.inference.primary_judge_model(),
            "completion_model": self.inference.primary_completion_model(),
        }

    # --------- modes --------------------------------------------------------

    async def run_static(
        self,
        prompt_a: PromptPayload,
        prompt_b: PromptPayload,
        *,
        session: Session,
        user_id: str,
        parameters: Optional[List[str]] = None,
        weights: Optional[Dict[str, float]] = None,
    ) -> EvaluationOutcome:
        params = parameters or DEFAULT_PARAMETERS
        w = _normalize_weights(weights, params)

        judge = await self._judge_prompts(
            prompt_a, prompt_b, params, session=session, user_id=user_id
        )
        return self._assemble_outcome(
            mode="static",
            judge_info=judge,
            parameters=params,
            weights=w,
            test_inputs=None,
            outputs=None,
        )

    async def run_performance(
        self,
        prompt_a: PromptPayload,
        prompt_b: PromptPayload,
        test_inputs: List[str],
        *,
        session: Session,
        user_id: str,
        parameters: Optional[List[str]] = None,
        weights: Optional[Dict[str, float]] = None,
    ) -> EvaluationOutcome:
        if not test_inputs:
            raise ValueError("Performance evaluation requires at least one test input.")
        if len(test_inputs) > 5:
            # keep judge prompt within token budget for free-tier models
            test_inputs = test_inputs[:5]

        params = parameters or DEFAULT_PARAMETERS
        w = _normalize_weights(weights, params)

        outputs_a = await self._generate_many(
            prompt_a, test_inputs, session=session, user_id=user_id
        )
        outputs_b = await self._generate_many(
            prompt_b, test_inputs, session=session, user_id=user_id
        )

        judge = await self._judge_performance(
            prompt_a, prompt_b, params, test_inputs, outputs_a, outputs_b,
            session=session, user_id=user_id,
        )

        return self._assemble_outcome(
            mode="performance",
            judge_info=judge,
            parameters=params,
            weights=w,
            test_inputs=test_inputs,
            outputs={"A": outputs_a, "B": outputs_b},
        )

    # --------- internals ----------------------------------------------------

    async def _generate_many(
        self,
        prompt: PromptPayload,
        test_inputs: List[str],
        *,
        session: Session,
        user_id: str,
    ) -> List[str]:
        outs: List[str] = []
        for i, t in enumerate(test_inputs):
            user_rendered = _render_variables(prompt.user, {"input": t, "test_input": t})
            if user_rendered == prompt.user and t not in prompt.user:
                user_rendered = f"{prompt.user}\n\nTest input:\n{t}"
            try:
                r = await self.inference.chat(
                    system=prompt.system or "You are a helpful assistant.",
                    user=user_rendered,
                    session=session,
                    user_id=user_id,
                    role="completion",
                    temperature=0.3,
                    max_tokens=1024,
                    json_mode=False,
                )
                outs.append(r.content.strip())
            except ProviderUnavailableError:
                raise
            except Exception as e:
                logger.exception("[EvaluationService] generation #%d failed", i)
                outs.append(f"[generation failed: {e}]")
        return outs

    async def _judge_prompts(
        self,
        prompt_a: PromptPayload,
        prompt_b: PromptPayload,
        params: List[str],
        *,
        session: Session,
        user_id: str,
    ) -> Dict[str, Any]:
        system_prompt = _build_judge_system(params, mode="static")
        swap = random.random() < 0.5
        presented_a, presented_b = (prompt_b, prompt_a) if swap else (prompt_a, prompt_b)

        user_prompt = _build_static_user_prompt(presented_a, presented_b, params)
        result, parsed = await self._call_judge(
            system_prompt, user_prompt, params, session=session, user_id=user_id
        )
        if swap:
            parsed = _swap_report_labels(parsed)
        return {
            "parsed": parsed,
            "provider": result.provider,
            "model": result.model,
        }

    async def _judge_performance(
        self,
        prompt_a: PromptPayload,
        prompt_b: PromptPayload,
        params: List[str],
        test_inputs: List[str],
        outputs_a: List[str],
        outputs_b: List[str],
        *,
        session: Session,
        user_id: str,
    ) -> Dict[str, Any]:
        system_prompt = _build_judge_system(params, mode="performance")
        swap = random.random() < 0.5
        if swap:
            presented_a, presented_b = prompt_b, prompt_a
            presented_oa, presented_ob = outputs_b, outputs_a
        else:
            presented_a, presented_b = prompt_a, prompt_b
            presented_oa, presented_ob = outputs_a, outputs_b

        user_prompt = _build_performance_user_prompt(
            presented_a, presented_b, params, test_inputs, presented_oa, presented_ob
        )
        result, parsed = await self._call_judge(
            system_prompt, user_prompt, params, session=session, user_id=user_id
        )
        if swap:
            parsed = _swap_report_labels(parsed)
        return {
            "parsed": parsed,
            "provider": result.provider,
            "model": result.model,
        }

    async def _call_judge(
        self,
        system_prompt: str,
        user_prompt: str,
        params: List[str],
        *,
        session: Session,
        user_id: str,
    ) -> Tuple[InferenceResult, Dict[str, Any]]:
        last_err: Optional[Exception] = None
        for attempt in range(2):
            result = await self.inference.chat(
                system=system_prompt,
                user=user_prompt,
                session=session,
                user_id=user_id,
                role="judge",
                temperature=0.15 if attempt == 0 else 0.0,
                max_tokens=3000,
                json_mode=True,
            )
            try:
                parsed = _parse_judge_json(result.content, params)
                return result, parsed
            except Exception as e:
                last_err = e
                logger.warning(
                    "[EvaluationService] judge JSON parse failed (attempt %d): %s",
                    attempt + 1,
                    e,
                )
        raise ValueError(
            f"Judge returned invalid JSON after retries: {last_err}"
        )

    def _assemble_outcome(
        self,
        *,
        mode: str,
        judge_info: Dict[str, Any],
        parameters: List[str],
        weights: Dict[str, float],
        test_inputs: Optional[List[str]],
        outputs: Optional[Dict[str, List[str]]],
    ) -> EvaluationOutcome:
        parsed = judge_info["parsed"]
        report_a = _report_from_parsed(parsed["prompt_a"], "A", parameters, weights)
        report_b = _report_from_parsed(parsed["prompt_b"], "B", parameters, weights)

        diff = round(report_a.overall_score - report_b.overall_score, 2)
        if abs(diff) < 1.0:
            winner = "tie"
            confidence = "low"
        else:
            winner = "A" if diff > 0 else "B"
            if abs(diff) >= 15:
                confidence = "high"
            elif abs(diff) >= 6:
                confidence = "medium"
            else:
                confidence = "low"

        verdict = str(parsed.get("verdict") or _default_verdict(winner, diff))

        detailed = {
            "mode": mode,
            "provider": judge_info["provider"],
            "judge_model": judge_info["model"],
            "parameters": parameters,
            "weights": weights,
            "prompt_a": _report_to_dict(report_a),
            "prompt_b": _report_to_dict(report_b),
            "winner": winner,
            "score_difference": abs(diff),
            "confidence": confidence,
            "verdict": verdict,
        }
        if test_inputs is not None:
            detailed["test_inputs"] = test_inputs
        if outputs is not None:
            detailed["outputs"] = outputs

        return EvaluationOutcome(
            mode=mode,
            provider=judge_info["provider"],
            judge_model=judge_info["model"],
            completion_model=self.inference.primary_completion_model() if mode == "performance" else None,
            parameters=parameters,
            weights=weights,
            prompt_a_report=report_a,
            prompt_b_report=report_b,
            winner=winner,
            score_difference=abs(diff),
            confidence=confidence,
            verdict=verdict,
            detailed_report=detailed,
            test_inputs=test_inputs,
            outputs=outputs,
        )


# ---------- internal helpers -------------------------------------------------


def _normalize_weights(
    weights: Optional[Dict[str, float]], parameters: List[str]
) -> Dict[str, float]:
    if not weights:
        return {p: 1.0 / len(parameters) for p in parameters}
    present = {p: float(weights.get(p, 0.0)) for p in parameters}
    total = sum(present.values())
    if total <= 0:
        return {p: 1.0 / len(parameters) for p in parameters}
    return {p: v / total for p, v in present.items()}


def _render_variables(template: Optional[str], variables: Dict[str, Any]) -> str:
    if not template:
        return ""
    out = template
    for k, v in variables.items():
        out = out.replace("{{" + k + "}}", str(v))
        out = out.replace("{{ " + k + " }}", str(v))
    return out


def _build_judge_system(params: List[str], *, mode: str) -> str:
    rubric_lines = "\n".join(f"- {p}: {PARAMETER_RUBRIC.get(p, '')}" for p in params)
    mode_sentence = {
        "static": "You are judging the quality of the two prompts themselves without executing them.",
        "performance": (
            "You are judging the actual outputs each prompt produced on the same set of test inputs. "
            "Focus on which prompt steered the model toward better, more useful outputs."
        ),
    }[mode]
    return (
        "You are an expert LLM prompt evaluator. "
        + mode_sentence
        + "\nScore each parameter from 1 to 10 (floats allowed). "
        + "For 'Ambiguity', higher scores mean LESS ambiguity (10 = perfectly unambiguous). "
        + "Rubric:\n"
        + rubric_lines
        + "\n\nAlways respond with STRICT JSON. No prose outside the JSON. "
        + "Use this shape exactly:\n"
        + _judge_response_schema_hint()
    )


def _judge_response_schema_hint() -> str:
    return (
        '{\n'
        '  "prompt_a": {\n'
        '    "parameter_scores": [\n'
        '      {"parameter": "<name>", "score": <number 1..10>, "explanation": "<string>",\n'
        '       "strengths": ["<string>", ...], "weaknesses": ["<string>", ...]}\n'
        '    ],\n'
        '    "strengths": ["<string>", ...],\n'
        '    "weaknesses": ["<string>", ...],\n'
        '    "improvement_suggestions": ["<string>", ...]\n'
        '  },\n'
        '  "prompt_b": { /* same shape as prompt_a */ },\n'
        '  "verdict": "<2-4 sentence summary of which prompt wins and why>"\n'
        '}'
    )


def _build_static_user_prompt(
    prompt_a: PromptPayload, prompt_b: PromptPayload, params: List[str]
) -> str:
    return (
        "Evaluate these two prompts on the parameters: "
        + ", ".join(params)
        + "\n\n=== PROMPT A ===\nSYSTEM:\n"
        + (prompt_a.system or "")
        + "\n\nUSER:\n"
        + (prompt_a.user or "")
        + "\n\n=== PROMPT B ===\nSYSTEM:\n"
        + (prompt_b.system or "")
        + "\n\nUSER:\n"
        + (prompt_b.user or "")
        + "\n\nReturn the JSON object exactly as specified in the system message."
    )


def _build_performance_user_prompt(
    prompt_a: PromptPayload,
    prompt_b: PromptPayload,
    params: List[str],
    test_inputs: List[str],
    outputs_a: List[str],
    outputs_b: List[str],
) -> str:
    cases = []
    for i, t in enumerate(test_inputs, start=1):
        cases.append(
            f"--- Test Case {i} ---\nINPUT:\n{t}\n\nOUTPUT_A:\n{outputs_a[i-1] if i-1 < len(outputs_a) else ''}\n\nOUTPUT_B:\n{outputs_b[i-1] if i-1 < len(outputs_b) else ''}"
        )
    return (
        "Judge the following prompt outputs on: "
        + ", ".join(params)
        + ".\n\n=== PROMPT A ===\nSYSTEM:\n"
        + (prompt_a.system or "")
        + "\n\nUSER TEMPLATE:\n"
        + (prompt_a.user or "")
        + "\n\n=== PROMPT B ===\nSYSTEM:\n"
        + (prompt_b.system or "")
        + "\n\nUSER TEMPLATE:\n"
        + (prompt_b.user or "")
        + "\n\n"
        + "\n\n".join(cases)
        + "\n\nReturn the JSON object exactly as specified in the system message. "
        + "Base your parameter scores on how well each prompt's OUTPUTS satisfy the test cases."
    )


def _parse_judge_json(text: str, params: List[str]) -> Dict[str, Any]:
    # json_mode usually returns pure JSON; also handle ```json ... ``` wrappers.
    raw = text.strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)
    data = json.loads(raw)
    for key in ("prompt_a", "prompt_b"):
        side = data.get(key)
        if not isinstance(side, dict):
            raise ValueError(f"Missing '{key}' object in judge response")
        if not isinstance(side.get("parameter_scores"), list):
            raise ValueError(f"'{key}.parameter_scores' is not a list")
        side["strengths"] = _coerce_str_list(side.get("strengths"))
        side["weaknesses"] = _coerce_str_list(side.get("weaknesses"))
        side["improvement_suggestions"] = _coerce_str_list(side.get("improvement_suggestions"))
        side["parameter_scores"] = _normalize_param_scores(side["parameter_scores"], params)
    return data


def _coerce_str_list(x: Any) -> List[str]:
    if isinstance(x, list):
        return [str(i) for i in x if i is not None]
    if x is None:
        return []
    return [str(x)]


def _normalize_param_scores(items: List[Any], params: List[str]) -> List[Dict[str, Any]]:
    by_name: Dict[str, Dict[str, Any]] = {}
    for entry in items:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("parameter") or "").strip()
        if not name:
            continue
        try:
            score = float(entry.get("score"))
        except (TypeError, ValueError):
            continue
        score = max(1.0, min(10.0, score))
        by_name[name] = {
            "parameter": name,
            "score": score,
            "explanation": str(entry.get("explanation") or ""),
            "strengths": _coerce_str_list(entry.get("strengths")),
            "weaknesses": _coerce_str_list(entry.get("weaknesses")),
        }
    out: List[Dict[str, Any]] = []
    for p in params:
        if p in by_name:
            out.append(by_name[p])
        else:
            out.append({
                "parameter": p,
                "score": 5.0,
                "explanation": "No score returned by judge; defaulted to 5.",
                "strengths": [],
                "weaknesses": [],
            })
    return out


def _swap_report_labels(parsed: Dict[str, Any]) -> Dict[str, Any]:
    pa = parsed.get("prompt_a")
    pb = parsed.get("prompt_b")
    parsed["prompt_a"] = pb
    parsed["prompt_b"] = pa
    v = parsed.get("verdict")
    if isinstance(v, str):
        parsed["verdict"] = (
            v.replace("Prompt A", "<<TMP>>")
            .replace("Prompt B", "Prompt A")
            .replace("<<TMP>>", "Prompt B")
        )
    return parsed


def _report_from_parsed(
    side: Dict[str, Any], label: str, params: List[str], weights: Dict[str, float]
) -> PromptReport:
    parameter_scores: List[ParameterVerdict] = []
    weighted = 0.0
    for entry in side["parameter_scores"]:
        pv = ParameterVerdict(
            parameter=entry["parameter"],
            score=float(entry["score"]),
            explanation=entry.get("explanation", ""),
            strengths=entry.get("strengths", []),
            weaknesses=entry.get("weaknesses", []),
        )
        parameter_scores.append(pv)
        w = float(weights.get(pv.parameter, 0.0))
        weighted += pv.score * 10.0 * w  # convert 1..10 to 10..100 then weight
    return PromptReport(
        label=label,
        parameter_scores=parameter_scores,
        overall_score=round(weighted, 2),
        strengths=side.get("strengths", []),
        weaknesses=side.get("weaknesses", []),
        improvement_suggestions=side.get("improvement_suggestions", []),
    )


def _report_to_dict(r: PromptReport) -> Dict[str, Any]:
    return {
        "label": r.label,
        "overall_score": r.overall_score,
        "parameter_scores": [
            {
                "parameter": p.parameter,
                "score": p.score,
                "explanation": p.explanation,
                "strengths": p.strengths,
                "weaknesses": p.weaknesses,
            }
            for p in r.parameter_scores
        ],
        "strengths": r.strengths,
        "weaknesses": r.weaknesses,
        "improvement_suggestions": r.improvement_suggestions,
    }


def _default_verdict(winner: str, diff: float) -> str:
    if winner == "tie":
        return "The two prompts score within 1 point of each other. No clear winner."
    which = "Prompt A" if winner == "A" else "Prompt B"
    return f"{which} wins by {abs(diff):.1f} points on the weighted rubric."


evaluation_service = EvaluationService()
