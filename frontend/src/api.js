const BASE = "/api";

async function req(path, opts = {}) {
  const res = await fetch(`${BASE}${path}`, { credentials: "same-origin", ...opts });
  if (res.status === 401 && !path.startsWith("/auth/login")) {
    window.dispatchEvent(new CustomEvent("crm:unauthorized"));
  }
  if (!res.ok) {
    let msg = `Request failed (${res.status})`;
    try {
      const err = await res.json();
      msg = err.detail || msg;
    } catch (_) {}
    throw new Error(msg);
  }
  return res.json();
}

export const fmtINR = (v) => {
  const n = Number(v || 0);
  if (n >= 1e7) return `₹${(n / 1e7).toFixed(2)} Cr`;
  if (n >= 1e5) return `₹${(n / 1e5).toFixed(2)} L`;
  return `₹${Math.round(n).toLocaleString("en-IN")}`;
};

export const fmtNum = (v) => Number(v || 0).toLocaleString("en-IN");

export const api = {
  me: () => req("/auth/me"),
  login: (username, password) =>
    req("/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, password }),
    }),
  logout: () => req("/auth/logout", { method: "POST" }),
  changePassword: (current_password, new_password) =>
    req("/auth/change-password", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ current_password, new_password }),
    }),
  listUsers: () => req("/auth/users"),
  upsertUser: (payload) =>
    req("/auth/users", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  updateUser: (username, payload) =>
    req(`/auth/users/${encodeURIComponent(username)}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  syncCloudSnapshot: () => req("/cloud/sync-snapshot", { method: "POST" }),
  clock: () => req("/clock"),
  campaigns: () => req("/campaigns"),
  createCampaign: (payload) =>
    req("/campaigns", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  updateCampaign: (id, payload) =>
    req(`/campaigns/${id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  deleteCampaign: (id) => req(`/campaigns/${id}`, { method: "DELETE" }),
  backupJsonUrl: () => "/api/backup/export-json",
  backupDbUrl: () => "/api/backup/export-db",
  restoreBackup: async (file) => {
    const fd = new FormData();
    fd.append("file", file);
    return req("/backup/restore", { method: "POST", body: fd });
  },
  dashboard: (campaignId) => req(`/dashboard/summary${campaignId ? `?campaign_id=${campaignId}` : ""}`),
  adaptiveInsights: (campaignId) => req(`/adaptive/insights${campaignId ? `?campaign_id=${campaignId}` : ""}`),
  searchVehicles: (q) => req(`/vehicles/search?q=${encodeURIComponent(q)}`),
  vehicleDetail: (vehKey, campaignId) =>
    req(`/vehicles/${encodeURIComponent(vehKey)}${campaignId ? `?campaign_id=${campaignId}` : ""}`),
  queue: (bucket, params = {}) => {
    const sp = new URLSearchParams(params);
    return req(`/queues/${encodeURIComponent(bucket)}?${sp.toString()}`);
  },
  predictableFS: (params = {}) => {
    const sp = new URLSearchParams(params);
    return req(`/predictable-fs?${sp.toString()}`);
  },
  pmVehicles: (params = {}) => {
    const sp = new URLSearchParams(params);
    return req(`/pm-vehicles?${sp.toString()}`);
  },
  consumablesForecast: (days = 15) => req(`/store/consumables-forecast?days_ahead=${days}`),
  vecvSrm: (params = {}) => {
    const sp = new URLSearchParams(params);
    return req(`/srm?${sp.toString()}`);
  },
  vecvSrmCsvUrl: (params = {}) => `/api/srm/export?${new URLSearchParams(params).toString()}`,
  bestROI: (params = {}) => {
    const sp = new URLSearchParams(params);
    return req(`/call-lists/best-roi?${sp.toString()}`);
  },
  bestROICsvUrl: (params = {}) => `/api/call-lists/best-roi/export?${new URLSearchParams(params).toString()}`,
  campaignOptimizer: (params = {}) => {
    const sp = new URLSearchParams(params);
    return req(`/call-lists/campaign-optimizer?${sp.toString()}`);
  },
  campaignOptimizerCsvUrl: (params = {}) => `/api/call-lists/campaign-optimizer/export?${new URLSearchParams(params).toString()}`,
  logDisposition: (payload) =>
    req("/dispositions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  listDispositions: () => req("/dispositions?limit=50"),
  creAudit: (params = {}) => {
    const sp = new URLSearchParams(params);
    return req(`/cre-audit?${sp.toString()}`);
  },
  creAuditCsvUrl: (params = {}) => `/api/cre-audit/export?${new URLSearchParams(params).toString()}`,
  blacklist: () => req("/blacklist"),
  addBlacklist: (payload) =>
    req("/blacklist", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  updateBlacklist: (phone, payload) =>
    req(`/blacklist/${encodeURIComponent(phone)}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  removeBlacklist: (phone) => req(`/blacklist/${encodeURIComponent(phone)}`, { method: "DELETE" }),
  refreshBlacklist: () => req("/blacklist/refresh", { method: "POST" }),
  dailyWhatsAppReport: (params = {}) => {
    const sp = new URLSearchParams(params);
    return req(`/reports/daily-whatsapp?${sp.toString()}`);
  },
  getOffers: (campaignId) => req(`/whatsapp/offers${campaignId ? `?campaign_id=${campaignId}` : ""}`),
  saveOffers: (payload) =>
    req("/whatsapp/offers", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  bulkWhatsappQueue: (params = {}) => {
    const sp = new URLSearchParams(params);
    return req(`/whatsapp/bulk-queue?${sp.toString()}`);
  },
  bulkWhatsappCsvUrl: (params = {}) => `/api/whatsapp/bulk-queue/export?${new URLSearchParams(params).toString()}`,
  logBulkWhatsapp: (payload) =>
    req("/whatsapp/bulk-log", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  whatsappExportUrl: (queueType, bucket = "ALL", lang = "en", campaignId = null) =>
    `/api/whatsapp/export/${queueType}?bucket=${encodeURIComponent(bucket)}&lang=${encodeURIComponent(lang)}${campaignId ? `&campaign_id=${campaignId}` : ""}`,
  entities: (search = "") => req(`/entities?search=${encodeURIComponent(search)}`),
  approveMerge: (candidateId) =>
    req("/entities/merge", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ candidate_id: candidateId }),
    }),
  rejectMerge: (candidateId) =>
    req("/entities/reject", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ candidate_id: candidateId }),
    }),
  uploadSource: async (fileType, file) => {
    const fd = new FormData();
    fd.append("file_type", fileType);
    fd.append("file", file);
    return req("/etl/upload", { method: "POST", body: fd });
  },
  rebuildEtl: () => req("/etl/rebuild", { method: "POST" }),
};
