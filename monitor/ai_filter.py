"""Layer 3 anti-false-positive filter and free Google News RSS verification powered by Gemini API (Peru iGaming)."""

from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime, timezone
from typing import Optional

from pydantic import BaseModel, Field

from monitor.fetcher import fetch_google_news_rss
from monitor.models import ExtractedItem, ImpactLevel, SourceConfig


MIN_CONFIDENCE_THRESHOLD = 0.75
DEFAULT_MODEL = "gemini-3.8-flash"
RETRY_BACKOFF_SECONDS = (2, 5, 10)


class CandidateVerdict(BaseModel):
    item_key: str
    is_relevant: bool
    confidence: float = Field(ge=0.0, le=1.0)
    category: str = "Official Notice"
    doc_number: Optional[str] = None
    title: str
    impact_level: ImpactLevel = "medium"
    summary_en: str
    summary_es: str
    reason: str


class CandidateVerdictBatch(BaseModel):
    verdicts: list[CandidateVerdict] = Field(default_factory=list)


class WebSearchFinding(BaseModel):
    jurisdiction: str
    agency: str
    category: str = "Official Gazette"
    doc_number: Optional[str] = None
    title: str
    url: str
    published_date: Optional[str] = None
    impact_level: ImpactLevel = "medium"
    confidence: float = Field(ge=0.0, le=1.0)
    summary_en: str
    summary_es: str
    reason: str


class WebSearchFindingBatch(BaseModel):
    findings: list[WebSearchFinding] = Field(default_factory=list)


class GeminiFilter:
    def __init__(self, api_key: Optional[str] = None, model: Optional[str] = None) -> None:
        self.api_key = api_key or os.getenv("GEMINI_API_KEY", "").strip()
        self.model = model or os.getenv("GEMINI_MODEL", DEFAULT_MODEL).strip()
        self._client = None

    @property
    def enabled(self) -> bool:
        return bool(self.api_key)

    def _get_client(self):
        if self._client is None:
            from google import genai
            from google.genai import types

            self._client = genai.Client(
                api_key=self.api_key,
                http_options=types.HttpOptions(timeout=45_000),
            )
        return self._client

    def _generate_with_retry(self, contents: str, config):
        """Call Gemini generate_content with exponential backoff on transient 503/429 spikes."""
        client = self._get_client()
        last_exc: Optional[Exception] = None
        for attempt in range(len(RETRY_BACKOFF_SECONDS) + 1):
            try:
                return client.models.generate_content(
                    model=self.model,
                    contents=contents,
                    config=config,
                )
            except Exception as exc:
                last_exc = exc
                msg = str(exc)
                transient = any(
                    code in msg
                    for code in ("503", "504", "UNAVAILABLE", "DEADLINE_EXCEEDED", "429", "RESOURCE_EXHAUSTED")
                )
                if transient and attempt < len(RETRY_BACKOFF_SECONDS):
                    time.sleep(RETRY_BACKOFF_SECONDS[attempt])
                    continue
                raise
        raise last_exc  # pragma: no cover

    def verify_candidates(
        self,
        source: SourceConfig,
        candidates: list[ExtractedItem],
        batch_size: int = 12,
    ) -> list[CandidateVerdict]:
        """Semantically filter newly detected portal/doc items to eliminate false positives."""
        if not candidates or not self.enabled:
            return []

        from google.genai import types

        all_verdicts: list[CandidateVerdict] = []

        for i in range(0, len(candidates), batch_size):
            if i > 0:
                time.sleep(1.2)
            batch = candidates[i : i + batch_size]
            payload = [
                {
                    "item_key": c.item_key,
                    "kind": c.kind,
                    "title": c.title,
                    "url": c.url,
                    "doc_id": c.doc_id,
                    "date_hint": c.date_hint,
                    "snippet": c.snippet[:400],
                }
                for c in batch
            ]

            prompt = f"""You are a senior Peruvian iGaming and sports betting regulatory compliance analyst.
Review the newly detected items from the following monitored source and decide for EACH item whether it is a GENUINE regulatory, legal, technical, tax (ISC), or registry update relevant to remote gaming (juegos a distancia), remote sports betting (apuestas deportivas a distancia), DGJCMT oversight, or Ley N° 31557 / Ley N° 31806 / D.S. N° 005-2023-MINCETUR in Peru.

Source Metadata:
- Name: {source.name}
- Jurisdiction: {source.jurisdiction}
- Agency: {source.agency}
- Type: {source.type}
- Notes: {source.notes}

STRICT ANTI-FALSE-POSITIVE RULES:
1. Mark is_relevant = FALSE for:
   - Navigation menus, institutional "about us" / FAQ / contact / accessibility pages, login links, or social media links.
   - Layout/UI changes, cookie notices, footer timestamps, or generic homepage banners without substantive regulatory content.
   - On multi-sector portals (especially Gob.pe MINCETUR, MEF, and SUNAT), mark is_relevant = FALSE for unrelated sectors such as tourism, hotels, handicrafts (artesanía), foreign trade/exports (comercio exterior), personnel appointments unrelated to DGJCMT, general public budgets, customs, or taxes unrelated to remote gaming / sports betting / Impuesto Selectivo al Consumo (ISC) on gaming.
2. Mark is_relevant = TRUE ONLY for:
   - New or amended Resoluciones Directorales (DGJCMT), Resoluciones Ministeriales (MINCETUR), Decretos Supremos, Draft Decrees (Proyectos de Decreto Supremo), Directivas, Oficios Circulares, or Laws affecting remote gaming, sports betting, certification labs, platforms, game programs, or operators.
   - Official MEF or SUNAT resolutions/decrees specifically addressing the Selective Consumption Tax (Impuesto Selectivo al Consumo — ISC) or tax reporting for remote gaming and sports betting.
   - Official registry updates on apuestasdeportivas.mincetur.gob.pe (authorized certification labs, licensed operators, approved platforms, game programs, linked service providers).
3. Impact levels:
   - "high": Binding new regulation, Resolución Directoral / Ministerial, Decreto Supremo, Directiva, ISC tax rule, or compliance deadline.
   - "medium": Draft Supreme Decree / public consultation, Oficio Circular, technical format update, or significant registry update.
   - "info": Notable official announcement, FAQ update, or non-breaking informational notice.

Evaluate every item in this JSON array and return one verdict per item_key with BOTH English (summary_en) and Spanish (summary_es) compliance summaries:
{json.dumps(payload, ensure_ascii=False, indent=2)}
"""

            response = self._generate_with_retry(
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=CandidateVerdictBatch,
                    temperature=0.1,
                ),
            )

            parsed = CandidateVerdictBatch.model_validate_json(response.text)
            all_verdicts.extend(parsed.verdicts)

        return all_verdicts

    def run_rss_search(
        self,
        source: SourceConfig,
        lookback_days: int = 14,
    ) -> list[WebSearchFinding]:
        """Fetch free Google News RSS items for Peru iGaming/gazette queries and filter via Gemini."""
        if not self.enabled or not source.search_query:
            return []

        rss_items = fetch_google_news_rss(
            query=source.search_query,
            lookback_days=lookback_days,
            hl="es-419",
            gl="PE",
            ceid="PE:es-419",
            max_items=15,
        )
        if not rss_items:
            return []

        from google.genai import types

        today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")

        prompt = f"""You are a senior Peruvian iGaming and sports betting regulatory compliance analyst.
Today's date is {today_str}.

Below are recent articles/filings fetched from Google News RSS (last {lookback_days} days) for:
- Scope: {source.name}
- Focus: {source.notes}

STRICT ANTI-FALSE-POSITIVE RULES:
- Include ONLY items reporting genuine Peruvian regulatory, legal, tax (ISC), or official gazette (El Peruano) developments: MINCETUR / DGJCMT Resoluciones Directorales or Ministeriales, Directivas, Oficios Circulares, Decretos Supremos (or draft decrees), MEF / SUNAT ISC tax rules on remote gaming/sports betting, or Peruvian Congress bills amending Ley 31557 / Ley 31806.
- Exclude casino promotions, betting tips, match previews, sports odds, affiliate blogs, or unrelated tourism/general news.
- Use the EXACT `url` from the input item — never invent URLs.
- If NONE of the RSS items are genuine regulatory updates, return `{{"findings": []}}`.

RSS Items to evaluate:
{json.dumps(rss_items, ensure_ascii=False, indent=2)}
"""

        response = self._generate_with_retry(
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=WebSearchFindingBatch,
                temperature=0.1,
            ),
        )

        parsed = WebSearchFindingBatch.model_validate_json(response.text)
        return [
            f
            for f in parsed.findings
            if f.confidence >= MIN_CONFIDENCE_THRESHOLD and f.url.startswith("http")
        ]


def _extract_json_array(text: str) -> Optional[str]:
    """Extract a JSON array from plain or markdown-fenced LLM output."""
    if not text:
        return None
    fenced = re.search(r"```(?:json)?\s*(\[.*?\])\s*```", text, re.DOTALL)
    if fenced:
        return fenced.group(1)
    start = text.find("[")
    end = text.rfind("]")
    if start != -1 and end != -1 and end > start:
        return text[start : end + 1]
    return None
