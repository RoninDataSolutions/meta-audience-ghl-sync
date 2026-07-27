"""
Attribution health watcher.

Daily check on the matched_conversions table that surfaces:
  - How many recent conversions carried a real fbclid vs a known-bad placeholder
    (e.g. 'test123') vs null
  - CAPI delivery breakdown (pending / sent / failed) with last error
  - Regression flag if any placeholder fbclid reappears

History — in May 2026 the Webflow head-code snippet shipped with a hardcoded
`fbclid~test123` placeholder for ~weeks. Every Stripe purchase in that window
was tagged with the placeholder, which Meta rejected for attribution. The
campaign appeared to drive zero conversions while real revenue was flowing.
This watcher exists so that exact failure mode never recurs silently.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Iterable

from sqlalchemy import func
from sqlalchemy.orm import Session

from models import MatchedConversion

logger = logging.getLogger(__name__)

# Known sentinel values that mean "attribution was broken upstream". Add to
# this list when new placeholders are discovered in the wild.
PLACEHOLDER_FBCLIDS: frozenset[str] = frozenset({
    "test123",
    "placeholder",
    "null",
    "undefined",
    "TODO",
    "xxx",
})


@dataclass
class AttributionReport:
    window_hours: int
    window_start: datetime
    window_end: datetime
    total_conversions: int = 0
    real_fbclid: int = 0
    placeholder_fbclid: int = 0
    placeholder_examples: dict[str, int] = field(default_factory=dict)
    null_fbclid: int = 0
    capi_sent: int = 0
    capi_pending: int = 0
    capi_failed: int = 0
    capi_recent_errors: list[str] = field(default_factory=list)
    top_utm_campaigns: list[tuple[str, int]] = field(default_factory=list)
    alerts: list[str] = field(default_factory=list)

    @property
    def attribution_rate(self) -> float:
        return (self.real_fbclid / self.total_conversions) if self.total_conversions else 0.0

    @property
    def capi_success_rate(self) -> float:
        return (self.capi_sent / self.total_conversions) if self.total_conversions else 0.0

    @property
    def severity(self) -> str:
        """critical / warning / ok — used for email subject + ordering."""
        if self.placeholder_fbclid > 0:
            return "critical"
        if self.total_conversions > 0 and self.real_fbclid == 0:
            return "warning"
        if self.capi_failed > 0:
            return "warning"
        return "ok"

    def to_dict(self) -> dict:
        return {
            "window_hours": self.window_hours,
            "window_start": self.window_start.isoformat(),
            "window_end": self.window_end.isoformat(),
            "totals": {
                "conversions": self.total_conversions,
                "real_fbclid": self.real_fbclid,
                "placeholder_fbclid": self.placeholder_fbclid,
                "null_fbclid": self.null_fbclid,
                "attribution_rate": round(self.attribution_rate, 3),
            },
            "placeholder_examples": self.placeholder_examples,
            "capi": {
                "sent": self.capi_sent,
                "pending": self.capi_pending,
                "failed": self.capi_failed,
                "success_rate": round(self.capi_success_rate, 3),
                "recent_errors": self.capi_recent_errors,
            },
            "top_utm_campaigns": [
                {"campaign": c, "count": n} for c, n in self.top_utm_campaigns
            ],
            "severity": self.severity,
            "alerts": self.alerts,
        }


def build_attribution_report(db: Session, hours: int = 24) -> AttributionReport:
    """Compute the attribution-health snapshot over the last `hours` window."""
    now = datetime.now(timezone.utc)
    start = now - timedelta(hours=hours)

    rows: list[MatchedConversion] = (
        db.query(MatchedConversion)
        .filter(MatchedConversion.created_at >= start)
        .all()
    )

    report = AttributionReport(
        window_hours=hours,
        window_start=start,
        window_end=now,
        total_conversions=len(rows),
    )

    placeholder_counts: dict[str, int] = {}
    campaign_counts: dict[str, int] = {}
    capi_error_samples: list[str] = []

    for r in rows:
        fbclid = (r.ghl_fbclid or "").strip()
        if not fbclid:
            report.null_fbclid += 1
        elif fbclid.lower() in PLACEHOLDER_FBCLIDS:
            report.placeholder_fbclid += 1
            placeholder_counts[fbclid] = placeholder_counts.get(fbclid, 0) + 1
        else:
            report.real_fbclid += 1

        status = (r.capi_status or "").lower()
        if status == "sent":
            report.capi_sent += 1
        elif status == "failed":
            report.capi_failed += 1
            if r.capi_error and len(capi_error_samples) < 5:
                capi_error_samples.append(r.capi_error[:300])
        else:
            report.capi_pending += 1

        camp = (r.ghl_utm_campaign or "").strip()
        if camp:
            campaign_counts[camp] = campaign_counts.get(camp, 0) + 1

    report.placeholder_examples = placeholder_counts
    report.capi_recent_errors = capi_error_samples
    report.top_utm_campaigns = sorted(
        campaign_counts.items(), key=lambda kv: -kv[1]
    )[:5]

    # Alerts — ordered by severity
    if report.placeholder_fbclid > 0:
        examples = ", ".join(f"{k}({v})" for k, v in placeholder_counts.items())
        report.alerts.append(
            f"CRITICAL: {report.placeholder_fbclid} of {report.total_conversions} "
            f"conversions had placeholder fbclid [{examples}] — "
            f"check the Webflow head snippet for a regression."
        )

    if report.total_conversions > 0 and report.real_fbclid == 0:
        report.alerts.append(
            f"WARNING: 0 of {report.total_conversions} conversions had any real fbclid. "
            f"Possible causes: snippet broken, no ad traffic in window, "
            f"or fbclid not being captured into client_reference_id."
        )

    if report.capi_failed > 0:
        report.alerts.append(
            f"WARNING: {report.capi_failed} CAPI events failed to deliver. "
            f"See capi_recent_errors for details."
        )

    return report


def format_report_html(report: AttributionReport, account_label: str = "YogiSoul") -> str:
    """Render a small HTML email body — kept self-contained, no template engine."""
    sev = report.severity
    sev_color = {"critical": "#c0392b", "warning": "#d68910", "ok": "#27ae60"}[sev]
    sev_emoji = {"critical": "🚨", "warning": "⚠️", "ok": "✅"}[sev]

    alerts_html = ""
    if report.alerts:
        alerts_html = "<h3>Alerts</h3><ul>" + "".join(
            f"<li style='color:{sev_color}'>{a}</li>" for a in report.alerts
        ) + "</ul>"

    placeholders_html = ""
    if report.placeholder_examples:
        placeholders_html = "<h4>Placeholder fbclid values seen</h4><ul>" + "".join(
            f"<li><code>{k}</code> × {v}</li>" for k, v in report.placeholder_examples.items()
        ) + "</ul>"

    errors_html = ""
    if report.capi_recent_errors:
        errors_html = "<h4>Recent CAPI errors (truncated)</h4><ul>" + "".join(
            f"<li><code>{e}</code></li>" for e in report.capi_recent_errors
        ) + "</ul>"

    campaigns_html = ""
    if report.top_utm_campaigns:
        campaigns_html = "<h4>Top utm_campaigns</h4><ul>" + "".join(
            f"<li>{c} — {n}</li>" for c, n in report.top_utm_campaigns
        ) + "</ul>"

    return f"""
    <div style="font-family:-apple-system,sans-serif;max-width:640px">
      <h2>{sev_emoji} {account_label} Attribution Health — {sev.upper()}</h2>
      <p>Window: last {report.window_hours}h
         ({report.window_start.strftime('%Y-%m-%d %H:%M UTC')} →
          {report.window_end.strftime('%Y-%m-%d %H:%M UTC')})</p>

      {alerts_html}

      <h3>Conversion attribution</h3>
      <table cellpadding="6" style="border-collapse:collapse">
        <tr><td><strong>Total conversions</strong></td><td>{report.total_conversions}</td></tr>
        <tr><td>With real fbclid</td>
            <td>{report.real_fbclid} ({report.attribution_rate*100:.1f}%)</td></tr>
        <tr><td>With placeholder fbclid</td>
            <td style="color:{sev_color}"><strong>{report.placeholder_fbclid}</strong></td></tr>
        <tr><td>With null fbclid (direct / non-ad)</td>
            <td>{report.null_fbclid}</td></tr>
      </table>

      {placeholders_html}

      <h3>CAPI delivery</h3>
      <table cellpadding="6" style="border-collapse:collapse">
        <tr><td>Sent</td><td>{report.capi_sent} ({report.capi_success_rate*100:.1f}%)</td></tr>
        <tr><td>Pending</td><td>{report.capi_pending}</td></tr>
        <tr><td>Failed</td><td>{report.capi_failed}</td></tr>
      </table>

      {errors_html}
      {campaigns_html}
    </div>
    """


def run_daily_check(db: Session, send_email_on_ok: bool = False) -> AttributionReport:
    """Build the report and conditionally email it.

    By default emails only when severity != ok, so an inbox isn't spammed with
    healthy reports. Set send_email_on_ok=True for the initial verification run.
    """
    report = build_attribution_report(db, hours=24)
    logger.info(
        "Attribution health: severity=%s, conversions=%d, real_fbclid=%d, "
        "placeholder=%d, capi_sent=%d, capi_failed=%d",
        report.severity, report.total_conversions, report.real_fbclid,
        report.placeholder_fbclid, report.capi_sent, report.capi_failed,
    )

    if report.severity != "ok" or send_email_on_ok:
        try:
            from services.email_service import send_attribution_health_email
            send_attribution_health_email(report)
        except Exception as e:
            logger.error(f"Failed to send attribution health email: {e}")

    return report
