import React, { useEffect, useState } from "react";
import { ShieldBan, RefreshCw, Trash2, Check, X } from "lucide-react";
import { api, fmtINR, fmtNum } from "../api";

export default function BlacklistEntitiesPage({ onRefreshAll, refreshTick }) {
  const [blItems, setBlItems] = useState([]);
  const [phone, setPhone] = useState("");
  const [reason, setReason] = useState("Workshop Staff / Mechanic Number");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");

  const [entSearch, setEntSearch] = useState("");
  const [entities, setEntities] = useState({ fleets: [], merge_candidates: [] });

  async function loadAll() {
    const [bl, ent] = await Promise.all([api.blacklist(), api.entities(entSearch)]);
    setBlItems(bl.items || []);
    setEntities(ent);
  }

  useEffect(() => {
    loadAll();
  }, [refreshTick, entSearch]);

  async function handleAdd(e) {
    e.preventDefault();
    if (!phone.trim()) return;
    setBusy(true);
    setMsg("");
    try {
      const res = await api.addBlacklist({ phone, reason, added_by: "Management" });
      setPhone("");
      setMsg(`Blacklisted +${res.phone_e164} & refreshed ${res.refresh?.refreshed_vehicles} vehicles.`);
      await loadAll();
      onRefreshAll();
    } catch (err) {
      setMsg(`Error: ${err.message}`);
    } finally {
      setBusy(false);
    }
  }

  async function handleAction(ph, status) {
    setBusy(true);
    const res = await api.updateBlacklist(ph, { status });
    setMsg(`Updated +${ph} to ${status} & refreshed ${res.refresh?.refreshed_vehicles} vehicles.`);
    await loadAll();
    onRefreshAll();
    setBusy(false);
  }

  async function handleDelete(ph) {
    setBusy(true);
    await api.removeBlacklist(ph);
    setMsg(`Removed +${ph} from blacklist & restored fallback contact.`);
    await loadAll();
    onRefreshAll();
    setBusy(false);
  }

  async function handleForceRefresh() {
    setBusy(true);
    const res = await api.refreshBlacklist();
    setMsg(`Refreshed all CRM lists (${res.refreshed_vehicles} vehicles, ${res.active_blacklist_count} active blocked numbers).`);
    await loadAll();
    onRefreshAll();
    setBusy(false);
  }

  return (
    <div className="space-y-6">
      {/* Blacklist Manager */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-sm p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-base font-bold text-slate-900 flex items-center gap-2">
              <ShieldBan className="w-5 h-5 text-rose-600" /> In-App Phone Blacklist & Instant List Refresh
            </h3>
            <p className="text-xs text-slate-500">
              Block workshop staff, mechanics, or DND numbers — immediately strips them from all CRM queues, ROI lists, and WhatsApp CSV exports.
            </p>
          </div>
          <button
            onClick={handleForceRefresh}
            disabled={busy}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-slate-800 text-white text-xs font-semibold hover:bg-slate-900 disabled:opacity-50"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${busy ? "animate-spin" : ""}`} />
            Refresh All Lists Now
          </button>
        </div>

        <form onSubmit={handleAdd} className="flex flex-wrap gap-2.5">
          <input
            type="text"
            placeholder="10-digit or 91XXXXXXXXXX mobile..."
            value={phone}
            onChange={(e) => setPhone(e.target.value)}
            className="w-60 rounded-lg border border-slate-300 px-3 py-2 text-xs font-mono"
          />
          <input
            type="text"
            placeholder="Reason (e.g. Service Advisor, Mechanic, DND)"
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            className="flex-1 min-w-[220px] rounded-lg border border-slate-300 px-3 py-2 text-xs"
          />
          <button
            type="submit"
            disabled={busy || !phone.trim()}
            className="px-4 py-2 rounded-lg bg-rose-600 text-white text-xs font-semibold hover:bg-rose-700 disabled:opacity-50"
          >
            Blacklist & Refresh List
          </button>
        </form>

        {msg && <div className="p-2.5 rounded-lg bg-emerald-50 text-emerald-800 text-xs font-medium">{msg}</div>}

        <div className="border border-slate-200 rounded-lg overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-50 text-slate-600 border-b border-slate-200">
              <tr>
                <th className="px-3 py-2">Phone (E.164)</th>
                <th className="px-3 py-2">Status</th>
                <th className="px-3 py-2">Reason</th>
                <th className="px-3 py-2 text-right">Vehicles Linked</th>
                <th className="px-3 py-2 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {blItems.map((b) => (
                <tr key={b.phone_e164}>
                  <td className="px-3 py-2 font-mono font-semibold text-slate-900">+{b.phone_e164}</td>
                  <td className="px-3 py-2">
                    <span
                      className={`px-2 py-0.5 rounded-full text-[11px] font-semibold ${
                        b.status === "active"
                          ? "bg-rose-100 text-rose-800"
                          : b.status === "suggested"
                          ? "bg-amber-100 text-amber-800"
                          : "bg-slate-100 text-slate-600"
                      }`}
                    >
                      {b.status === "active" ? "Blocked" : b.status === "suggested" ? "Pending Staff Review" : "Dismissed"}
                    </span>
                  </td>
                  <td className="px-3 py-2 text-slate-700">{b.reason}</td>
                  <td className="px-3 py-2 text-right font-mono">{b.impacted_vehicles}</td>
                  <td className="px-3 py-2 text-right space-x-1.5">
                    {b.status !== "active" && (
                      <button
                        onClick={() => handleAction(b.phone_e164, "active")}
                        className="px-2 py-1 rounded bg-rose-600 text-white hover:bg-rose-700 text-[11px] font-semibold"
                      >
                        Confirm Block
                      </button>
                    )}
                    {b.status === "suggested" && (
                      <button
                        onClick={() => handleAction(b.phone_e164, "dismissed")}
                        className="px-2 py-1 rounded bg-slate-200 text-slate-700 hover:bg-slate-300 text-[11px]"
                      >
                        Keep Active
                      </button>
                    )}
                    <button
                      onClick={() => handleDelete(b.phone_e164)}
                      className="inline-flex items-center gap-1 px-2 py-1 rounded border border-slate-200 text-slate-600 hover:bg-slate-50 text-[11px]"
                    >
                      <Trash2 className="w-3 h-3" /> Unblock
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Borderline Fleet Entity Merge Review */}
      {entities.merge_candidates?.length > 0 && (
        <div className="bg-white rounded-xl border border-slate-200 shadow-sm p-5 space-y-3">
          <h3 className="text-sm font-bold text-slate-900">
            SAP Fleet Entity Resolution — Borderline Merge Review ({entities.merge_candidates.length} pending)
          </h3>
          <div className="divide-y divide-slate-100 border border-slate-200 rounded-lg">
            {entities.merge_candidates.slice(0, 10).map((mc) => (
              <div key={mc.id} className="p-3 flex flex-wrap items-center justify-between gap-2 text-xs">
                <div>
                  <span className="font-semibold text-slate-900">{mc.name_a}</span>
                  <span className="mx-2 text-slate-400">↔</span>
                  <span className="font-semibold text-slate-900">{mc.name_b}</span>
                  <span className="ml-2 px-1.5 py-0.5 rounded bg-indigo-50 text-indigo-700 font-mono">
                    {Math.round(mc.similarity * 100)}% match
                  </span>
                </div>
                <div className="flex gap-1.5">
                  <button
                    onClick={async () => {
                      await api.approveMerge(mc.id);
                      loadAll();
                      onRefreshAll();
                    }}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-emerald-600 text-white font-semibold hover:bg-emerald-700"
                  >
                    <Check className="w-3 h-3" /> Merge
                  </button>
                  <button
                    onClick={async () => {
                      await api.rejectMerge(mc.id);
                      loadAll();
                    }}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-slate-200 text-slate-700 hover:bg-slate-300"
                  >
                    <X className="w-3 h-3" /> Keep Separate
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Canonicalized Fleet Accounts */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-sm p-5 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h3 className="text-sm font-bold text-slate-900">Canonicalized Fleet Accounts (Top by 6080 LTV)</h3>
          <input
            type="text"
            placeholder="Filter fleets..."
            value={entSearch}
            onChange={(e) => setEntSearch(e.target.value)}
            className="w-64 rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
          />
        </div>
        <div className="overflow-x-auto border border-slate-200 rounded-lg">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-50 text-slate-600 border-b border-slate-200">
              <tr>
                <th className="px-3 py-2">Fleet Account</th>
                <th className="px-3 py-2">SAP Codes Merged</th>
                <th className="px-3 py-2 text-right">Trucks</th>
                <th className="px-3 py-2 text-right">6080 LTV</th>
                <th className="px-3 py-2 text-right">6m OTC Parts</th>
                <th className="px-3 py-2 text-right">6081 Contai</th>
                <th className="px-3 py-2 text-right">Health</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {(entities.fleets || []).slice(0, 50).map((f) => (
                <tr key={f.canonical_customer_id}>
                  <td className="px-3 py-2 font-semibold text-slate-900 max-w-[260px] truncate">{f.display_name}</td>
                  <td className="px-3 py-2 text-slate-500 font-mono max-w-[160px] truncate">{f.sap_codes || "—"}</td>
                  <td className="px-3 py-2 text-right font-semibold">{fmtNum(f.vehicle_count)} ({f.active_6080_vehicles} 6080)</td>
                  <td className="px-3 py-2 text-right font-semibold text-slate-900">{fmtINR(f.ltv_6080_inr)}</td>
                  <td className="px-3 py-2 text-right text-amber-700">{fmtINR(f.otc_parts_6m_inr)}</td>
                  <td className="px-3 py-2 text-right text-rose-700">{fmtINR(f.contai_6081_inr)}</td>
                  <td className="px-3 py-2 text-right font-bold">{f.fleet_health_score}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
