import React, { useEffect, useState } from "react";
import { Download, Target } from "lucide-react";
import { api, fmtINR, fmtNum } from "../api";
import { BucketBadge, CallStatusBadge, PhoneActionCell } from "../components/Badges";

export default function CampaignOptimizerPage({ onSelectVehicle, onBlacklist, refreshTick, activeCampaign }) {
  const [startDate, setStartDate] = useState(activeCampaign?.start_date || new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date()));
  const [endDate, setEndDate] = useState(activeCampaign?.end_date || "2026-12-25");
  const [dailyCap, setDailyCap] = useState(activeCampaign?.daily_cap || 20);
  const [focus, setFocus] = useState(activeCampaign?.focus || "balanced");
  const [includeSundays, setIncludeSundays] = useState(true);
  const [bundleByOwner, setBundleByOwner] = useState(true);
  const [selectedDay, setSelectedDay] = useState(1);
  const [data, setData] = useState({ schedule: [], items: [] });
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!activeCampaign) return;
    if (activeCampaign.start_date) setStartDate(activeCampaign.start_date);
    if (activeCampaign.end_date) setEndDate(activeCampaign.end_date);
    if (activeCampaign.daily_cap) setDailyCap(activeCampaign.daily_cap);
    if (activeCampaign.focus) setFocus(activeCampaign.focus);
  }, [activeCampaign?.id, activeCampaign?.start_date, activeCampaign?.end_date, activeCampaign?.daily_cap, activeCampaign?.focus]);

  useEffect(() => {
    setLoading(true);
    api
      .campaignOptimizer({
        ...(startDate ? { start_date: startDate } : {}),
        ...(endDate ? { end_date: endDate } : {}),
        daily_cap: dailyCap,
        focus,
        include_sundays: includeSundays,
        bundle_by_owner: bundleByOwner,
        ...(activeCampaign?.id ? { campaign_id: activeCampaign.id } : {}),
      })
      .then((res) => {
        setData(res);
        setSelectedDay(1);
      })
      .finally(() => setLoading(false));
  }, [startDate, endDate, dailyCap, focus, includeSundays, bundleByOwner, refreshTick, activeCampaign?.id]);

  const activeDayObj = (data.schedule || []).find((d) => d.day_num === selectedDay) || data.schedule?.[0];
  const csvUrl = api.campaignOptimizerCsvUrl({
    ...(startDate ? { start_date: startDate } : {}),
    ...(endDate ? { end_date: endDate } : {}),
    daily_cap: dailyCap,
    focus,
    include_sundays: includeSundays,
    bundle_by_owner: bundleByOwner,
    ...(activeCampaign?.id ? { campaign_id: activeCampaign.id } : {}),
  });

  return (
    <div className="space-y-5">
      <div className="bg-white p-4 rounded-xl border border-slate-200 flex flex-wrap items-end justify-between gap-3">
        <div className="flex flex-wrap items-end gap-3">
          <div>
            <label className="block text-[11px] font-semibold text-slate-600 mb-1">Campaign Start Date</label>
            <input type="date" value={startDate} onChange={(e) => setStartDate(e.target.value)} className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs" />
          </div>
          <div>
            <label className="block text-[11px] font-semibold text-slate-600 mb-1">Target Cutoff Date (e.g. Dec 25)</label>
            <input type="date" value={endDate} onChange={(e) => setEndDate(e.target.value)} className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs" />
          </div>
          <div>
            <label className="block text-[11px] font-semibold text-slate-600 mb-1">Daily CRE Call Cap</label>
            <input
              type="number"
              min={5}
              max={100}
              value={dailyCap}
              onChange={(e) => setDailyCap(Math.max(5, Math.min(100, Number(e.target.value) || 20)))}
              className="w-24 rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs"
            />
          </div>
          <div>
            <label className="block text-[11px] font-semibold text-slate-600 mb-1">Campaign Focus</label>
            <select value={focus} onChange={(e) => setFocus(e.target.value)} className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs">
              <option value="balanced">Max Conversions (All Priority)</option>
              <option value="retention">Retention + Parts Only (P1–P3)</option>
              <option value="pm_major">PM Due & Major Overhaul</option>
              <option value="fs_conquest">Free Service + 25km Conquest (P4–P5)</option>
            </select>
          </div>
          <label className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border border-slate-200 text-xs cursor-pointer">
            <input type="checkbox" checked={includeSundays} onChange={(e) => setIncludeSundays(e.target.checked)} />
            Include Sundays
          </label>
          <label className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border border-indigo-200 bg-indigo-50/50 text-indigo-900 text-xs font-medium cursor-pointer">
            <input type="checkbox" checked={bundleByOwner} onChange={(e) => setBundleByOwner(e.target.checked)} />
            1-Call-Per-Owner Bundling
          </label>
        </div>

        <a
          href={csvUrl}
          className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-indigo-600 text-white text-xs font-semibold hover:bg-indigo-700"
        >
          <Download className="w-3.5 h-3.5" /> Export Full Campaign Plan CSV
        </a>
      </div>

      {/* Campaign Summary KPIs */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
        <div className="bg-white p-3.5 rounded-xl border border-slate-200">
          <div className="text-xs text-slate-500">Campaign Slots ({data.num_days || 0} days × {dailyCap}/d)</div>
          <div className="text-xl font-bold text-slate-900">{fmtNum(data.total_calls)} calls</div>
          {data.bundled_vehicles_covered > data.total_calls && (
            <div className="text-[11px] text-indigo-700 font-medium">Covers {fmtNum(data.bundled_vehicles_covered)} trucks via fleet bundling</div>
          )}
        </div>
        <div className="bg-emerald-50 p-3.5 rounded-xl border border-emerald-200">
          <div className="text-xs text-emerald-700 font-medium">Expected Conversions by {endDate}</div>
          <div className="text-xl font-bold text-emerald-900">{data.expected_conversions || 0} trucks</div>
          <div className="text-[11px] text-emerald-700">Avg {Math.round((data.avg_conversion_prob || 0) * 100)}% hit rate</div>
        </div>
        <div className="bg-indigo-50 p-3.5 rounded-xl border border-indigo-200">
          <div className="text-xs text-indigo-700 font-medium">Expected Campaign Revenue</div>
          <div className="text-xl font-bold text-indigo-900">{fmtINR(data.expected_revenue_inr)}</div>
        </div>
        <div className="bg-white p-3.5 rounded-xl border border-slate-200">
          <div className="text-xs text-slate-500">Bucket Mix</div>
          <div className="text-xs font-semibold text-slate-800 mt-1 flex flex-wrap gap-1.5">
            {Object.entries(data.breakdown_by_bucket || {}).map(([k, v]) => (
              <span key={k} className="px-1.5 py-0.5 rounded bg-slate-100">{k}: {v}</span>
            ))}
          </div>
        </div>
      </div>

      {/* Day-by-Day Tabs */}
      <div className="flex flex-wrap gap-2">
        {(data.schedule || []).map((d) => (
          <button
            key={d.day_num}
            onClick={() => setSelectedDay(d.day_num)}
            className={`px-3 py-2 rounded-lg border text-left text-xs transition ${
              selectedDay === d.day_num
                ? "bg-indigo-600 text-white border-indigo-600 shadow-sm"
                : "bg-white text-slate-700 border-slate-200 hover:bg-slate-50"
            }`}
          >
            <div className="font-bold">Day {d.day_num} ({d.call_date})</div>
            <div className={`text-[11px] ${selectedDay === d.day_num ? "text-indigo-100" : "text-slate-500"}`}>
              {d.call_count} calls • ~{d.expected_conversions} conv • {fmtINR(d.expected_revenue_inr)}
            </div>
          </button>
        ))}
      </div>

      {/* Active Day Call Sheet */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-x-auto">
        <div className="px-4 py-3 border-b border-slate-200 flex items-center justify-between">
          <div className="flex items-center gap-2 text-sm font-semibold text-slate-800">
            <Target className="w-4 h-4 text-indigo-600" />
            Day {activeDayObj?.day_num} Call Sheet — {activeDayObj?.call_date}
          </div>
          <span className="text-xs text-slate-500">Highest-probability trucks scheduled on Day 1 for maximum lead time before {endDate}</span>
        </div>
        <table className="w-full text-left text-xs">
          <thead className="bg-slate-50 text-slate-600 border-b border-slate-200">
            <tr>
              <th className="px-3 py-2.5">Rank</th>
              <th className="px-3 py-2.5">Bucket</th>
              <th className="px-3 py-2.5">Vehicle</th>
              <th className="px-3 py-2.5">Customer</th>
              <th className="px-3 py-2.5">Contact</th>
              <th className="px-3 py-2.5">Why High Conversion</th>
              <th className="px-3 py-2.5 text-right">Conv Prob</th>
              <th className="px-3 py-2.5 text-right">Expected ₹</th>
              <th className="px-3 py-2.5">Call Status</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {loading ? (
              <tr><td colSpan={9} className="p-6 text-center text-slate-500">Optimizing campaign schedule...</td></tr>
            ) : (activeDayObj?.items || []).map((v) => (
              <tr key={v.veh_key} onClick={() => onSelectVehicle(v.veh_key)} className="hover:bg-indigo-50/40 cursor-pointer">
                <td className="px-3 py-2.5 font-mono text-slate-500">#{v.day_rank}</td>
                <td className="px-3 py-2.5"><BucketBadge bucket={v.priority_bucket} /></td>
                <td className="px-3 py-2.5">
                  <div className="font-semibold text-slate-900 flex items-center gap-1.5">
                    <span>{v.reg_no || v.chassis_no}</span>
                    {v.fleet_bundle_count > 1 && (
                      <span className="px-1.5 py-0.5 rounded bg-indigo-100 text-indigo-800 text-[10px] font-bold" title={v.fleet_bundle_regs}>
                        Bundle: {v.fleet_bundle_count} trucks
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
                <td className="px-3 py-2.5 max-w-[230px] truncate text-slate-700">{v.optimizer_reason}</td>
                <td className="px-3 py-2.5 text-right font-bold text-emerald-700">{Math.round(v.conversion_prob * 100)}%</td>
                <td className="px-3 py-2.5 text-right font-semibold text-indigo-700">{fmtINR(v.fleet_bundle_roi_inr || v.expected_roi_inr)}</td>
                <td className="px-3 py-2.5"><CallStatusBadge vehicle={v} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
