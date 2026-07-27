import { useState, useEffect, useCallback } from "react";
import type { AdAccount } from "../types";
import {
  getAttributionHealth,
  emailAttributionHealth,
  getAnomalies,
  type AttributionHealth,
  type AnomalyReport,
  type AnomalyItem,
} from "../api";

const SEV_COLOR: Record<string, string> = {
  ok:       "var(--success, #10a37f)",
  info:     "var(--text-muted, #888)",
  warning:  "var(--warning, #d68910)",
  critical: "var(--danger, #c0392b)",
};

function SeverityBadge({ severity }: { severity: string }) {
  const color = SEV_COLOR[severity] ?? "var(--text-muted)";
  return (
    <span style={{
      display: "inline-block",
      padding: "0.2rem 0.65rem",
      borderRadius: "9999px",
      fontSize: "0.72rem",
      fontWeight: 700,
      textTransform: "uppercase",
      letterSpacing: "0.05em",
      background: `color-mix(in srgb, ${color} 15%, transparent)`,
      color,
    }}>
      {severity}
    </span>
  );
}

function Stat({ label, value, sub, color }: { label: string; value: string | number; sub?: string; color?: string }) {
  return (
    <div style={{
      flex: "1 1 140px",
      minWidth: 140,
      padding: "0.85rem 1rem",
      background: "var(--bg-elevated, rgba(255,255,255,0.03))",
      border: "1px solid var(--border, rgba(255,255,255,0.08))",
      borderRadius: "0.5rem",
    }}>
      <div style={{ fontSize: "0.72rem", color: "var(--text-muted)", textTransform: "uppercase", letterSpacing: "0.04em" }}>{label}</div>
      <div style={{ fontSize: "1.4rem", fontWeight: 700, color: color ?? "inherit", marginTop: "0.2rem" }}>{value}</div>
      {sub && <div style={{ fontSize: "0.72rem", color: "var(--text-muted)", marginTop: "0.15rem" }}>{sub}</div>}
    </div>
  );
}

function AttributionCard({ data, onReload, onEmail, loading, emailing }: {
  data: AttributionHealth | null;
  onReload: () => void;
  onEmail: () => void;
  loading: boolean;
  emailing: boolean;
}) {
  if (!data && loading) return <div className="card">Loading attribution health…</div>;
  if (!data) return <div className="card">No data.</div>;

  const sevColor = SEV_COLOR[data.severity] ?? "var(--text-muted)";
  const attrPct = (data.totals.attribution_rate * 100).toFixed(1);
  const capiPct = (data.capi.success_rate * 100).toFixed(1);

  return (
    <div className="card" style={{ marginBottom: "1rem" }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "0.75rem", flexWrap: "wrap", gap: "0.5rem" }}>
        <div style={{ display: "flex", alignItems: "center", gap: "0.75rem" }}>
          <h2 style={{ margin: 0 }}>Attribution Health</h2>
          <SeverityBadge severity={data.severity} />
        </div>
        <div style={{ display: "flex", gap: "0.5rem" }}>
          <button className="btn btn-sm" onClick={onReload} disabled={loading}>
            {loading ? "Loading…" : "Re-check"}
          </button>
          <button className="btn btn-sm" onClick={onEmail} disabled={emailing}>
            {emailing ? "Sending…" : "Email report"}
          </button>
        </div>
      </div>

      <div style={{ fontSize: "0.78rem", color: "var(--text-muted)", marginBottom: "0.75rem" }}>
        Window: last {data.window_hours}h ({new Date(data.window_start).toLocaleString()} → {new Date(data.window_end).toLocaleString()})
      </div>

      {data.alerts.length > 0 && (
        <div style={{ marginBottom: "1rem", padding: "0.75rem 1rem", background: `color-mix(in srgb, ${sevColor} 10%, transparent)`, border: `1px solid ${sevColor}`, borderRadius: "0.4rem" }}>
          {data.alerts.map((a, i) => (
            <div key={i} style={{ color: sevColor, fontSize: "0.85rem", marginBottom: i < data.alerts.length - 1 ? "0.4rem" : 0 }}>
              {a}
            </div>
          ))}
        </div>
      )}

      <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", marginBottom: "0.75rem" }}>
        <Stat label="Conversions" value={data.totals.conversions} />
        <Stat label="Real fbclid" value={data.totals.real_fbclid} sub={`${attrPct}% attributed`} />
        <Stat
          label="Placeholder"
          value={data.totals.placeholder_fbclid}
          sub={data.totals.placeholder_fbclid > 0 ? "regression!" : "clean"}
          color={data.totals.placeholder_fbclid > 0 ? SEV_COLOR.critical : undefined}
        />
        <Stat label="Null fbclid" value={data.totals.null_fbclid} sub="direct / non-ad" />
        <Stat label="CAPI sent" value={data.capi.sent} sub={`${capiPct}% success`} />
        <Stat label="CAPI failed" value={data.capi.failed} color={data.capi.failed > 0 ? SEV_COLOR.warning : undefined} />
      </div>

      {Object.keys(data.placeholder_examples).length > 0 && (
        <div style={{ fontSize: "0.85rem", marginTop: "0.5rem" }}>
          <strong>Placeholder values seen:</strong>{" "}
          {Object.entries(data.placeholder_examples).map(([k, v]) => (
            <code key={k} style={{ marginRight: "0.5rem", color: SEV_COLOR.critical }}>{k} × {v}</code>
          ))}
        </div>
      )}

      {data.capi.recent_errors.length > 0 && (
        <details style={{ marginTop: "0.5rem", fontSize: "0.78rem" }}>
          <summary style={{ cursor: "pointer", color: SEV_COLOR.warning }}>
            Recent CAPI errors ({data.capi.recent_errors.length})
          </summary>
          <ul style={{ marginTop: "0.4rem", paddingLeft: "1.2rem" }}>
            {data.capi.recent_errors.map((e, i) => (
              <li key={i}><code style={{ color: "var(--text-muted)" }}>{e}</code></li>
            ))}
          </ul>
        </details>
      )}

      {data.top_utm_campaigns.length > 0 && (
        <div style={{ marginTop: "0.5rem", fontSize: "0.85rem" }}>
          <strong>Top utm_campaigns:</strong>{" "}
          {data.top_utm_campaigns.map((c, i) => (
            <span key={c.campaign} style={{ marginRight: "0.6rem" }}>
              {c.campaign} <span style={{ color: "var(--text-muted)" }}>({c.count})</span>
              {i < data.top_utm_campaigns.length - 1 && " ·"}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

function AnomaliesCard({ data, onReload, loading }: {
  data: AnomalyReport | null;
  onReload: () => void;
  loading: boolean;
}) {
  if (!data && loading) return <div className="card">Loading anomalies…</div>;
  if (!data) return <div className="card">No data.</div>;

  return (
    <div className="card">
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "0.75rem", flexWrap: "wrap", gap: "0.5rem" }}>
        <div style={{ display: "flex", alignItems: "center", gap: "0.75rem" }}>
          <h2 style={{ margin: 0 }}>Anomalies (7-day window)</h2>
          {data.counts.total > 0 && (
            <span style={{ fontSize: "0.85rem", color: "var(--text-muted)" }}>
              {data.counts.total} total · {data.counts.critical} critical · {data.counts.warning} warning · {data.counts.info} info
            </span>
          )}
        </div>
        <button className="btn btn-sm" onClick={onReload} disabled={loading}>
          {loading ? "Loading…" : "Re-check"}
        </button>
      </div>

      <div style={{ fontSize: "0.78rem", color: "var(--text-muted)", marginBottom: "0.75rem" }}>
        Generated: {new Date(data.generated_at).toLocaleString()} · Comparing
        {" "}{new Date(data.window.current.since).toLocaleDateString()} - {new Date(data.window.current.until).toLocaleDateString()}
        {" "}vs.{" "}
        {new Date(data.window.previous.since).toLocaleDateString()} - {new Date(data.window.previous.until).toLocaleDateString()}
      </div>

      {data.anomalies.length === 0 ? (
        <div style={{ padding: "1.25rem", textAlign: "center", color: "var(--success)", background: "color-mix(in srgb, var(--success) 8%, transparent)", borderRadius: "0.4rem" }}>
          No anomalies detected — performance is steady week-over-week.
        </div>
      ) : (
        <div style={{ display: "flex", flexDirection: "column", gap: "0.5rem" }}>
          {data.anomalies.map((a: AnomalyItem, i) => (
            <div key={i} style={{
              padding: "0.6rem 0.85rem",
              borderLeft: `3px solid ${SEV_COLOR[a.severity]}`,
              background: "var(--bg-elevated, rgba(255,255,255,0.02))",
              borderRadius: "0 0.3rem 0.3rem 0",
              fontSize: "0.85rem",
            }}>
              <div style={{ display: "flex", gap: "0.6rem", alignItems: "center", marginBottom: "0.25rem", flexWrap: "wrap" }}>
                <SeverityBadge severity={a.severity} />
                <code style={{ fontSize: "0.72rem", color: "var(--text-muted)" }}>{a.rule}</code>
                <span style={{ fontSize: "0.78rem", color: "var(--text-muted)" }}>{a.entity_type}: {a.entity_name}</span>
              </div>
              <div>{a.message}</div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export default function HealthPage({ selectedAccount }: { selectedAccount: AdAccount | null }) {
  const [attribution, setAttribution] = useState<AttributionHealth | null>(null);
  const [anomalies, setAnomalies] = useState<AnomalyReport | null>(null);
  const [loadingAttribution, setLoadingAttribution] = useState(false);
  const [loadingAnomalies, setLoadingAnomalies] = useState(false);
  const [emailing, setEmailing] = useState(false);
  const [error, setError] = useState("");

  const loadAttribution = useCallback(async () => {
    setLoadingAttribution(true);
    try {
      const data = await getAttributionHealth(24);
      setAttribution(data);
      setError("");
    } catch (e: any) {
      setError(`Attribution health: ${e.message}`);
    } finally {
      setLoadingAttribution(false);
    }
  }, []);

  const loadAnomalies = useCallback(async () => {
    setLoadingAnomalies(true);
    try {
      const data = await getAnomalies(selectedAccount?.account_id, 7);
      setAnomalies(data);
      setError("");
    } catch (e: any) {
      setError(`Anomalies: ${e.message}`);
    } finally {
      setLoadingAnomalies(false);
    }
  }, [selectedAccount]);

  const handleEmail = async () => {
    setEmailing(true);
    try {
      await emailAttributionHealth(true);
      alert("Attribution health email sent.");
    } catch (e: any) {
      alert(`Email failed: ${e.message}`);
    } finally {
      setEmailing(false);
    }
  };

  useEffect(() => { loadAttribution(); }, [loadAttribution]);
  useEffect(() => { loadAnomalies(); }, [loadAnomalies]);

  return (
    <main className="dashboard">
      {error && <div className="error-banner" style={{ marginBottom: "1rem" }}>{error}</div>}

      <AttributionCard
        data={attribution}
        onReload={loadAttribution}
        onEmail={handleEmail}
        loading={loadingAttribution}
        emailing={emailing}
      />

      <AnomaliesCard
        data={anomalies}
        onReload={loadAnomalies}
        loading={loadingAnomalies}
      />
    </main>
  );
}
