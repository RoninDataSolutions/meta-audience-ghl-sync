import { useState, useEffect, useCallback } from "react";
import type { AdAccount } from "../types";
import {
  getTokenValidation,
  getTokenAudit,
  type TokenValidationReport,
  type TokenStatus,
  type TokenAuditReport,
  type TokenAuditHit,
} from "../api";

const SEV: Record<string, string> = {
  ok:     "var(--success, #10a37f)",
  warn:   "var(--warning, #d68910)",
  fail:   "var(--danger,  #c0392b)",
  muted:  "var(--text-muted, #888)",
};

const KIND_COLOR: Record<string, string> = {
  direct:         SEV.fail,    // bare settings.X — most suspicious
  presence_check: SEV.warn,    // if settings.X: — feature toggle
  fallback:       SEV.ok,      // creds.X or settings.X — by design
  migration:      SEV.muted,
  by_design:      SEV.muted,
};

const KIND_LABEL: Record<string, string> = {
  direct:         "Direct env read",
  presence_check: "Presence check",
  fallback:       "Resolver fallback",
  migration:      "Migration script",
  by_design:      "By design",
};

function Pill({ children, color }: { children: any; color: string }) {
  return (
    <span style={{
      display: "inline-block",
      padding: "0.15rem 0.55rem",
      borderRadius: "9999px",
      fontSize: "0.7rem",
      fontWeight: 700,
      textTransform: "uppercase",
      letterSpacing: "0.04em",
      background: `color-mix(in srgb, ${color} 15%, transparent)`,
      color,
    }}>{children}</span>
  );
}

function ServiceCard({ svc }: { svc: TokenStatus }) {
  const color = svc.valid ? SEV.ok : SEV.fail;
  return (
    <div className="card" style={{ flex: "1 1 280px", minWidth: 280 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "0.5rem", gap: "0.5rem" }}>
        <h3 style={{ margin: 0, fontSize: "1rem" }}>{svc.service}</h3>
        <Pill color={color}>{svc.valid ? "VALID" : "INVALID"}</Pill>
      </div>
      <div style={{ fontSize: "0.78rem", color: "var(--text-muted)", marginBottom: "0.6rem" }}>
        {svc.used_for}
      </div>
      <table style={{ width: "100%", fontSize: "0.78rem" }}>
        <tbody>
          <tr><td style={{ color: "var(--text-muted)", paddingRight: "0.5rem" }}>Field</td>
              <td><code>{svc.field}</code></td></tr>
          <tr><td style={{ color: "var(--text-muted)", paddingRight: "0.5rem" }}>Source</td>
              <td><Pill color={svc.source.startsWith("sm") ? SEV.ok : SEV.warn}>{svc.source}</Pill></td></tr>
          <tr><td style={{ color: "var(--text-muted)", paddingRight: "0.5rem" }}>Key</td>
              <td><code style={{ fontSize: "0.72rem" }}>{svc.masked_key || "—"}</code></td></tr>
          {svc.dataset_id && (
            <tr><td style={{ color: "var(--text-muted)" }}>Dataset</td>
                <td><code>{svc.dataset_id}</code></td></tr>
          )}
          {svc.location_id && (
            <tr><td style={{ color: "var(--text-muted)" }}>Location</td>
                <td><code>{svc.location_id}</code> {svc.location_name && <span style={{ color: "var(--text-muted)" }}>· {svc.location_name}</span>}</td></tr>
          )}
        </tbody>
      </table>
      {svc.error && (
        <div style={{ marginTop: "0.5rem", padding: "0.4rem 0.6rem", background: `color-mix(in srgb, ${SEV.fail} 10%, transparent)`, borderLeft: `3px solid ${SEV.fail}`, fontSize: "0.75rem", color: SEV.fail }}>
          <code>{svc.error}</code>
        </div>
      )}
    </div>
  );
}

function AuditRow({ hit }: { hit: TokenAuditHit }) {
  const color = KIND_COLOR[hit.kind] ?? SEV.muted;
  return (
    <tr style={{ borderBottom: "1px solid var(--border, rgba(255,255,255,0.06))" }}>
      <td style={{ padding: "0.4rem 0.5rem" }}><Pill color={color}>{KIND_LABEL[hit.kind] ?? hit.kind}</Pill></td>
      <td style={{ padding: "0.4rem 0.5rem", fontSize: "0.78rem" }}><code>{hit.file}:{hit.line}</code></td>
      <td style={{ padding: "0.4rem 0.5rem", fontSize: "0.75rem" }}><code style={{ color: "var(--text-muted)" }}>{hit.token}</code></td>
      <td style={{ padding: "0.4rem 0.5rem", fontSize: "0.75rem", maxWidth: 600 }}>
        <code style={{ whiteSpace: "pre-wrap", wordBreak: "break-word" }}>{hit.snippet}</code>
      </td>
    </tr>
  );
}

export default function TokensPage({ selectedAccount }: { selectedAccount: AdAccount | null }) {
  const [validation, setValidation] = useState<TokenValidationReport | null>(null);
  const [audit, setAudit] = useState<TokenAuditReport | null>(null);
  const [loadingValidation, setLoadingValidation] = useState(false);
  const [loadingAudit, setLoadingAudit] = useState(false);
  const [error, setError] = useState("");
  const [kindFilter, setKindFilter] = useState<string>("all");

  const loadValidation = useCallback(async () => {
    setLoadingValidation(true);
    try {
      const data = await getTokenValidation(selectedAccount?.account_id);
      setValidation(data);
      setError("");
    } catch (e: any) {
      setError(`Validation: ${e.message}`);
    } finally {
      setLoadingValidation(false);
    }
  }, [selectedAccount]);

  const loadAudit = useCallback(async () => {
    setLoadingAudit(true);
    try {
      const data = await getTokenAudit();
      setAudit(data);
    } catch (e: any) {
      setError(`Audit: ${e.message}`);
    } finally {
      setLoadingAudit(false);
    }
  }, []);

  useEffect(() => { loadValidation(); }, [loadValidation]);
  useEffect(() => { loadAudit(); }, [loadAudit]);

  const filteredHits = audit?.hits.filter(h => kindFilter === "all" || h.kind === kindFilter) ?? [];

  return (
    <main className="dashboard">
      {error && <div className="error-banner" style={{ marginBottom: "1rem" }}>{error}</div>}

      {/* Live validation */}
      <div className="card" style={{ marginBottom: "1rem", display: "flex", justifyContent: "space-between", alignItems: "center", gap: "1rem", flexWrap: "wrap" }}>
        <div>
          <h2 style={{ margin: 0 }}>Token Validation</h2>
          <div style={{ fontSize: "0.85rem", color: "var(--text-muted)", marginTop: "0.25rem" }}>
            Live-tests every credential by calling its native API. Shows whether the running code is using AWS Secrets Manager or env fallback.
          </div>
          {validation && (
            <div style={{ marginTop: "0.4rem", fontSize: "0.78rem", color: "var(--text-muted)" }}>
              Account: <code>{validation.account_id || "default/env"}</code>
              {" · "}{validation.summary.valid}/{validation.summary.total} valid
              {" · "}checked {new Date(validation.checked_at).toLocaleTimeString()}
            </div>
          )}
        </div>
        <button className="btn btn-primary" onClick={loadValidation} disabled={loadingValidation}>
          {loadingValidation ? "Testing…" : "Re-test all"}
        </button>
      </div>

      <div style={{ display: "flex", flexWrap: "wrap", gap: "0.75rem", marginBottom: "1.5rem" }}>
        {validation?.services.map((s) => <ServiceCard key={s.field} svc={s} />)}
      </div>

      {/* Code audit */}
      <div className="card">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "0.75rem", flexWrap: "wrap", gap: "0.5rem" }}>
          <div>
            <h2 style={{ margin: 0 }}>Code Audit — env-token references</h2>
            <div style={{ fontSize: "0.85rem", color: "var(--text-muted)", marginTop: "0.25rem" }}>
              Grep-scans the deployed backend for any direct <code>settings.X_TOKEN</code> reads. <strong style={{ color: SEV.fail }}>Direct env read</strong> hits are most suspicious — those bypass AWS Secrets Manager.
            </div>
          </div>
          <div style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
            <select className="form-select" style={{ width: "auto", fontSize: "0.8rem" }}
                    value={kindFilter} onChange={(e) => setKindFilter(e.target.value)}>
              <option value="all">All ({audit?.hits.length ?? 0})</option>
              {audit && Object.entries(audit.counts).map(([k, v]) => (
                <option key={k} value={k}>{KIND_LABEL[k] ?? k} ({v})</option>
              ))}
            </select>
            <button className="btn btn-sm" onClick={loadAudit} disabled={loadingAudit}>
              {loadingAudit ? "Scanning…" : "Re-scan"}
            </button>
          </div>
        </div>

        {audit && (
          <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", marginBottom: "0.5rem" }}>
            {Object.entries(audit.counts).map(([k, v]) => (
              <Pill key={k} color={KIND_COLOR[k] ?? SEV.muted}>{KIND_LABEL[k] ?? k}: {v}</Pill>
            ))}
          </div>
        )}

        {filteredHits.length === 0 ? (
          <div style={{ padding: "1rem", color: "var(--text-muted)", textAlign: "center" }}>
            {loadingAudit ? "Scanning…" : "No hits."}
          </div>
        ) : (
          <table style={{ width: "100%", borderCollapse: "collapse", marginTop: "0.5rem" }}>
            <thead>
              <tr style={{ textAlign: "left", fontSize: "0.72rem", color: "var(--text-muted)", textTransform: "uppercase" }}>
                <th style={{ padding: "0.4rem 0.5rem" }}>Kind</th>
                <th style={{ padding: "0.4rem 0.5rem" }}>Location</th>
                <th style={{ padding: "0.4rem 0.5rem" }}>Token</th>
                <th style={{ padding: "0.4rem 0.5rem" }}>Snippet</th>
              </tr>
            </thead>
            <tbody>
              {filteredHits.map((h, i) => <AuditRow key={`${h.file}:${h.line}:${i}`} hit={h} />)}
            </tbody>
          </table>
        )}
      </div>
    </main>
  );
}
