# Peru iGaming & Sports Betting Regulatory Radar

Automated daily regulatory monitoring and bilingual (**EN / ES**) compliance dashboard for **Peru's remote gaming and remote sports betting framework** (Ley N.° 31557, Ley N.° 31806, Decreto Supremo N.° 005-2023-MINCETUR, DGJCMT Directivas, Oficios Circulares, and Selective Consumption Tax / ISC rules).

Powered by **GitHub Actions**, **Gemini AI 3-layer anti-false-positive filtering**, and **GitHub Pages** (zero backend required).

## Monitored Official Sources (12)

### Core Legal & Gazette Feed (Daily · 08:00 PET / 13:00 UTC)
- **Gob.pe — MINCETUR Normas y Documentos Legales** (`gob_mincetur_normas`) — Primary live repository for Resoluciones Ministeriales, Resoluciones Directorales (DGJCMT), Decretos Supremos, and Directivas.
- **MINCETUR — Juegos Online y Apuestas Deportivas** (`mincetur_igaming_portal`) — Dedicated iGaming microsite (`apuestasdeportivas.mincetur.gob.pe`).
- **MINCETUR — Comunicados y Oficios Circulares** (`mincetur_oficios_circulares`) — Operational DGJCMT compliance circulars and annexes.
- **Diario Oficial El Peruano — Normas Legales** (`el_peruano_dgjcmt_search`) — Free Google News RSS sweep filtered by Gemini AI targeting Diario Oficial El Peruano filings for MINCETUR/DGJCMT.

### Registries, Tax (MEF / SUNAT) & Broader Regulatory Sweep (Daily · 08:00 PET)
- **Authorized Certification Laboratories** (`mincetur_lab_certificacion`)
- **Licensed Operators — Titulares de Autorización** (`mincetur_titulares_autorizacion`)
- **Approved Technological Platforms** (`mincetur_plataformas_tecnologicas`)
- **Approved Game Programs** (`mincetur_programas_juego`)
- **Linked Service Providers** (`mincetur_proveedores_vinculados`)
- **Gob.pe — MEF Normas Legales** (`gob_mef_normas`) — Filtered strictly for ISC & gaming tax decrees.
- **Gob.pe — SUNAT Normas Legales** (`gob_sunat_normas`) — Filtered strictly for ISC reporting & gaming tax resolutions.
- **Peru iGaming & Congress Bills Sweep** (`peru_igaming_broader_search`) — Free Google News RSS sweep filtered by Gemini AI catching draft Supreme Decrees, ISC amendments, and Congress bills.

## Local Setup & Commands

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Run unit tests
pytest

# Snapshot baseline (indexes current pages without emitting alerts)
python -m monitor --schedule all --baseline

# Live run (requires GEMINI_API_KEY)
GEMINI_API_KEY="your-key" python -m monitor --schedule all

# Preview dashboard locally
python3 -m http.server 8000 --directory docs
```

## Anti-False-Positive & Free-Tier Efficiency Architecture

- **Layer 1 & 2 (Targeted HTML Extraction & State Diff):** Strips boilerplate/navigation/tracking params and tracks canonical URLs and hashes in `docs/data/state.json`.
- **Layer 2.5 (Deterministic Multi-Sector Keyword Pre-Filter):** Filters obvious non-gaming notices on multi-sector portals (`Gob.pe` MINCETUR, MEF, SUNAT) before calling Gemini (**0 API calls** for unrelated tourism, trade, or budget items).
- **Layer 3 (Gemini 3.8 Flash Semantic Gate):** Evaluates only genuinely new gaming/ISC candidates using `gemini-3.8-flash` with `thinking_budget=0` for fast ~1–2s classification and bilingual (**EN / ES**) summaries.
- **Auto-Baseline RSS Seeding & Pre-Deduplication:** Google News RSS sweeps and fallbacks automatically baseline existing items on first run and deduplicate against `web_search_seen` before invoking Gemini, staying well within the Free Tier 20 requests/day limit.

## Dashboard KPIs & Estimated Time Saved

The live bilingual (**EN / ES**) dashboard at https://iukekitem.github.io/Peru-Regulatory-Monitor-Dashboard/ tracks:
- **Verified Updates** & high-impact count
- **Sources Healthy** across all 12 official portals & sweeps
- **False Positives Blocked** by the 3-layer AI gate
- **Last Automated Run** (in `America/Lima` PET)
- **Est. Time Saved** — dynamically calculated across 7-day-a-week runs as `3 min × sources_checked` (~36 min per full 12-source run) **plus** `10 min × verified_updates` whenever new regulations are detected, summarized in EN/ES, and emailed.

## GitHub Actions Secrets

Configure these repository secrets in **Settings → Secrets and variables → Actions**:
- `GEMINI_API_KEY` — Required for 3-layer AI filtering (`gemini-3.8-flash`) of portal diffs and Google News RSS sweeps.
- `SMTP_USERNAME` — Optional: Gmail address for email alerts.
- `SMTP_PASSWORD` — Optional: Gmail App Password for email alerts.
- `ALERT_EMAIL_TO` — Optional: Recipient email(s), comma-separated.
- `DASHBOARD_URL` — Live GitHub Pages URL included in email digests.

---

*Developed by Joao Victor*
