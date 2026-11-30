"""Layer 3 anti-false-positive filter and grounded web search powered by Gemini API (Peru iGaming)."""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from typing import Optional

from pydantic import BaseModel, Field

from monitor.models import ExtractedItem, ImpactLevel, SourceConfig


MIN_CONFIDENCE_THRESHOLD = 0.75
DEFAULT_MODEL = "gemini-3.8-flash"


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

            self._client = genai.Client(api_key=self.api_key)
        return self._client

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

        client = self._get_client()
        all_verdicts: list[CandidateVerdict] = []

        for i in range(0, len(candidates), batch_size):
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

            response = client.models.generate_content(
                model=self.model,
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

    def run_grounded_web_search(
        self,
        source: SourceConfig,
        lookback_days: int = 14,
    ) -> list[WebSearchFinding]:
        """Run a Google Search-grounded sweep for Diario Oficial El Peruano and Peru iGaming regulations."""
        if not self.enabled or not source.search_query:
            return []

        from google.genai import types

        client = self._get_client()
        today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")

        prompt = f"""You are a senior Peruvian iGaming and sports betting regulatory compliance analyst.
Today's date is {today_str}.

Use Google Search to find ONLY genuine, official regulatory updates published in the last {lookback_days} days matching this monitoring scope:
- Scope: {source.name}
- Focus: {source.notes}
- Suggested search terms: {source.search_query}

STRICT RULES:
- Include ONLY real official Peruvian government/regulatory publications: Diario Oficial El Peruano filings, MINCETUR / DGJCMT Resoluciones Directorales or Ministeriales, Directivas, Oficios Circulares, Decretos Supremos (or draft decrees), MEF / SUNAT Selective Consumption Tax (ISC) rules on remote gaming/sports betting, or Peruvian Congress bills amending Ley 31557 / Ley 31806.
- Exclude casino promotions, betting tips, affiliate blogs, sports match previews, opinion pieces, or old articles older than {lookback_days} days.
- Every finding MUST have a real, verifiable URL returned by search results.
- If there are NO genuine new regulatory updates in the last {lookback_days} days, return an empty JSON array `[]`.

Return ONLY a valid JSON array (no markdown outside the JSON) where each object has:
{{
  "jurisdiction": "e.g. National · El Peruano, National · MINCETUR, Tax & Fiscal · MEF/SUNAT",
  "agency": "Official agency name (e.g. MINCETUR / DGJCMT, Diario Oficial El Peruano, MEF, SUNAT)",
  "category": "Resolución Directoral | Resolución Ministerial | Decreto Supremo | Directiva | Oficio Circular | Ley | Tax / ISC",
  "doc_number": "Document number if any, else null",
  "title": "Concise title of the regulatory update",
  "url": "Direct URL to the official page or gazette filing",
  "published_date": "YYYY-MM-DD if known, else null",
  "impact_level": "high | medium | info",
  "confidence": 0.0 to 1.0,
  "summary_en": "1-2 sentence English compliance summary",
  "summary_es": "1-2 sentence Spanish compliance summary",
  "reason": "Why this is a genuine regulatory update"
}}
"""

        response = client.models.generate_content(
            model=self.model,
            contents=prompt,
            config=types.GenerateContentConfig(
                tools=[types.Tool(google_search=types.GoogleSearch())],
                temperature=0.1,
            ),
        )

        raw_text = (response.text or "").strip()
        json_text = _extract_json_array(raw_text)
        if not json_text:
            return []

        try:
            items = json.loads(json_text)
            if not isinstance(items, list):
                return []
            findings: list[WebSearchFinding] = []
            for entry in items:
                try:
                    finding = WebSearchFinding.model_validate(entry)
                    if finding.confidence >= MIN_CONFIDENCE_THRESHOLD and finding.url.startswith("http"):
                        findings.append(finding)
                except Exception:
                    continue
            return findings
        except json.JSONDecodeError:
            return []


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
