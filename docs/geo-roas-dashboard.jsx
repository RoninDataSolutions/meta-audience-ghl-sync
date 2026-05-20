import { useState } from "react";

const data = {
  high: [
    { state: "Ohio", code: "OH", spent: 98, ltv: 478, roas: 4.9, paying: 2 },
    { state: "Illinois", code: "IL", spent: 247, ltv: 1035, roas: 4.2, paying: 3 },
    { state: "Massachusetts", code: "MA", spent: 155, ltv: 492, roas: 3.2, paying: 5 },
    { state: "Virginia", code: "VA", spent: 172, ltv: 418, roas: 2.4, paying: 2 },
    { state: "California", code: "CA", spent: 1192, ltv: 2857, roas: 2.4, paying: 12 },
    { state: "Pennsylvania", code: "PA", spent: 154, ltv: 367, roas: 2.4, paying: 2 },
    { state: "Maryland", code: "MD", spent: 113, ltv: 248, roas: 2.2, paying: 1 },
    { state: "New York", code: "NY", spent: 304, ltv: 670, roas: 2.2, paying: 4 },
    { state: "Florida", code: "FL", spent: 347, ltv: 587, roas: 2.0, paying: 2 },
  ],
  medium: [
    { state: "Tennessee", code: "TN", spent: 65, ltv: 100, roas: 1.5, paying: null },
    { state: "Washington", code: "WA", spent: 340, ltv: 519, roas: 1.5, paying: null },
    { state: "Texas", code: "TX", spent: 1371, ltv: 1936, roas: 1.4, paying: null },
  ],
  low: [
    { state: "New Jersey", code: "NJ", spent: 386, ltv: 368, roas: 0.95, paying: null },
    { state: "Georgia", code: "GA", spent: 232, ltv: 124, roas: 0.53, paying: null },
    { state: "Michigan", code: "MI", spent: 157, ltv: 15, roas: 0.10, paying: null },
    { state: "Arizona", code: "AZ", spent: 92, ltv: 15, roas: 0.16, paying: null },
  ],
  zero: "NC, CO, CT, MO, IN, MN, SC, NV, OR, AR, AL, OK, KY, DE, LA, KS, NH, IA, MS, NM, NE, HI, RI, ID, WV, ND, MT, ME, AK, VT, SD, WY",
  untapped: [
    { state: "Wisconsin", code: "WI", ltv: 269, spent: 34 },
  ],
};

const includeList = "Ohio, Illinois, Massachusetts, Virginia, California, Pennsylvania, Maryland, New York, Florida, Wisconsin";
const excludeList = "North Carolina, Colorado, Connecticut, Missouri, Indiana, Minnesota, South Carolina, Nevada, Oregon, Arkansas, Alabama, Oklahoma, Kentucky, Delaware, Louisiana, Kansas, New Hampshire, Iowa, Mississippi, New Mexico, Nebraska, Hawaii, Rhode Island, Idaho, West Virginia, North Dakota, Montana, Maine, Alaska, Vermont, South Dakota, Wyoming, New Jersey, Georgia, Michigan, Arizona";

function RoasBar({ spent, ltv, maxLtv }) {
  const spentW = (spent / maxLtv) * 100;
  const ltvW = (ltv / maxLtv) * 100;
  return (
    <div style={{ position: "relative", height: 6, background: "rgba(255,255,255,0.04)", borderRadius: 3, overflow: "hidden" }}>
      <div style={{ position: "absolute", left: 0, top: 0, height: "100%", width: `${ltvW}%`, background: "rgba(52, 211, 153, 0.25)", borderRadius: 3 }} />
      <div style={{ position: "absolute", left: 0, top: 0, height: "100%", width: `${spentW}%`, background: "rgba(251, 113, 133, 0.5)", borderRadius: 3 }} />
    </div>
  );
}

function CopyBlock({ label, text, accent }) {
  const [copied, setCopied] = useState(false);
  const copy = () => {
    navigator.clipboard.writeText(text);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };
  return (
    <div style={{ background: "rgba(255,255,255,0.03)", border: "1px solid rgba(255,255,255,0.06)", borderRadius: 10, padding: "16px 20px", marginTop: 12 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
        <span style={{ fontFamily: "'DM Sans', sans-serif", fontSize: 11, fontWeight: 600, letterSpacing: "0.08em", textTransform: "uppercase", color: accent }}>{label}</span>
        <button onClick={copy} style={{
          background: copied ? "rgba(52,211,153,0.15)" : "rgba(255,255,255,0.06)",
          border: "1px solid rgba(255,255,255,0.08)",
          borderRadius: 6, padding: "4px 12px", cursor: "pointer",
          fontFamily: "'DM Sans', sans-serif", fontSize: 11, fontWeight: 500,
          color: copied ? "#34d399" : "rgba(255,255,255,0.5)", transition: "all 0.2s"
        }}>
          {copied ? "✓ Copied" : "Copy"}
        </button>
      </div>
      <p style={{ fontFamily: "'DM Mono', monospace", fontSize: 12, color: "rgba(255,255,255,0.55)", lineHeight: 1.6, margin: 0, wordBreak: "break-word" }}>{text}</p>
      <p style={{ fontFamily: "'DM Sans', sans-serif", fontSize: 10.5, color: "rgba(255,255,255,0.25)", margin: "8px 0 0", fontStyle: "italic" }}>
        Paste into Ad Set → Audience → Locations → {label.includes("Include") ? "Include" : "Exclude"}
      </p>
    </div>
  );
}

export default function GeoRoasDashboard() {
  const [tab, setTab] = useState("overview");
  const maxLtv = 2857;

  const fmt = (n) => "$" + n.toLocaleString();

  return (
    <div style={{
      minHeight: "100vh", background: "#0a0a0c",
      fontFamily: "'DM Sans', sans-serif", color: "#e8e8ec", padding: "32px 20px"
    }}>
      <link href="https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700&family=DM+Mono:wght@400;500&family=Playfair+Display:wght@700;800&display=swap" rel="stylesheet" />

      {/* Header */}
      <div style={{ maxWidth: 720, margin: "0 auto" }}>
        <div style={{ display: "flex", alignItems: "baseline", gap: 12, marginBottom: 4 }}>
          <h1 style={{ fontFamily: "'Playfair Display', serif", fontSize: 28, fontWeight: 800, margin: 0, letterSpacing: "-0.02em" }}>
            Geo ROAS
          </h1>
          <span style={{ fontSize: 12, color: "rgba(255,255,255,0.3)", fontWeight: 500 }}>LAST 366 DAYS</span>
        </div>
        <p style={{ fontSize: 13.5, color: "rgba(255,255,255,0.4)", margin: "4px 0 24px", lineHeight: 1.5 }}>
          Geographic ad performance by lifetime value return on ad spend
        </p>

        {/* Summary Cards */}
        <div style={{ display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: 10, marginBottom: 28 }}>
          {[
            { label: "Total Spend", val: "$6,483", sub: "~$531/mo" },
            { label: "Lifetime Value", val: "$10,676", sub: "from paying geos" },
            { label: "Blended ROAS", val: "1.65×", sub: "overall return" },
            { label: "Projected Gain", val: "+$5,331", sub: "after reallocation", accent: true },
          ].map((c, i) => (
            <div key={i} style={{
              background: c.accent ? "rgba(52,211,153,0.06)" : "rgba(255,255,255,0.03)",
              border: `1px solid ${c.accent ? "rgba(52,211,153,0.15)" : "rgba(255,255,255,0.06)"}`,
              borderRadius: 10, padding: "14px 16px"
            }}>
              <div style={{ fontSize: 10, fontWeight: 600, letterSpacing: "0.08em", textTransform: "uppercase", color: "rgba(255,255,255,0.35)", marginBottom: 6 }}>{c.label}</div>
              <div style={{ fontSize: 20, fontWeight: 700, color: c.accent ? "#34d399" : "#e8e8ec", fontFamily: "'DM Mono', monospace" }}>{c.val}</div>
              <div style={{ fontSize: 11, color: "rgba(255,255,255,0.3)", marginTop: 2 }}>{c.sub}</div>
            </div>
          ))}
        </div>

        {/* Tabs */}
        <div style={{ display: "flex", gap: 2, marginBottom: 24, background: "rgba(255,255,255,0.03)", borderRadius: 8, padding: 3 }}>
          {[
            { id: "overview", label: "Performance Tiers" },
            { id: "actions", label: "Action Items" },
          ].map(t => (
            <button key={t.id} onClick={() => setTab(t.id)} style={{
              flex: 1, padding: "8px 0", border: "none", borderRadius: 6, cursor: "pointer",
              fontFamily: "'DM Sans', sans-serif", fontSize: 12, fontWeight: 600,
              background: tab === t.id ? "rgba(255,255,255,0.08)" : "transparent",
              color: tab === t.id ? "#e8e8ec" : "rgba(255,255,255,0.35)",
              transition: "all 0.2s"
            }}>{t.label}</button>
          ))}
        </div>

        {tab === "overview" && (
          <div>
            {/* HIGH ROAS */}
            <Section
              icon="▲" color="#34d399" title="High ROAS" subtitle="Scale 15–25%"
              summary={`$7,152 LTV on $2,781 spent · Avg 2.9× ROAS`}
            >
              <table style={{ width: "100%", borderCollapse: "collapse" }}>
                <thead>
                  <tr style={{ borderBottom: "1px solid rgba(255,255,255,0.06)" }}>
                    {["State", "Spent", "LTV", "ROAS", "Cust.", ""].map((h, i) => (
                      <th key={i} style={{ padding: "8px 8px 8px 0", fontSize: 10, fontWeight: 600, letterSpacing: "0.06em", textTransform: "uppercase", color: "rgba(255,255,255,0.3)", textAlign: i > 0 && i < 5 ? "right" : "left" }}>{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {data.high.map((r, i) => (
                    <tr key={i} style={{ borderBottom: "1px solid rgba(255,255,255,0.03)" }}>
                      <td style={{ padding: "10px 8px 10px 0", fontSize: 13, fontWeight: 500 }}>
                        <span style={{ color: "rgba(255,255,255,0.35)", fontSize: 11, marginRight: 6, fontFamily: "'DM Mono', monospace" }}>{r.code}</span>
                        {r.state}
                      </td>
                      <td style={{ textAlign: "right", fontSize: 12, color: "rgba(255,255,255,0.5)", fontFamily: "'DM Mono', monospace" }}>{fmt(r.spent)}</td>
                      <td style={{ textAlign: "right", fontSize: 12, fontWeight: 600, color: "#34d399", fontFamily: "'DM Mono', monospace" }}>{fmt(r.ltv)}</td>
                      <td style={{ textAlign: "right", fontSize: 12, fontWeight: 600, fontFamily: "'DM Mono', monospace" }}>{r.roas}×</td>
                      <td style={{ textAlign: "right", fontSize: 12, color: "rgba(255,255,255,0.4)", fontFamily: "'DM Mono', monospace" }}>{r.paying}</td>
                      <td style={{ width: 120, padding: "10px 0 10px 12px" }}><RoasBar spent={r.spent} ltv={r.ltv} maxLtv={maxLtv} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Section>

            {/* MEDIUM ROAS */}
            <Section icon="—" color="#fbbf24" title="Medium ROAS" subtitle="Hold steady" summary="$2,555 LTV on $1,776 spent · Avg 1.4× ROAS">
              <table style={{ width: "100%", borderCollapse: "collapse" }}>
                <tbody>
                  {data.medium.map((r, i) => (
                    <tr key={i} style={{ borderBottom: "1px solid rgba(255,255,255,0.03)" }}>
                      <td style={{ padding: "10px 8px 10px 0", fontSize: 13, fontWeight: 500 }}>
                        <span style={{ color: "rgba(255,255,255,0.35)", fontSize: 11, marginRight: 6, fontFamily: "'DM Mono', monospace" }}>{r.code}</span>
                        {r.state}
                      </td>
                      <td style={{ textAlign: "right", fontSize: 12, color: "rgba(255,255,255,0.5)", fontFamily: "'DM Mono', monospace" }}>{fmt(r.spent)}</td>
                      <td style={{ textAlign: "right", fontSize: 12, fontWeight: 600, color: "#fbbf24", fontFamily: "'DM Mono', monospace" }}>{fmt(r.ltv)}</td>
                      <td style={{ textAlign: "right", fontSize: 12, fontWeight: 600, fontFamily: "'DM Mono', monospace" }}>{r.roas}×</td>
                      <td style={{ width: 120, padding: "10px 0 10px 12px" }}><RoasBar spent={r.spent} ltv={r.ltv} maxLtv={maxLtv} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Section>

            {/* LOW ROAS */}
            <Section icon="▼" color="#fb7185" title="Low ROAS" subtitle="Cut — losing $499" summary="$522 LTV on $867 spent · Below 1× return">
              <table style={{ width: "100%", borderCollapse: "collapse" }}>
                <tbody>
                  {data.low.map((r, i) => (
                    <tr key={i} style={{ borderBottom: "1px solid rgba(255,255,255,0.03)" }}>
                      <td style={{ padding: "10px 8px 10px 0", fontSize: 13, fontWeight: 500 }}>
                        <span style={{ color: "rgba(255,255,255,0.35)", fontSize: 11, marginRight: 6, fontFamily: "'DM Mono', monospace" }}>{r.code}</span>
                        {r.state}
                      </td>
                      <td style={{ textAlign: "right", fontSize: 12, color: "rgba(255,255,255,0.5)", fontFamily: "'DM Mono', monospace" }}>{fmt(r.spent)}</td>
                      <td style={{ textAlign: "right", fontSize: 12, fontWeight: 600, color: "#fb7185", fontFamily: "'DM Mono', monospace" }}>{fmt(r.ltv)}</td>
                      <td style={{ textAlign: "right", fontSize: 12, fontWeight: 600, fontFamily: "'DM Mono', monospace" }}>{r.roas}×</td>
                      <td style={{ width: 120, padding: "10px 0 10px 12px" }}><RoasBar spent={r.spent} ltv={r.ltv} maxLtv={maxLtv} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Section>

            {/* ZERO ROAS */}
            <Section icon="✗" color="#64748b" title="Zero ROAS" subtitle="Exclude — $985 wasted" summary="32 states with spend but no paying customers">
              <p style={{ fontSize: 12, color: "rgba(255,255,255,0.4)", lineHeight: 1.8, margin: 0, fontFamily: "'DM Mono', monospace" }}>
                {data.zero}
              </p>
            </Section>

            {/* UNTAPPED */}
            <Section icon="◇" color="#818cf8" title="Untapped" subtitle="Prospecting opportunity" summary="Existing customers, minimal ad spend">
              <div style={{ display: "flex", alignItems: "center", gap: 16, padding: "8px 0" }}>
                <span style={{ fontSize: 14, fontWeight: 600 }}>
                  <span style={{ color: "rgba(255,255,255,0.35)", fontSize: 11, marginRight: 6, fontFamily: "'DM Mono', monospace" }}>WI</span>
                  Wisconsin
                </span>
                <span style={{ fontSize: 12, color: "#818cf8", fontFamily: "'DM Mono', monospace", fontWeight: 600 }}>$269 LTV</span>
                <span style={{ fontSize: 11, color: "rgba(255,255,255,0.3)" }}>only $34 spent</span>
              </div>
              <p style={{ fontSize: 12, color: "rgba(255,255,255,0.4)", margin: "8px 0 0", lineHeight: 1.5 }}>
                → Build a state-targeted prospecting campaign + Lookalike 1% from top-LTV customers
              </p>
            </Section>
          </div>
        )}

        {tab === "actions" && (
          <div>
            {/* Reallocation callout */}
            <div style={{
              background: "linear-gradient(135deg, rgba(52,211,153,0.08), rgba(129,140,248,0.06))",
              border: "1px solid rgba(52,211,153,0.15)",
              borderRadius: 12, padding: "20px 24px", marginBottom: 24
            }}>
              <div style={{ fontSize: 11, fontWeight: 600, letterSpacing: "0.08em", textTransform: "uppercase", color: "#34d399", marginBottom: 8 }}>⇄ Reallocation Opportunity</div>
              <p style={{ fontSize: 14, color: "rgba(255,255,255,0.8)", margin: 0, lineHeight: 1.6 }}>
                Cutting <strong style={{ color: "#fb7185" }}>$1,852</strong> of Low + Zero ROAS spend and redirecting to High ROAS geos (avg 2.9×) projects <strong style={{ color: "#34d399" }}>~$5,331</strong> in additional revenue.
              </p>
            </div>

            {/* Action steps */}
            <div style={{ display: "flex", flexDirection: "column", gap: 16, marginBottom: 24 }}>
              {[
                { num: "01", text: "Scale High ROAS geos 15–25% — these 9 states return $2.57 for every $1", color: "#34d399" },
                { num: "02", text: "Hold Medium ROAS geos (TX, WA, TN) — profitable but not enough data to scale yet", color: "#fbbf24" },
                { num: "03", text: "Exclude Low + Zero ROAS states (36 total) from all ad sets immediately", color: "#fb7185" },
                { num: "04", text: "Launch Wisconsin prospecting — state-targeted campaign with Lookalike 1% audience", color: "#818cf8" },
              ].map((s, i) => (
                <div key={i} style={{ display: "flex", gap: 14, alignItems: "flex-start" }}>
                  <span style={{ fontFamily: "'DM Mono', monospace", fontSize: 13, fontWeight: 600, color: s.color, minWidth: 24 }}>{s.num}</span>
                  <span style={{ fontSize: 13, color: "rgba(255,255,255,0.7)", lineHeight: 1.5 }}>{s.text}</span>
                </div>
              ))}
            </div>

            {/* Copy blocks */}
            <CopyBlock label="✓ Include in ads — 10 states" text={includeList} accent="#34d399" />
            <CopyBlock label="✗ Exclude from ads — 36 states" text={excludeList} accent="#fb7185" />
          </div>
        )}

        <div style={{ textAlign: "center", marginTop: 40, paddingBottom: 20 }}>
          <span style={{ fontSize: 10, color: "rgba(255,255,255,0.15)", letterSpacing: "0.1em", textTransform: "uppercase" }}>Ronin Data Solutions</span>
        </div>
      </div>
    </div>
  );
}

function Section({ icon, color, title, subtitle, summary, children }) {
  return (
    <div style={{
      background: "rgba(255,255,255,0.02)",
      border: "1px solid rgba(255,255,255,0.05)",
      borderRadius: 12, padding: "20px 24px", marginBottom: 14
    }}>
      <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 4 }}>
        <span style={{ color, fontSize: 14, fontWeight: 700 }}>{icon}</span>
        <h2 style={{ fontSize: 16, fontWeight: 700, margin: 0 }}>{title}</h2>
        <span style={{ fontSize: 11, color: "rgba(255,255,255,0.35)", fontWeight: 500, marginLeft: "auto" }}>{subtitle}</span>
      </div>
      <p style={{ fontSize: 11.5, color: "rgba(255,255,255,0.4)", margin: "4px 0 14px", fontFamily: "'DM Mono', monospace" }}>{summary}</p>
      {children}
    </div>
  );
}
