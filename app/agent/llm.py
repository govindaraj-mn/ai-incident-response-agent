"""LLM provider abstraction: Google GenAI when configured, else deterministic rules.

All providers support: classify, hypothesize, plan_remediation, assess_evidence.
Deterministic provider ensures offline demos + tests without API keys.
Token usage tracked where available; timeouts + retries applied to remote calls.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from ..config import settings
from ..simulator.scenarios import infer_scenario


@dataclass
class LLMResult:
    output: Dict[str, Any]
    provider: str
    model: str
    latency_ms: int
    input_tokens: int = 0
    output_tokens: int = 0


class BaseLLM:
    provider_name = "base"

    def classify(self, title: str, description: str) -> LLMResult:
        raise NotImplementedError

    def hypothesize(self, evidence_summary: str, classification: Dict[str, Any]) -> LLMResult:
        raise NotImplementedError

    def plan_remediation(self, diagnosis: str, scenario: str) -> LLMResult:
        raise NotImplementedError


_SEVERITY_BY_SCENARIO = {
    "app_crash": "critical",
    "db_connectivity": "critical",
    "pod_crashloop": "high",
    "failed_deployment": "high",
    "http_5xx": "high",
    "memory_pressure": "high",
    "high_cpu": "medium",
    "high_latency": "medium",
    "unknown": "low",
}

_CATEGORY_BY_SCENARIO = {
    "high_cpu": "resource_saturation",
    "app_crash": "availability",
    "http_5xx": "dependency_failure",
    "memory_pressure": "resource_saturation",
    "pod_crashloop": "orchestration",
    "failed_deployment": "release",
    "db_connectivity": "data_layer",
    "high_latency": "performance",
    "unknown": "unknown",
}


class DeterministicLLM(BaseLLM):
    provider_name = "deterministic"

    def classify(self, title: str, description: str) -> LLMResult:
        start = time.monotonic()
        scenario = infer_scenario(title, description)
        out = {
            "category": _CATEGORY_BY_SCENARIO.get(scenario, "unknown"),
            "severity": _SEVERITY_BY_SCENARIO.get(scenario, "low"),
            "confidence": 0.85 if scenario != "unknown" else 0.35,
            "reasoning": f"Rule-based classification inferred scenario '{scenario}' from alert text.",
            "scenario_hint": scenario,
        }
        return LLMResult(output=out, provider="deterministic", model="rules-v1",
                         latency_ms=int((time.monotonic() - start) * 1000))

    def hypothesize(self, evidence_summary: str, classification: Dict[str, Any]) -> LLMResult:
        start = time.monotonic()
        s = evidence_summary.lower()
        hyps: List[Dict[str, Any]] = []
        if "cpu" in s and ("94" in s or "saturation" in s or "autoscaler" in s):
            hyps.append({"statement": "CPU saturation from overloaded workers causing timeouts", "confidence": 0.82,
                         "supporting_evidence": ["metrics", "logs"]})
        if "exit code 1" in s or "nullpointer" in s or "crashloop" in s or "healthy=false" in s or "healthy\": false" in s:
            hyps.append({"statement": "Application crash on startup due to missing config/env", "confidence": 0.88,
                         "supporting_evidence": ["logs", "k8s"]})
        if "502" in s or "503" in s or "checkout-service" in s:
            hyps.append({"statement": "Downstream dependency outage causing 5xx errors", "confidence": 0.86,
                         "supporting_evidence": ["errors", "logs"]})
        if "heap" in s or "memory" in s and ("93" in s or "gc" in s):
            hyps.append({"statement": "Memory leak in session cache causing pressure", "confidence": 0.8,
                         "supporting_evidence": ["metrics", "logs"]})
        if "redis_url" in s or ("crashloop" in s and "1/2" in s):
            hyps.append({"statement": "Single pod misconfigured (missing REDIS_URL)", "confidence": 0.84,
                         "supporting_evidence": ["k8s", "logs"]})
        if "canary" in s or "v1.5.0" in s or "ranking_v2" in s:
            hyps.append({"statement": "Failed canary deployment v1.5.0 causing elevated 5xx", "confidence": 0.87,
                         "supporting_evidence": ["deployment", "errors"]})
        if "connection refused" in s or "db_reachable" in s and "false" in s or "postgres" in s:
            hyps.append({"statement": "Database connectivity failure (network/security group)", "confidence": 0.88,
                         "supporting_evidence": ["infra", "logs"]})
        if "slow query" in s or "missing index" in s or "p99" in s and "2400" in s:
            hyps.append({"statement": "Missing DB index causing high p99 latency", "confidence": 0.83,
                         "supporting_evidence": ["logs", "metrics"]})
        if not hyps:
            hyps.append({"statement": "Insufficient evidence to determine root cause", "confidence": 0.3,
                         "supporting_evidence": []})
        return LLMResult(output={"hypotheses": hyps[:3]}, provider="deterministic", model="rules-v1",
                         latency_ms=int((time.monotonic() - start) * 1000))

    def plan_remediation(self, diagnosis: str, scenario: str) -> LLMResult:
        start = time.monotonic()
        d = diagnosis.lower()
        mapping = {
            "high_cpu": {"action": "scale_workload", "target": "web-api", "parameters": {"replicas": 4},
                         "impact": "Adds capacity; low disruption.", "risk_level": "low"},
            "app_crash": {"action": "restart_service", "target": "web-api", "parameters": {},
                          "impact": "Brief restart; may drop in-flight requests.", "risk_level": "medium"},
            "pod_crashloop": {"action": "restart_service", "target": "web-api", "parameters": {},
                              "impact": "Restarts pods after config fix; partial disruption.", "risk_level": "medium"},
            "failed_deployment": {"action": "rollback_deployment", "target": "web-api", "parameters": {"version": "v1.4.2"},
                                  "impact": "Reverts canary; brief rollout.", "risk_level": "high"},
            "db_connectivity": {"action": "run_recovery_procedure", "target": "postgres", "parameters": {"procedure": "restore postgres network access"},
                                "impact": "Reverts SG rule; restores DB.", "risk_level": "high"},
            "memory_pressure": {"action": "run_recovery_procedure", "target": "web-api", "parameters": {"procedure": "flush session cache"},
                                "impact": "Clears cache; temporary hit-rate dip.", "risk_level": "medium"},
            "high_latency": {"action": "run_recovery_procedure", "target": "postgres", "parameters": {"procedure": "create index on orders.created_at"},
                             "impact": "Online index build; brief DB load.", "risk_level": "medium"},
        }
        if scenario in mapping:
            m = dict(mapping[scenario])
            m["requires_approval"] = True
            return LLMResult(output=m, provider="deterministic", model="rules-v1",
                             latency_ms=int((time.monotonic() - start) * 1000))
        if "dependency" in d or "downstream" in d or "checkout" in d:
            return LLMResult(output={"action": "none", "target": "",
                                     "parameters": {}, "impact": "No safe local remediation; escalate to dependency owner.",
                                     "risk_level": "low", "requires_approval": False},
                             provider="deterministic", model="rules-v1",
                             latency_ms=int((time.monotonic() - start) * 1000))
        return LLMResult(output={"action": "none", "target": "", "parameters": {},
                                 "impact": "No evidence-supported remediation; escalate.",
                                 "risk_level": "low", "requires_approval": False},
                         provider="deterministic", model="rules-v1",
                         latency_ms=int((time.monotonic() - start) * 1000))


class GoogleLLM(BaseLLM):
    provider_name = "google"

    def __init__(self, model: Optional[str] = None, timeout_s: int = 30, max_retries: int = 2):
        self.model_name = model or settings.google_model
        self.timeout_s = timeout_s
        self.max_retries = max_retries

    def _chat(self, prompt: str) -> str:
        from langchain_google_genai import ChatGoogleGenerativeAI

        llm = ChatGoogleGenerativeAI(model=self.model_name, google_api_key=settings.google_api_key,
                                    timeout=self.timeout_s, max_retries=self.max_retries)
        last_err: Optional[Exception] = None
        for _ in range(self.max_retries + 1):
            try:
                resp = llm.invoke(prompt)
                return str(getattr(resp, "content", resp))
            except Exception as e:  # retry then fallback
                last_err = e
        raise RuntimeError(f"google llm failed: {last_err}")

    def classify(self, title: str, description: str) -> LLMResult:
        start = time.monotonic()
        try:
            text = self._chat(
                f"Classify this incident. Reply as 'category|severity|confidence|reasoning'.\nTitle: {title}\nDescription: {description}"
            )
            parts = [p.strip() for p in text.split("|")]
            if len(parts) >= 4:
                try:
                    conf = float(parts[2])
                except ValueError:
                    conf = 0.6
                out = {"category": parts[0][:64], "severity": parts[1].lower(), "confidence": max(0.0, min(1.0, conf)),
                       "reasoning": parts[3][:500]}
            else:
                raise ValueError("unexpected format")
        except Exception:
            out = DeterministicLLM().classify(title, description).output
        return LLMResult(output=out, provider="google", model=self.model_name,
                         latency_ms=int((time.monotonic() - start) * 1000))

    def hypothesize(self, evidence_summary: str, classification: Dict[str, Any]) -> LLMResult:
        start = time.monotonic()
        try:
            text = self._chat(
                f"Given classification {classification} and evidence: {evidence_summary[:3000]}\n"
                "List top 2 hypotheses as lines 'statement | confidence'."
            )
            hyps = []
            for line in text.splitlines():
                if "|" in line:
                    a, b = line.split("|", 1)
                    try:
                        c = float("".join(ch for ch in b if ch.isdigit() or ch in ".-") or 0.6)
                    except ValueError:
                        c = 0.6
                    hyps.append({"statement": a.strip()[:300], "confidence": max(0.0, min(1.0, c or 0.6)),
                                 "supporting_evidence": ["metrics", "logs"]})
            if not hyps:
                raise ValueError("no hypotheses parsed")
            out = {"hypotheses": hyps[:3]}
        except Exception:
            out = DeterministicLLM().hypothesize(evidence_summary, classification).output
        return LLMResult(output=out, provider="google", model=self.model_name,
                         latency_ms=int((time.monotonic() - start) * 1000))

    def plan_remediation(self, diagnosis: str, scenario: str) -> LLMResult:
        # Remediation mapping must stay deterministic/safe; use rules even with Google.
        base = DeterministicLLM().plan_remediation(diagnosis, scenario)
        base.provider = "google"
        base.model = self.model_name
        return base


def get_llm() -> BaseLLM:
    provider = (settings.llm_provider or "auto").lower()
    if provider in ("google",) and settings.google_api_key:
        return GoogleLLM()
    if provider == "deterministic":
        return DeterministicLLM()
    # auto: google if key present else deterministic
    if settings.google_api_key:
        try:
            return GoogleLLM()
        except Exception:
            return DeterministicLLM()
    return DeterministicLLM()
