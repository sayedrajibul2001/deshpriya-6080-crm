import React, { useEffect, useState } from "react";
import { Sparkles } from "lucide-react";
import { api, fmtNum } from "../api";
import { CallStatusBadge, PhoneActionCell } from "../components/Badges";

export default function NextFSPage({ onSelectVehicle, onBlacklist, refreshTick, activeCampaign }) {
  const [startDate, setStartDate] = useState("");
  const [endDate, setEndDate] = useState("2027-01-31");
  const [stage, setStage] = useState("ALL");
  const [region, setRegion] = useState("all");
  const [dealerFilter, setDealerFilter] = useState("all");
  const [search, setSearch] = useState("");
  const [data, setData] = useState({ summary: {}, items: [] });
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    setLoading(true);
    api
      .predictableFS({
        ...(startDate ? { start_date: startDate } : {}),
        ...(endDate ? { end_date: endDate } : {}),
        stage,
        region,
        dealer_filter: dealerFilter,
        search,
        limit: 200,
        ...(activeCampaign?.id ? { campaign_id: activeCampaign.id } : {}),
      })
      .then(setData)
      .finally(() => setLoading(false));
  }, [startDate, endDate, stage, region, dealerFilter, search, refreshTick, activeCampaign?.id]);

  const s = data.summary || {};

  return (
    <div className="space-y-5">
      <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
        <div className="bg-white p-3.5 rounded-xl border border-slate-200">
          <div className="text-xs text-slate-500">Total FS Pipeline</div>
          <div className="text-xl font-bold text-slate-900">{fmtNum(s.total_pool)}</div>
          <div className="text-[11px] text-slate-500">
            FS1: {s.by_stage?.["FS-1"] || 0} • FS2: {s.by_stage?.["FS-2"] || 0} • FS3: {s.by_stage?.["FS-3"] || 0}
          </div>
        </div>
        <div className="bg-rose-50 p-3.5 rounded-xl border border-rose-200">
          <div className="text-xs text-rose-700 font-medium">Ready Now / ≤7 Days</div>
          <div className="text-xl font-bold text-rose-900">{fmtNum(s.ready_now_or_7d)}</div>
        </div>
        <div className="bg-amber-50 p-3.5 rounded-xl border border-amber-200">
          <div className="text-xs text-amber-700 font-medium">Due in ≤15 Days</div>
          <div className="text-xl font-bold text-amber-900">{fmtNum(s.due_15d)}</div>
        </div>
        <div className="bg-emerald-50 p-3.5 rounded-xl border border-emerald-200">
          <div className="text-xs text-emerald-700 font-medium">Local Medinipur RTO</div>
          <div className="text-xl font-bold text-emerald-900">{fmtNum(s.local_medinipur)}</div>
        </div>
        <div className="bg-indigo-50 p-3.5 rounded-xl border border-indigo-200">
          <div className="text-xs text-indigo-700 font-medium">Non-6080 Capture Target</div>
          <div className="text-xl font-bold text-indigo-900">{fmtNum(s.non_6080_conquest)}</div>
        </div>
      </div>

      <div className="bg-white p-3.5 rounded-xl border border-slate-200 flex flex-wrap items-end gap-3">
        <div>
          <label className="block text-[11px] font-semibold text-slate-600 mb-1">Predicted FS From</label>
          <input type="date" value={startDate} onChange={(e) => setStartDate(e.target.value)} className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs" />
        </div>
        <div>
          <label className="block text-[11px] font-semibold text-slate-600 mb-1">Predicted FS To</label>
          <input type="date" value={endDate} onChange={(e) => setEndDate(e.target.value)} className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs" />
        </div>
        <div>
          <label className="block text-[11px] font-semibold text-slate-600 mb-1">Coupon Stage</label>
          <select value={stage} onChange={(e) => setStage(e.target.value)} className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs">
            <option value="ALL">All Stages</option>
            <option value="FS-1">FS-1</option>
            <option value="FS-2">FS-2</option>
            <option value="FS-3">FS-3</option>
          </select>
        </div>
        <div>
          <label className="block text-[11px] font-semibold text-slate-600 mb-1">Region</label>
          <select value={region} onChange={(e) => setRegion(e.target.value)} className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs">
            <option value="all">All Regions</option>
            <option value="local">Local Medinipur (WB29/31/33)</option>
            <option value="corridor">25km Corridor Active</option>
          </select>
        </div>
        <div>
          <label className="block text-[11px] font-semibold text-slate-600 mb-1">Dealer History</label>
          <select value={dealerFilter} onChange={(e) => setDealerFilter(e.target.value)} className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs">
            <option value="all">All Vehicles</option>
            <option value="non_6080">Non-6080 (Capture Before Competitor)</option>
            <option value="6080">Existing 6080 Customers</option>
          </select>
        </div>
        <input
          type="text"
          placeholder="Search chassis/reg/owner..."
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          className="flex-1 min-w-[180px] rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
        />
      </div>

      <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead className="bg-slate-50 text-slate-600 border-b border-slate-200">
            <tr>
              <th className="px-3 py-2.5">Next Stage</th>
              <th className="px-3 py-2.5">Predicted Due Date</th>
              <th className="px-3 py-2.5">Vehicle / Model</th>
              <th className="px-3 py-2.5">Customer & Last Dealer</th>
              <th className="px-3 py-2.5">Contact</th>
              <th className="px-3 py-2.5 text-right">Proj Odo / Target</th>
              <th className="px-3 py-2.5 text-right">25km Days</th>
              <th className="px-3 py-2.5">Call Status</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {loading ? (
              <tr><td colSpan={8} className="p-6 text-center text-slate-500">Predicting Free Service milestones...</td></tr>
            ) : data.items.length === 0 ? (
              <tr><td colSpan={8} className="p-6 text-center text-slate-500">No Free Service vehicles in selected filter.</td></tr>
            ) : (
              data.items.map((v) => (
                <tr key={v.veh_key} onClick={() => onSelectVehicle(v.veh_key)} className="hover:bg-indigo-50/40 cursor-pointer">
                  <td className="px-3 py-2.5">
                    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-800 font-semibold">
                      <Sparkles className="w-3 h-3" /> {v.next_fs_stage}
                    </span>
                    <div className="text-[10px] text-slate-400 mt-0.5">{v.fs_source}</div>
                  </td>
                  <td className="px-3 py-2.5">
                    <div className="font-semibold text-slate-900">{v.predicted_next_fs_dt}</div>
                    <span className={`text-[10px] font-semibold ${v.days_to_fs <= 0 ? "text-rose-600" : v.days_to_fs <= 15 ? "text-amber-600" : "text-slate-500"}`}>
                      {v.fs_urgency} ({v.days_to_fs}d)
                    </span>
                  </td>
                  <td className="px-3 py-2.5">
                    <div className="font-semibold text-slate-900">{v.reg_no || v.chassis_no}</div>
                    <div className="text-[11px] text-slate-500">{v.model} • {v.obd_stage}</div>
                  </td>
                  <td className="px-3 py-2.5 max-w-[230px]">
                    <div className="font-medium text-slate-800 truncate">{v.customer_name}</div>
                    <div className="text-[11px] text-slate-500 truncate">{v.fs_last_dealer || (v.is_6080_vehicle ? "Deshpriya 6080" : "New Conquest")}</div>
                  </td>
                  <td className="px-3 py-2.5">
                    <PhoneActionCell phone={v.owner_phone || v.driver_phone} role={v.owner_phone ? "OWN" : "DRV"} onBlacklist={onBlacklist} />
                  </td>
                  <td className="px-3 py-2.5 text-right whitespace-nowrap">
                    <div className="font-mono font-semibold">{fmtNum(v.projected_odo)} / {fmtNum(v.next_fs_target_km)} km</div>
                    <div className="text-[11px] text-slate-500">{fmtNum(v.km_remaining)} km left ({v.km_per_day}/d)</div>
                  </td>
                  <td className="px-3 py-2.5 text-right font-semibold text-slate-800">
                    {v.days_25km_1y}d
                  </td>
                  <td className="px-3 py-2.5">
                    <CallStatusBadge vehicle={v} />
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
