import type {
  SyncConfig,
  CustomField,
  SyncStatus,
  SyncHistory,
  SyncRunDetail,
  AdAccount,
  AuditReport,
  AuditReportDetail,
} from "./types";

const BASE = "";

async function request<T>(url: string, options?: RequestInit): Promise<T> {
  const resp = await fetch(`${BASE}${url}`, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!resp.ok) {
    const err = await resp.json().catch(() => ({ detail: resp.statusText }));
    throw new Error(err.detail || resp.statusText);
  }
  return resp.json();
}

export async function getCustomFields(): Promise<CustomField[]> {
  const data = await request<{ customFields: CustomField[] }>(
    "/api/custom-fields"
  );
  return data.customFields;
}

export async function getConfig(accountId?: string): Promise<{
  config: SyncConfig | null;
  meta_ad_account_id: string;
  ghl_location_name: string;
  smtp_from: string;
  smtp_to: string;
}> {
  const qs = accountId ? `?account_id=${accountId}` : "";
  return request(`/api/config${qs}`);
}

export async function saveConfig(
  payload: {
    ghl_ltv_field_key: string;
    ghl_ltv_field_name: string;
    meta_audience_id?: string;
    meta_lookalike_id?: string;
  },
  accountId?: string
): Promise<{ config: SyncConfig }> {
  const qs = accountId ? `?account_id=${accountId}` : "";
  return request(`/api/config${qs}`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function triggerSync(accountId?: string): Promise<{
  message: string;
  config_id: number;
}> {
  const qs = accountId ? `?account_id=${accountId}` : "";
  return request(`/api/sync/trigger${qs}`, { method: "POST" });
}

export async function getSyncStatus(accountId?: string): Promise<SyncStatus> {
  const qs = accountId ? `?account_id=${accountId}` : "";
  return request(`/api/sync/status${qs}`);
}

export async function getSyncHistory(
  page: number = 1,
  accountId?: string
): Promise<SyncHistory> {
  const qs = new URLSearchParams({ page: String(page) });
  if (accountId) qs.set("account_id", accountId);
  return request(`/api/sync/history?${qs}`);
}

export async function getSyncDetail(id: number): Promise<SyncRunDetail> {
  return request(`/api/sync/${id}`);
}

export async function sendTestEmail(): Promise<{
  success: boolean;
  message: string;
}> {
  return request("/api/email/test", { method: "POST" });
}

// ── Ad Accounts ─────────────────────────────────────────────────────────────

export async function getAccounts(): Promise<{ accounts: AdAccount[] }> {
  return request("/api/accounts");
}

export async function createAccount(payload: {
  account_id: string;
  account_name: string;
  meta_access_token?: string;
  notification_email?: string;
  audit_cron?: string;
  website_url?: string;
  business_profile?: Record<string, unknown>;
}): Promise<AdAccount> {
  return request("/api/accounts", { method: "POST", body: JSON.stringify(payload) });
}

export async function updateAccount(
  id: number,
  payload: {
    account_name?: string;
    meta_access_token?: string;
    notification_email?: string;
    audit_cron?: string;
    is_active?: boolean;
    website_url?: string;
    business_profile?: Record<string, unknown>;
    business_notes?: string;
  }
): Promise<AdAccount> {
  return request(`/api/accounts/${id}`, { method: "PUT", body: JSON.stringify(payload) });
}

export async function deactivateAccount(id: number): Promise<void> {
  return request(`/api/accounts/${id}`, { method: "DELETE" });
}

export async function testAccountToken(
  id: number
): Promise<{ status: string; account_name?: string; detail?: string }> {
  return request(`/api/accounts/${id}/test`, { method: "POST" });
}

export async function getCredentialStatus(id: number): Promise<{
  has_sm_credentials: boolean;
  secret_name?: string;
  keys: Record<string, boolean>;
}> {
  return request(`/api/accounts/${id}/credential-status`);
}

export async function saveCredentials(
  id: number,
  payload: Record<string, string>
): Promise<{ status: string; secret_name: string; arn: string }> {
  return request(`/api/accounts/${id}/credentials`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

// ── Audit ───────────────────────────────────────────────────────────────────

export async function triggerAudit(payload: {
  account_id?: string;
  models?: string[];
  report_notes?: string;
}): Promise<{ status: string; report_id: number; account_name: string }> {
  return request("/api/audit/trigger", { method: "POST", body: JSON.stringify(payload) });
}

export async function getAuditReports(params?: {
  limit?: number;
  offset?: number;
  account_id?: string;
}): Promise<{ reports: AuditReport[]; total: number }> {
  const qs = new URLSearchParams();
  if (params?.limit) qs.set("limit", String(params.limit));
  if (params?.offset) qs.set("offset", String(params.offset));
  if (params?.account_id) qs.set("account_id", params.account_id);
  return request(`/api/audit/reports?${qs}`);
}

export async function getAuditReport(id: number): Promise<AuditReportDetail> {
  return request(`/api/audit/reports/${id}`);
}

export async function deleteAuditReport(id: number): Promise<void> {
  return request(`/api/audit/reports/${id}`, { method: "DELETE" });
}

export async function reanalyzeAudit(
  id: number,
  payload: { models?: string[]; context_text?: string }
): Promise<{ status: string; report_id: number; models: string[]; message: string }> {
  return request(`/api/audit/reports/${id}/reanalyze`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function addAuditContext(
  id: number,
  text: string
): Promise<{ audit_contexts: Array<{ text: string; added_at: string }> }> {
  return request(`/api/audit/reports/${id}/context`, {
    method: "POST",
    body: JSON.stringify({ text }),
  });
}

// ── Conversions ──────────────────────────────────────────────────────────────

import type { Conversion, ConversionStats } from "./types";

export async function getConversions(params?: {
  limit?: number;
  offset?: number;
  status?: string;
  source?: string;
}): Promise<{ conversions: Conversion[]; total: number; stats: ConversionStats }> {
  const qs = new URLSearchParams();
  if (params?.limit)  qs.set("limit",  String(params.limit));
  if (params?.offset) qs.set("offset", String(params.offset));
  if (params?.status) qs.set("status", params.status);
  if (params?.source) qs.set("source", params.source);
  return request(`/api/conversions?${qs}`);
}

export async function getConversionDetail(id: number): Promise<Conversion> {
  return request(`/api/conversions/${id}`);
}

export async function retryConversion(id: number): Promise<{ status: string; id: number }> {
  return request(`/api/conversions/${id}/retry`, { method: "POST" });
}

export async function syncAllConversions(
  accountId?: string,
  daysBack: number = 7,
): Promise<{ status: string; days_back: number; account_id: string | null }> {
  const params = new URLSearchParams({ days_back: String(daysBack) });
  if (accountId) params.set("account_id", accountId);
  return request(`/api/conversions/sync-all?${params.toString()}`, { method: "POST" });
}

// ── Health (attribution watcher + anomalies) ─────────────────────────────────

export interface AttributionHealth {
  window_hours: number;
  window_start: string;
  window_end: string;
  totals: {
    conversions: number;
    real_fbclid: number;
    placeholder_fbclid: number;
    null_fbclid: number;
    attribution_rate: number;
  };
  placeholder_examples: Record<string, number>;
  capi: {
    sent: number;
    pending: number;
    failed: number;
    success_rate: number;
    recent_errors: string[];
  };
  top_utm_campaigns: { campaign: string; count: number }[];
  severity: "ok" | "warning" | "critical";
  alerts: string[];
}

export async function getAttributionHealth(hours: number = 24): Promise<AttributionHealth> {
  return request(`/api/health/attribution?hours=${hours}`);
}

export async function emailAttributionHealth(force: boolean = false): Promise<{
  emailed: boolean;
  report: AttributionHealth;
}> {
  return request(`/api/health/attribution/email?force=${force}`, { method: "POST" });
}

export interface AnomalyItem {
  severity: "critical" | "warning" | "info";
  rule: string;
  entity_type: string;
  entity_id: string;
  entity_name: string;
  message: string;
}

export interface AnomalyReport {
  generated_at: string;
  account_id: string;
  window: {
    current: { since: string; until: string };
    previous: { since: string; until: string };
  };
  anomalies: AnomalyItem[];
  counts: { total: number; critical: number; warning: number; info: number };
}

export async function getAnomalies(
  accountId?: string,
  windowDays: number = 7,
): Promise<AnomalyReport> {
  const params = new URLSearchParams({ window_days: String(windowDays) });
  if (accountId) params.set("account_id", accountId);
  return request(`/api/anomalies?${params.toString()}`);
}

// ── Tokens (live validation + code audit) ────────────────────────────────────

export interface TokenStatus {
  service: string;
  field: string;
  used_for: string;
  source: string;
  masked_key: string;
  valid: boolean;
  error?: string;
  detail?: any;
  dataset_id?: string;
  location_id?: string;
  location_name?: string;
}

export interface TokenValidationReport {
  account_id: string | null;
  checked_at: string;
  services: TokenStatus[];
  summary: { valid: number; invalid: number; total: number };
}

export async function getTokenValidation(accountId?: string): Promise<TokenValidationReport> {
  const qs = accountId ? `?account_id=${encodeURIComponent(accountId)}` : "";
  return request(`/api/health/tokens${qs}`);
}

export interface TokenAuditHit {
  file: string;
  line: number;
  token: string;
  snippet: string;
  kind: "direct" | "presence_check" | "fallback" | "migration" | "by_design";
}

export interface TokenAuditReport {
  checked_at: string;
  repo_root: string;
  fields_searched: string[];
  counts: Record<string, number>;
  hits: TokenAuditHit[];
}

export async function getTokenAudit(): Promise<TokenAuditReport> {
  return request(`/api/health/token-audit`);
}

// ── Heat Map ─────────────────────────────────────────────────────────────────

export async function generateHeatmap(
  accountId?: string,
  days: number = 30,
): Promise<{
  account_id: string;
  days: number;
  since: string;
  until: string;
  generated_at: string;
  snapshot_id?: number | null;
  geographic_breakdown: any;
}> {
  const qs = new URLSearchParams();
  if (accountId) qs.set("account_id", accountId);
  qs.set("days", String(days));
  return request(`/api/heatmap/generate?${qs}`, { method: "POST" });
}

export interface HeatmapSnapshotSummary {
  id: number;
  account_id: string;
  account_name: string | null;
  generated_at: string | null;
  days_back: number;
  since: string | null;
  until: string | null;
  source: string;
  total_spend: number | null;
  total_ltv: number | null;
  ltv_roas: number | null;
  projected_revenue_gain: number | null;
  states_with_spend: number | null;
  states_with_paying: number | null;
}

export interface HeatmapSnapshotDetail extends HeatmapSnapshotSummary {
  geographic_breakdown: any;
}

export async function listHeatmapSnapshots(params?: {
  account_id?: string;
  limit?: number;
  offset?: number;
}): Promise<{
  total: number;
  limit: number;
  offset: number;
  snapshots: HeatmapSnapshotSummary[];
}> {
  const qs = new URLSearchParams();
  if (params?.account_id) qs.set("account_id", params.account_id);
  if (params?.limit) qs.set("limit", String(params.limit));
  if (params?.offset) qs.set("offset", String(params.offset));
  return request(`/api/heatmap/snapshots?${qs}`);
}

export async function getHeatmapSnapshot(id: number): Promise<HeatmapSnapshotDetail> {
  return request(`/api/heatmap/snapshots/${id}`);
}

export async function deleteHeatmapSnapshot(id: number): Promise<{ status: string; id: number }> {
  return request(`/api/heatmap/snapshots/${id}`, { method: "DELETE" });
}
