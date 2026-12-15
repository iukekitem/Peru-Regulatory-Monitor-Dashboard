"""Unit tests for the Peru iGaming & Sports Betting Regulatory Monitor."""

from pathlib import Path
from unittest.mock import patch

from monitor.ai_filter import CandidateVerdict, _extract_json_array
from monitor.cli import load_sources, run_monitor
from monitor.extractor import canonicalize_url, extract_doc_id, extract_items
from monitor.fetcher import FetchResult
from monitor.models import SourceConfig, VerifiedUpdate
from monitor.state import StateStore


SAMPLE_GOB_PE_HTML = """
<html>
  <body>
    <header><nav><a href="/inicio">Inicio</a><a href="/contacto">Contacto</a></nav></header>
    <main>
      <h1>Normas y documentos legales — MINCETUR</h1>
      <ul>
        <li>
          <a href="/institucion/mincetur/normas-legales/8850999-8855-2026-mincetur-vmt-dgjcmt?utm_source=gob&amp;ts=999">
            Resolución Directoral N.° 8855-2026-MINCETUR/VMT/DGJCMT
          </a>
          <span>Publicado el 23/11/2026 — Directiva N° 001-2026-MINCETUR/VMT/DGJCMT</span>
        </li>
        <li>
          <a href="/institucion/mincetur/normas-legales/8850999-8855-2026-mincetur-vmt-dgjcmt">Leer más</a>
        </li>
      </ul>
    </main>
    <footer><a href="/privacidad">Política de Privacidad</a></footer>
  </body>
</html>
"""

SAMPLE_DOCS_HTML = """
<html>
  <body>
    <main>
      <h2 id="directiva">Directiva N° 001-2026-MINCETUR/VMT/DGJCMT</h2>
      <p>Especificaciones técnicas de software para el Impuesto Selectivo al Consumo (ISC).</p>
      <h2 id="anexos">Anexos Técnicos</h2>
      <p>2026-11-23: Formato de reporte diario de apuestas deportivas a distancia.</p>
    </main>
  </body>
</html>
"""


def test_sources_yaml_loads_all_configured_sources():
    sources = load_sources()
    assert len(sources) == 12
    daily = [s for s in sources if s.schedule == "daily"]
    weekly = [s for s in sources if s.schedule == "weekly"]
    assert len(daily) == 4
    assert len(weekly) == 8


def test_canonicalize_url_strips_volatile_params():
    url = canonicalize_url(
        "institucion/mincetur/normas-legales/8850999?id=1&utm_source=mail&ts=12345#top",
        "https://www.gob.pe/",
    )
    assert url == "https://www.gob.pe/institucion/mincetur/normas-legales/8850999?id=1"


def test_extract_portal_items_strips_noise_and_finds_doc_id():
    src = SourceConfig(
        id="gob_mincetur_test",
        name="Gob.pe MINCETUR Test",
        jurisdiction="National · MINCETUR",
        agency="MINCETUR / DGJCMT",
        schedule="daily",
        type="portal",
        url="https://www.gob.pe/institucion/mincetur/normas-legales",
        content_selectors=["main"],
    )
    items = extract_items(SAMPLE_GOB_PE_HTML, src)
    assert len(items) == 1
    assert items[0].doc_id == "Resolución Directoral N.° 8855-2026-MINCETUR/VMT/DGJCMT"
    assert items[0].date_hint == "23/11/2026"
    assert "utm_source" not in items[0].url


def test_extract_docs_sections_detects_content_changes():
    src = SourceConfig(
        id="mincetur_docs_test",
        name="MINCETUR Technical Docs",
        jurisdiction="National · MINCETUR",
        agency="MINCETUR / DGJCMT",
        schedule="daily",
        type="docs",
        url="https://apuestasdeportivas.mincetur.gob.pe/",
        content_selectors=["main"],
    )
    items_v1 = extract_items(SAMPLE_DOCS_HTML, src)
    updated_html = SAMPLE_DOCS_HTML.replace("reporte diario", "reporte diario y validación ISC")
    items_v2 = extract_items(updated_html, src)

    assert len(items_v1) == 2
    by_key_v1 = {i.item_key: i.content_hash for i in items_v1}
    by_key_v2 = {i.item_key: i.content_hash for i in items_v2}

    assert by_key_v1[items_v1[0].item_key] == by_key_v2[items_v1[0].item_key]
    assert by_key_v1[items_v1[1].item_key] != by_key_v2[items_v1[1].item_key]


def test_state_store_diff_and_dedup(tmp_path: Path):
    store = StateStore(tmp_path)
    src = SourceConfig(
        id="gob_mincetur_test",
        name="Gob.pe MINCETUR Test",
        jurisdiction="National · MINCETUR",
        agency="MINCETUR / DGJCMT",
        schedule="daily",
        type="portal",
        url="https://www.gob.pe/institucion/mincetur/normas-legales",
        content_selectors=["main"],
    )
    items = extract_items(SAMPLE_GOB_PE_HTML, src)
    assert len(store.diff_items("gob_mincetur_test", items)) == 1
    store.mark_items_seen("gob_mincetur_test", items)
    assert store.diff_items("gob_mincetur_test", items) == []

    u = VerifiedUpdate(
        id="u1",
        detected_at="2026-11-28T13:00:00+00:00",
        source_id="gob_mincetur_test",
        source_name="Gob.pe MINCETUR Test",
        jurisdiction="National · MINCETUR",
        agency="MINCETUR / DGJCMT",
        schedule="daily",
        category="Resolución Directoral",
        doc_number="Resolución Directoral N.° 8855-2026-MINCETUR/VMT/DGJCMT",
        title="Directiva N° 001-2026 ISC Remote Gaming",
        url=items[0].url,
        impact_level="high",
        confidence=0.97,
        summary_en="Approves technical platform rules for ISC on remote gaming.",
        summary_es="Aprueba reglas técnicas de plataforma para el ISC en juegos a distancia.",
        reason="Official DGJCMT directive.",
        item_key=items[0].item_key,
    )
    assert store.add_verified_update(u) is True
    assert store.add_verified_update(u) is False


def test_extract_json_array_helper():
    raw = 'Here are the findings:\n```json\n[{"title": "Directiva 001-2026"}]\n```'
    assert _extract_json_array(raw) == '[{"title": "Directiva 001-2026"}]'


def test_end_to_end_ai_filtering_blocks_noise(tmp_path: Path):
    sources_yaml = tmp_path / "sources.yaml"
    sources_yaml.write_text(
        """
sources:
  - id: test_portal
    name: "Test MINCETUR Portal"
    jurisdiction: "National · MINCETUR"
    agency: "MINCETUR / DGJCMT"
    schedule: "daily"
    type: "portal"
    url: "https://www.gob.pe/institucion/mincetur/normas-legales"
    content_selectors: ["main"]
""",
        encoding="utf-8",
    )
    data_dir = tmp_path / "data"

    with patch(
        "monitor.cli.fetch_page",
        return_value=FetchResult(
            url="https://www.gob.pe/institucion/mincetur/normas-legales",
            final_url="https://www.gob.pe/institucion/mincetur/normas-legales",
            status_code=200,
            html="<main><a href='/old'>Resolución Ministerial N.° 001-2025-MINCETUR</a></main>",
            ok=True,
        ),
    ):
        rec1 = run_monitor(schedule="daily", baseline=True, sources_file=sources_yaml, data_dir=data_dir)
        assert rec1.verified_updates == 0

    new_html = """
    <main>
      <a href="/old">Resolución Ministerial N.° 001-2025-MINCETUR</a>
      <a href="/rd-8855">Resolución Directoral N.° 8855-2026-MINCETUR/VMT/DGJCMT</a>
      <a href="/turismo-feria">Resolución Ministerial — Feria Nacional de Artesanía 2026</a>
    </main>
    """
    fake_verdicts = [
        CandidateVerdict(
            item_key="link:https://www.gob.pe/rd-8855",
            is_relevant=True,
            confidence=0.97,
            category="Resolución Directoral",
            doc_number="Resolución Directoral N.° 8855-2026-MINCETUR/VMT/DGJCMT",
            title="Resolución Directoral N.° 8855-2026-MINCETUR/VMT/DGJCMT",
            impact_level="high",
            summary_en="Approves Directive 001-2026 on technical software rules for ISC.",
            summary_es="Aprueba la Directiva 001-2026 sobre reglas técnicas de software para el ISC.",
            reason="Binding DGJCMT technical directive for remote gaming operators.",
        ),
        CandidateVerdict(
            item_key="link:https://www.gob.pe/turismo-feria",
            is_relevant=False,
            confidence=0.99,
            category="Noise",
            title="Resolución Ministerial — Feria Nacional de Artesanía 2026",
            impact_level="info",
            summary_en="Handicrafts fair notice.",
            summary_es="Aviso de feria de artesanía.",
            reason="Unrelated tourism/handicrafts resolution.",
        ),
    ]

    with (
        patch(
            "monitor.cli.fetch_page",
            return_value=FetchResult(
                url="https://www.gob.pe/institucion/mincetur/normas-legales",
                final_url="https://www.gob.pe/institucion/mincetur/normas-legales",
                status_code=200,
                html=new_html,
                ok=True,
            ),
        ),
        patch("monitor.ai_filter.GeminiFilter.enabled", True),
        patch("monitor.ai_filter.GeminiFilter.verify_candidates", return_value=fake_verdicts),
        patch("monitor.cli.send_email_digest", return_value=(True, "Sent")) as mock_email,
    ):
        rec2 = run_monitor(schedule="daily", baseline=False, sources_file=sources_yaml, data_dir=data_dir)
        assert rec2.candidates_found == 2
        assert rec2.verified_updates == 1
        assert rec2.noise_filtered_out == 1
        assert mock_email.call_count == 1
        sent_updates = mock_email.call_args.args[0]
        assert len(sent_updates) == 1
        assert sent_updates[0].doc_number == "Resolución Directoral N.° 8855-2026-MINCETUR/VMT/DGJCMT"


def test_email_notifier_skips_when_empty_and_sends_html_digest(monkeypatch):
    from monitor.notifier import build_email_message, send_email_digest

    sent, msg = send_email_digest([], schedule="daily")
    assert sent is False
    assert "No verified updates" in msg

    sample = VerifiedUpdate(
        id="u1",
        detected_at="2026-11-28T13:00:00+00:00",
        source_id="gob_mincetur_normas",
        source_name="Gob.pe — MINCETUR Normas Legales",
        jurisdiction="National · MINCETUR",
        agency="MINCETUR / DGJCMT",
        schedule="daily",
        category="Resolución Directoral",
        doc_number="Resolución Directoral N.° 8855-2026-MINCETUR/VMT/DGJCMT",
        title="Directiva N° 001-2026 — Reglas Técnicas ISC",
        url="https://www.gob.pe/institucion/mincetur/normas-legales/8850999-8855-2026-mincetur-vmt-dgjcmt",
        impact_level="high",
        confidence=0.97,
        summary_en="Approves technical platform rules for ISC on remote gaming.",
        summary_es="Aprueba reglas técnicas de plataforma para el ISC en juegos a distancia.",
        deadlines_en="Effective February 1, 2027",
        key_takeaways_en=["Mandatory ISC reporting API", "Lab certification required"],
        pdf_parsed=True,
        reason="Official DGJCMT resolution.",
        item_key="link:https://www.gob.pe/institucion/mincetur/normas-legales/8850999-8855-2026-mincetur-vmt-dgjcmt",
    )
    email_msg = build_email_message(
        [sample],
        schedule="daily",
        sender="alerts@gmail.com",
        recipients=["compliance@company.com"],
        dashboard_url="https://iukekitem.github.io/Peru-Regulatory-Monitor-Dashboard/",
    )
    assert "[Regulatory Radar] [HIGH IMPACT · 1] 1 New Peru iGaming, Sports Betting & Landbased" in email_msg["Subject"]
    html_body = email_msg.get_body(preferencelist=("html",)).get_content()
    assert "8855-2026-MINCETUR/VMT/DGJCMT" in html_body
    assert "Effective February 1, 2027" in html_body
    assert "Mandatory ISC reporting API" in html_body
    assert "PDF Verified" in html_body

    monkeypatch.setenv("SMTP_USERNAME", "alerts@gmail.com")
    monkeypatch.setenv("SMTP_PASSWORD", "app-pass-1234")
    monkeypatch.setenv("ALERT_EMAIL_TO", "compliance@company.com")
    with patch("monitor.notifier.smtplib.SMTP") as mock_smtp:
        ok, status_msg = send_email_digest([sample], schedule="daily")
        assert ok is True
        assert "1 recipient(s)" in status_msg
        assert "compliance@company.com" not in status_msg
        assert mock_smtp.return_value.__enter__.return_value.send_message.called


def test_unreachable_portal_triggers_ai_search_fallback(tmp_path: Path):
    from monitor.ai_filter import WebSearchFinding

    sources_yaml = tmp_path / "sources.yaml"
    sources_yaml.write_text(
        """
sources:
  - id: mincetur_blocked
    name: "MINCETUR — Oficios Circulares"
    jurisdiction: "National · MINCETUR"
    agency: "MINCETUR / DGJCMT"
    schedule: "daily"
    type: "portal"
    url: "https://apuestasdeportivas.mincetur.gob.pe/comunicados_online.html"
""",
        encoding="utf-8",
    )
    data_dir = tmp_path / "data"
    seed_store = StateStore(data_dir)
    seed_store.mark_web_search_url_seen("mincetur_blocked", "initial-seed")
    seed_store.save()
    fake_finding = WebSearchFinding(
        jurisdiction="National · MINCETUR",
        agency="MINCETUR / DGJCMT",
        category="Oficio Circular",
        doc_number="Oficio Circular N° 012-2026-MINCETUR/VMT/DGJCMT",
        title="DGJCMT publica Oficio Circular 012-2026 sobre reportes",
        url="https://apuestasdeportivas.mincetur.gob.pe/PDF/2026OC0012.pdf",
        impact_level="medium",
        confidence=0.92,
        summary_en="DGJCMT published Circular 012-2026 on operator reporting.",
        summary_es="La DGJCMT publicó el Oficio Circular 012-2026 sobre reportes de operadores.",
        reason="Official DGJCMT compliance circular.",
    )

    with (
        patch(
            "monitor.cli.fetch_page",
            return_value=FetchResult(
                url="https://apuestasdeportivas.mincetur.gob.pe/comunicados_online.html",
                final_url="https://apuestasdeportivas.mincetur.gob.pe/comunicados_online.html",
                status_code=403,
                html="",
                ok=False,
                error="HTTP 403",
            ),
        ),
        patch("monitor.ai_filter.GeminiFilter.enabled", True),
        patch("monitor.ai_filter.GeminiFilter.run_rss_search", return_value=([fake_finding], ["k1"])),
        patch("monitor.cli.send_email_digest", return_value=(True, "Sent")) as mock_email,
    ):
        rec = run_monitor(schedule="all", baseline=False, sources_file=sources_yaml, data_dir=data_dir)
        assert rec.sources_ok == 1
        assert rec.sources_failed == 0
        assert rec.verified_updates == 1
        assert mock_email.call_count == 1
        feed_xml = (tmp_path / "feed.xml").read_text(encoding="utf-8")
        assert '<rss version="2.0">' in feed_xml
        assert "Oficio Circular 012-2026" in feed_xml


def test_health_warning_detection_for_failures_and_stalls():
    from monitor.cli import _detect_health_warnings
    from monitor.models import RunRecord

    stalled_now = RunRecord(
        run_id="r2",
        started_at="2026-12-12T13:00:00+00:00",
        finished_at="2026-12-12T13:01:00+00:00",
        schedule="all",
        sources_checked=12,
        sources_ok=9,
        sources_failed=3,
        candidates_found=4,
        noise_filtered_out=0,
        verified_updates=0,
    )
    prior_stalled = [
        {
            "baseline_mode": False,
            "candidates_found": 4,
            "verified_updates": 0,
            "noise_filtered_out": 0,
        }
    ]
    reasons = _detect_health_warnings(stalled_now, prior_stalled)
    assert len(reasons) == 2
    assert any("3 of 12" in r for r in reasons)
    assert any("stalled" in r for r in reasons)
