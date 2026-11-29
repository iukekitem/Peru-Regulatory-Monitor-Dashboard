"""Email digest notifications for verified Peru regulatory updates (zero-spam: fires only on real hits)."""

from __future__ import annotations

import html
import os
import smtplib
from datetime import datetime, timezone
from email.message import EmailMessage
from typing import Optional

from monitor.models import VerifiedUpdate


def _impact_color(level: str) -> tuple[str, str]:
    if level == "high":
        return ("#9f1239", "#ffe4e6")
    if level == "medium":
        return ("#92400e", "#fef3c7")
    return ("#6b21a8", "#f3e8ff")


def build_email_message(
    updates: list[VerifiedUpdate],
    schedule: str,
    sender: str,
    recipients: list[str],
    dashboard_url: Optional[str] = None,
) -> EmailMessage:
    date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    scope_label = (
        "Core MINCETUR / El Peruano"
        if schedule == "daily"
        else "Registries & Tax"
        if schedule == "weekly"
        else "Peru"
    )
    subject = f"[Peru Regulatory Radar] {len(updates)} New {scope_label} iGaming Update(s) — {date_str}"

    # Plain-text fallback
    plain_lines = [
        f"Peru iGaming & Sports Betting Regulatory Radar — {len(updates)} New Verified Update(s)",
        "",
    ]
    for u in updates:
        doc = f" [{u.doc_number}]" if u.doc_number else ""
        plain_lines.extend(
            [
                f"• ({u.impact_level.upper()}) {u.jurisdiction} — {u.agency}{doc}",
                f"  {u.title}",
                f"  EN: {u.summary_en}",
                f"  ES: {u.summary_es}",
                f"  Source: {u.url}",
                "",
            ]
        )
    if dashboard_url:
        plain_lines.append(f"Full Dashboard: {dashboard_url}")

    # Clean HTML digest styled in soft Peru flag tones (soft crimson & warm ivory)
    cards_html = []
    for u in updates:
        fg, bg = _impact_color(u.impact_level)
        doc_badge = (
            f'<span style="background:#fce7f3;color:#9d174d;padding:2px 8px;border-radius:12px;'
            f'font-size:12px;font-weight:600;margin-left:6px;">{html.escape(u.doc_number)}</span>'
            if u.doc_number
            else ""
        )
        cards_html.append(
            f"""
            <div style="border:1px solid #f3d5d8;border-left:4px solid #c84b59;border-radius:10px;padding:16px;margin-bottom:14px;background:#ffffff;">
              <div style="margin-bottom:8px;">
                <span style="background:{bg};color:{fg};padding:2px 8px;border-radius:12px;font-size:11px;font-weight:700;">
                  {html.escape(u.impact_level.upper())} IMPACT
                </span>
                <span style="background:#fdf2f2;color:#7f1d1d;padding:2px 8px;border-radius:12px;font-size:12px;font-weight:600;margin-left:6px;">
                  {html.escape(u.jurisdiction)} · {html.escape(u.agency)}
                </span>
                {doc_badge}
              </div>
              <h3 style="margin:0 0 8px 0;font-size:16px;color:#3b181c;">
                <a href="{html.escape(u.url)}" style="color:#3b181c;text-decoration:none;">{html.escape(u.title)}</a>
              </h3>
              <p style="margin:0 0 6px 0;font-size:14px;color:#4a3538;line-height:1.5;">
                <strong>EN:</strong> {html.escape(u.summary_en)}
              </p>
              <p style="margin:0 0 12px 0;font-size:14px;color:#644c50;line-height:1.5;">
                <strong>ES:</strong> {html.escape(u.summary_es)}
              </p>
              <a href="{html.escape(u.url)}" style="color:#b83b48;font-size:13px;font-weight:600;text-decoration:none;">
                Open Official Source →
              </a>
            </div>
            """
        )

    dashboard_cta = (
        f'<p style="margin-top:18px;"><a href="{html.escape(dashboard_url)}" '
        f'style="display:inline-block;background:#c84b59;color:#ffffff;padding:10px 18px;'
        f'border-radius:8px;text-decoration:none;font-weight:600;font-size:14px;">Open Live Peru Regulatory Dashboard</a></p>'
        if dashboard_url
        else ""
    )

    html_body = f"""<!DOCTYPE html>
<html>
<body style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;background:#fdf8f8;padding:24px;color:#3b181c;">
  <div style="max-width:660px;margin:0 auto;">
    <h2 style="margin:0 0 4px 0;font-size:20px;color:#8e2430;">Peru iGaming &amp; Sports Betting Regulatory Radar</h2>
    <p style="margin:0 0 20px 0;font-size:13px;color:#6b5255;">
      {len(updates)} AI-verified regulatory update(s) detected · {html.escape(scope_label)} Screen ({date_str})
    </p>
    {''.join(cards_html)}
    {dashboard_cta}
    <p style="margin-top:24px;font-size:12px;color:#9b8285;">
      You received this alert because a genuine new Peruvian regulatory item passed the 3-layer AI verification gate.
    </p>
  </div>
</body>
</html>"""

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = ", ".join(recipients)
    msg.set_content("\n".join(plain_lines))
    msg.add_alternative(html_body, subtype="html")
    return msg


def send_email_digest(
    updates: list[VerifiedUpdate],
    schedule: str,
) -> tuple[bool, str]:
    """Send an HTML + plain-text email digest if SMTP secrets are configured and updates exist."""
    if not updates:
        return (False, "No verified updates; skipping email.")

    smtp_user = os.getenv("SMTP_USERNAME", "").strip()
    smtp_pass = os.getenv("SMTP_PASSWORD", "").strip()
    to_raw = os.getenv("ALERT_EMAIL_TO", "").strip()
    smtp_host = os.getenv("SMTP_HOST", "smtp.gmail.com").strip() or "smtp.gmail.com"
    smtp_port = int(os.getenv("SMTP_PORT", "587").strip() or "587")
    dashboard_url = os.getenv("DASHBOARD_URL", "").strip() or None

    if not (smtp_user and smtp_pass and to_raw):
        return (
            False,
            "Email alerts skipped: set SMTP_USERNAME, SMTP_PASSWORD, and ALERT_EMAIL_TO to enable.",
        )

    recipients = [addr.strip() for addr in to_raw.split(",") if addr.strip()]
    if not recipients:
        return (False, "Email alerts skipped: ALERT_EMAIL_TO is empty.")

    msg = build_email_message(
        updates=updates,
        schedule=schedule,
        sender=smtp_user,
        recipients=recipients,
        dashboard_url=dashboard_url,
    )

    try:
        with smtplib.SMTP(smtp_host, smtp_port, timeout=20) as server:
            server.ehlo()
            server.starttls()
            server.ehlo()
            server.login(smtp_user, smtp_pass)
            server.send_message(msg)
        return (True, f"Email digest sent to {', '.join(recipients)} ({len(updates)} update(s)).")
    except Exception as exc:
        return (False, f"Failed to send email digest: {exc}")
