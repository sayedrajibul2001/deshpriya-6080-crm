import React, { useEffect, useRef, useState } from "react";
import { Download } from "lucide-react";
import { api, fmtINR, fmtNum } from "../api";
import { BucketBadge, CallStatusBadge, PhoneActionCell } from "../components/Badges";

function getIstToday() {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date());
}

function loadRoiPrefs(campId) {
  try {
    const raw = localStorage.getItem(`crm_roi_prefs_${campId || "default"}`);
    return raw ? JSON.parse(raw) : {};
  } catch (_) {
    return {};
  }
}

function saveRoiPrefs(campId, prefs) {
  try {
    localStorage.setItem(`crm_roi_prefs_${campId || "default"}`, JSON.stringify(prefs));
  } catch (_) {}
}

export default function BestROIPage({ onSelectVehicle, onBlacklist, refreshTick, activeCampaign }) {
  const initPrefs = loadRoiPrefs(activeCampaign?.id);
  const [startDate, setStartDate] = useState(initPrefs.startDate || activeCampaign?.start_date || getIstToday());
  const [endDate, setEndDate] = useState(initPrefs.endDate || activeCampaign?.end_date || getIstToday());
  const [buckets, setBuckets] = useState(initPrefs.buckets || "ALL");
  const [limit, setLimit] = useState(initPrefs.limit || 50);
  const [excludeDays, setExcludeDays] = useState(initPrefs.excludeDays ?? 7);
  const [bundleByOwner, setBundleByOwner] = useState(initPrefs.bundleByOwner ?? true);
  const [data, setData] = useState({ items: [] });
  const [loading, setLoading] = useState(true);
  const lastCampIdRef = useRef(activeCampaign?.id);

  useEffect(() => {
    if (!activeCampaign?.id || activeCampaign.id === lastCampIdRef.current) return;
    lastCampIdRef.current = activeCampaign.id;
    const p = loadRoiPrefs(activeCampaign.id);
    setStartDate(p.startDate || activeCampaign.start_date || getIstToday());
    setEndDate(p.endDate || activeCampaign.end_date || getIstToday());
    setBuckets(p.buckets || "ALL");
    setLimit(p.limit || 50);
    setExcludeDays(p.excludeDays ?? 7);
    setBundleByOwner(p.bundleByOwner ?? true);
  }, [activeCampaign?.id]);

  useEffect(() => {
    saveRoiPrefs(activeCampaign?.id, { startDate, endDate, buckets, limit, excludeDays, bundleByOwner });
  }, [activeCampaign?.id, startDate, endDate, buckets, limit, excludeDays, bundleByOwner]);

  useEffect(() => {
    setLoading(true);
    api
      .bestROI({
        ...(startDate ? { start_date: startDate } : {}),
        ...(endDate ? { end_date: endDate } : {}),
        buckets,
        exclude_called_days: excludeDays,
        limit,
        bundle_by_owner: bundleByOwner,
        ...(activeCampaign?.id ? { campaign_id: activeCampaign.id } : {}),
      })
      .then(setData)
      .finally(() => setLoading(false));
  }, [startDate, endDate, buckets, limit, excludeDays, bundleByOwner, refreshTick, activeCampaign?.id]);

  const exportUrl = api.bestROICsvUrl({
    ...(startDate ? { start_date: startDate } : {}),
    ...(endDate ? { end_date: endDate } : {}),
    buckets,
    exclude_called_days: excludeDays,
    limit,
    bundle_by_owner: bundleByOwner,
    ...(activeCampaign?.id ? { campaign_id: activeCampaign.id } : {}),
  });

  return (
    <div className="space-y-4">
      <div className="bg-white p-4 rounded-xl border border-slate-200 flex flex-wrap items-end gap-3 justify-between">
        <div className="flex flex-wrap items-end gap-3">
          <div>
            <label className="block text-[11px] font-semibold text-slate-600 mb-1">Start Date</label>
            <input
              type="date"
              value={startDate}
              onChange={(e) => {
                const v = e.target.value;
                setStartDate(v);
                if (v && endDate && v > endDate) setEndDate(v);
              }}
              className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs"
            />
          </div>
          <div>
            <label className="block text-[11px] font-semibold text-slate-600 mb-1">End Date</label>
            <input
              type="date"
              value={endDate}
              min={startDate}
              onChange={(e) => {
                const v = e.target.value;
                setEndDate(v);
                if (v && startDate && v < startDate) setStartDate(v);
              }}
              className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs"
            />
          </div>
          <div>
            <label className="block text-[11px] font-semibold text-slate-600 mb-1">Bucket Focus</label>
            <select value={buckets} onChange={(e) => setBuckets(e.target.value)} className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs">
              <option value="ALL">All Priority (P1–P5)</option>
              <option value="P1,P2,P3">Retention + Parts (P1–P3)</option>
              <option value="P1">P1 Only (Ghosts & 6081)</option>
              <option value="P2">P2 Only (Parts Leakage)</option>
              <option value="P3">P3 Only (PM / Major)</option>
              <option value="P4,P5">FS + 25km Conquest (P4–P5)</option>
            </select>
          </div>
          <div>
            <label className="block text-[11px] font-semibold text-slate-600 mb-1">Top Calls</label>
            <select value={limit} onChange={(e) => setLimit(Number(e.target.value))} className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs">
              <option value={20}>Top 20</option>
              <option value={50}>Top 50</option>
              <option value={100}>Top 100</option>
              <option value={200}>Top 200</option>
            </select>
          </div>
          <div>
            <label className="block text-[11px] font-semibold text-slate-600 mb-1">Skip Called Within</label>
            <select value={excludeDays} onChange={(e) => setExcludeDays(Number(e.target.value))} className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs">
              <option value={7}>7 days</option>
              <option value={14}>14 days</option>
              <option value={0}>Include all</option>
            </select>
          </div>
          <label className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border border-slate-200 text-xs font-medium cursor-pointer">
            <input type="checkbox" checked={bundleByOwner} onChange={(e) => setBundleByOwner(e.target.checked)} />
            1-Call-Per-Owner Fleet Bundling
          </label>
        </div>

        <a
          href={exportUrl}
          className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-indigo-600 text-white text-xs font-semibold hover:bg-indigo-700"
        >
          <Download className="w-3.5 h-3.5" /> Export ROI CSV
        </a>
      </div>

      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
        <div className="bg-white p-3.5 rounded-xl border border-slate-200">
          <div className="text-xs text-slate-500">Eligible in Date Window</div>
          <div className="text-xl font-bold text-slate-900">{fmtNum(data.total_eligible)}</div>
        </div>
        <div className="bg-emerald-50 p-3.5 rounded-xl border border-emerald-200">
          <div className="text-xs text-emerald-700 font-medium">Expected Net ROI (Top {data.returned || 0})</div>
          <div className="text-xl font-bold text-emerald-900">{fmtINR(data.total_expected_roi_inr)}</div>
        </div>
        <div className="bg-indigo-50 p-3.5 rounded-xl border border-indigo-200">
          <div className="text-xs text-indigo-700 font-medium">Gross Est. Ticket Pool</div>
          <div className="text-xl font-bold text-indigo-900">{fmtINR(data.total_est_ticket_inr)}</div>
        </div>
        <div className="bg-white p-3.5 rounded-xl border border-slate-200">
          <div className="text-xs text-slate-500">Avg Conversion Prob</div>
          <div className="text-xl font-bold text-slate-900">{Math.round((data.avg_conversion_prob || 0) * 100)}%</div>
        </div>
      </div>

      <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead className="bg-slate-50 text-slate-600 border-b border-slate-200">
            <tr>
              <th className="px-3 py-2.5">#</th>
              <th className="px-3 py-2.5">Bucket</th>
              <th className="px-3 py-2.5">Vehicle / Model</th>
              <th className="px-3 py-2.5">Customer</th>
              <th className="px-3 py-2.5">Contact</th>
              <th className="px-3 py-2.5">ROI Trigger</th>
              <th className="px-3 py-2.5 text-right">Conv Prob</th>
              <th className="px-3 py-2.5 text-right">Est Ticket</th>
              <th className="px-3 py-2.5 text-right">Expected ROI ₹</th>
              <th className="px-3 py-2.5">Call Status</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {loading ? (
              <tr><td colSpan={10} className="p-6 text-center text-slate-500">Computing Best ROI list...</td></tr>
            ) : data.items.map((v, idx) => (
              <tr key={v.veh_key} onClick={() => onSelectVehicle(v.veh_key)} className="hover:bg-indigo-50/40 cursor-pointer">
                <td className="px-3 py-2.5 text-slate-400 font-mono">{idx + 1}</td>
                <td className="px-3 py-2.5"><BucketBadge bucket={v.priority_bucket} /></td>
                <td className="px-3 py-2.5">
                  <div className="font-semibold text-slate-900 flex items-center gap-1.5">
                    <span>{v.reg_no || v.chassis_no}</span>
                    {v.fleet_bundle_count > 1 && (
                      <span className="px-1.5 py-0.5 rounded bg-indigo-100 text-indigo-800 text-[10px] font-bold" title={v.fleet_bundle_regs}>
                        +{v.fleet_bundle_count - 1} Fleet
                      </span>
                    )}
                  </div>
                  <div className="text-[11px] text-slate-500">
                    {v.fleet_bundle_count > 1 ? v.fleet_bundle_regs : v.model}
                  </div>
                </td>
                <td className="px-3 py-2.5 max-w-[180px] truncate font-medium text-slate-800">{v.customer_name}</td>
                <td className="px-3 py-2.5">
                  <PhoneActionCell phone={v.target_phone} role={v.target_role === "OWNER" ? "OWN" : "DRV"} onBlacklist={onBlacklist} />
                </td>
                <td className="px-3 py-2.5 max-w-[230px] truncate text-slate-700">{v.roi_trigger}</td>
                <td className="px-3 py-2.5 text-right font-semibold text-slate-700">{Math.round(v.conversion_prob * 100)}%</td>
                <td className="px-3 py-2.5 text-right text-slate-600">{fmtINR(v.fleet_bundle_est_inr || v.est_ticket_inr)}</td>
                <td className="px-3 py-2.5 text-right font-bold text-emerald-700">{fmtINR(v.fleet_bundle_roi_inr || v.expected_roi_inr)}</td>
                <td className="px-3 py-2.5"><CallStatusBadge vehicle={v} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
