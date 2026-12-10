"""
Backend-managed inference for the Evaluation Engine.

Single provider: Google Gemini. The API key is looked up per request from the
authenticated user's encrypted record in the `userapikey` table (via
CredentialService). If no user key is stored, the backend falls back to the
optional GEMINI_API_KEY env var (local-dev convenience only).

If no key is available at all, a ProviderUnavailableError is raised and the
caller returns a clear "configure your API key" message. Scores are never
fabricated.
"""
from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import dataclass

import httpx
from sqlmodel import Session

from app.services.credential_service import CredentialService

logger = logging.getLogger("EvaluationInference")


class ProviderUnavailableError(Exception):
    """Raised when the configured provider is missing, invalid or unreachable."""


@dataclass
class InferenceResult:
    content: str
    provider: str
    model: str
    latency_seconds: float


class EvaluationInference:
    """Gemini-only front door for every judge / completion call."""

    PROVIDER = "gemini"
    DEFAULT_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.6-flash")
    REQUEST_TIMEOUT = float(os.getenv("EVAL_TIMEOUT_SECONDS", "60"))

    def model_name(self) -> str:
        return self.DEFAULT_MODEL

    def primary_judge_model(self) -> str:
        return self.DEFAULT_MODEL

    def primary_completion_model(self) -> str:
        return self.DEFAULT_MODEL

    def is_configured_for(self, session: Session, user_id: str) -> bool:
        return CredentialService.is_gemini_configured(session, user_id)

    def _resolve_key(self, session: Session, user_id: str) -> str:
        key = CredentialService.get_gemini_key(session, user_id)
        if not key:
            raise ProviderUnavailableError(
                "Google Gemini API key is not configured. "
                "Add it in Settings to run AI evaluations."
            )
        return key

    async def chat(
        self,
        system: str,
        user: str,
        *,
        session: Session,
        user_id: str,
        role: str = "judge",
        temperature: float = 0.2,
        max_tokens: int = 2048,
        json_mode: bool = False,
    ) -> InferenceResult:
        key = self._resolve_key(session, user_id)
        return await self._call_gemini(
            api_key=key,
            system=system,
            user=user,
            temperature=temperature,
            max_tokens=max_tokens,
            json_mode=json_mode,
        )

    async def _call_gemini(
        self,
        *,
        api_key: str,
        system: str,
        user: str,
        temperature: float,
        max_tokens: int,
        json_mode: bool,
    ) -> InferenceResult:
        model = self.DEFAULT_MODEL
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{model}:generateContent?key={api_key}"
        )
        payload = {
            "contents": [
                {"role": "user", "parts": [{"text": user}]}
            ],
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": max_tokens,
            },
        }
        if system and system.strip():
            payload["systemInstruction"] = {"parts": [{"text": system.strip()}]}
        if json_mode:
            payload["generationConfig"]["responseMimeType"] = "application/json"

        started = time.time()
        try:
            async with httpx.AsyncClient(timeout=self.REQUEST_TIMEOUT) as client:
                resp = await client.post(url, json=payload)
        except httpx.TimeoutException as e:
            raise ProviderUnavailableError(
                f"Gemini request timed out after {self.REQUEST_TIMEOUT}s"
            ) from e
        except Exception as e:
            raise ProviderUnavailableError(f"Unable to reach Gemini: {e}") from e

        latency = time.time() - started

        if resp.status_code in (401, 403):
            raise ProviderUnavailableError(
                "Google Gemini rejected the API key. Open Settings and update it."
            )
        if resp.status_code == 429:
            raise ProviderUnavailableError(
                "Google Gemini quota or rate limit reached. Try again shortly."
            )
        if resp.status_code != 200:
            snippet = resp.text[:300]
            raise ProviderUnavailableError(
                f"Gemini returned HTTP {resp.status_code}: {snippet}"
            )

        try:
            data = resp.json()
        except json.JSONDecodeError as e:
            raise ProviderUnavailableError(f"Gemini returned non-JSON body: {e}") from e

        content = ""
        for cand in data.get("candidates") or []:
            parts = cand.get("content", {}).get("parts") or []
            for p in parts:
                piece = p.get("text") or ""
                content += piece
        content = content.strip()
        if not content:
            raise ProviderUnavailableError("Gemini returned an empty response body.")

        return InferenceResult(
            content=content,
            provider=self.PROVIDER,
            model=model,
            latency_seconds=latency,
        )


evaluation_inference = EvaluationInference()
