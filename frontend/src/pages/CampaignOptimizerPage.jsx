import React, { useEffect, useRef, useState } from "react";
import { Download, Target, CheckCircle2 } from "lucide-react";
import { api, fmtINR, fmtNum } from "../api";
import { BucketBadge, CallStatusBadge, PhoneActionCell } from "../components/Badges";

function getIstToday() {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date());
}

function loadOptPrefs(campId) {
  try {
    const raw = localStorage.getItem(`crm_opt_prefs_${campId || "default"}`);
    return raw ? JSON.parse(raw) : {};
  } catch (_) {
    return {};
  }
}

function saveOptPrefs(campId, prefs) {
  try {
    localStorage.setItem(`crm_opt_prefs_${campId || "default"}`, JSON.stringify(prefs));
  } catch (_) {}
}

export default function CampaignOptimizerPage({ activeCampaign, onCampaignUpdated, onSelectVehicle, onBlacklist, refreshTick }) {
  const initPrefs = loadOptPrefs(activeCampaign?.id);
  const [startDate, setStartDate] = useState(activeCampaign?.start_date || getIstToday());
  const [endDate, setEndDate] = useState(activeCampaign?.end_date || getIstToday());
  const [dailyCapInput, setDailyCapInput] = useState(String(activeCampaign?.daily_cap || 20));
  const [focus, setFocus] = useState(activeCampaign?.focus || "balanced");
  const [includeSundays, setIncludeSundays] = useState(initPrefs.includeSundays ?? true);
  const [bundleByOwner, setBundleByOwner] = useState(initPrefs.bundleByOwner ?? true);
  const [selectedDay, setSelectedDay] = useState(initPrefs.selectedDay || 1);
  const [data, setData] = useState({ schedule: [], items: [] });
  const [loading, setLoading] = useState(true);
  const [saveState, setSaveState] = useState(""); // "" | "saving" | "saved" | "error"
  const dirtyRef = useRef(false);
  const lastCampIdRef = useRef(activeCampaign?.id);

  const clampedCap = Math.max(1, Math.min(200, Number(dailyCapInput) || 20));

  // Sync only when switching to a different campaign
  useEffect(() => {
    if (!activeCampaign?.id || activeCampaign.id === lastCampIdRef.current) return;
    lastCampIdRef.current = activeCampaign.id;
    dirtyRef.current = false;
    setSaveState("");
    const p = loadOptPrefs(activeCampaign.id);
    setStartDate(activeCampaign.start_date || getIstToday());
    setEndDate(activeCampaign.end_date || getIstToday());
    setDailyCapInput(String(activeCampaign.daily_cap || 20));
    setFocus(activeCampaign.focus || "balanced");
    setIncludeSundays(p.includeSundays ?? true);
    setBundleByOwner(p.bundleByOwner ?? true);
    setSelectedDay(p.selectedDay || 1);
  }, [activeCampaign?.id]);

  // Persist UI preferences per campaign locally
  useEffect(() => {
    saveOptPrefs(activeCampaign?.id, { includeSundays, bundleByOwner, selectedDay });
  }, [activeCampaign?.id, includeSundays, bundleByOwner, selectedDay]);

  // Debounced auto-save of campaign dates / call cap / focus to backend + Neon
  useEffect(() => {
    if (!dirtyRef.current || !activeCampaign?.id) return;
    if (!startDate || !endDate || endDate < startDate) return;
    setSaveState("saving");
    const timer = setTimeout(() => {
      api
        .updateCampaign(activeCampaign.id, {
          start_date: startDate,
          end_date: endDate,
          daily_cap: clampedCap,
          focus,
        })
        .then((res) => {
          dirtyRef.current = false;
          setSaveState("saved");
          if (res?.campaign && onCampaignUpdated) {
            onCampaignUpdated(res.campaign);
          }
        })
        .catch(() => setSaveState("error"));
    }, 600);
    return () => clearTimeout(timer);
  }, [startDate, endDate, clampedCap, focus, activeCampaign?.id]);

  useEffect(() => {
    if (startDate && endDate && endDate < startDate) return;
    setLoading(true);
    api
      .campaignOptimizer({
        ...(startDate ? { start_date: startDate } : {}),
        ...(endDate ? { end_date: endDate } : {}),
        daily_cap: clampedCap,
        focus,
        include_sundays: includeSundays,
        bundle_by_owner: bundleByOwner,
        ...(activeCampaign?.id ? { campaign_id: activeCampaign.id } : {}),
      })
      .then((res) => {
        setData(res);
        setSelectedDay((prev) => (res.schedule?.some((d) => d.day_num === prev) ? prev : 1));
      })
      .finally(() => setLoading(false));
  }, [startDate, endDate, clampedCap, focus, includeSundays, bundleByOwner, refreshTick, activeCampaign?.id]);

  const activeDayObj = (data.schedule || []).find((d) => d.day_num === selectedDay) || data.schedule?.[0];
  const csvUrl = api.campaignOptimizerCsvUrl({
    ...(startDate ? { start_date: startDate } : {}),
    ...(endDate ? { end_date: endDate } : {}),
    daily_cap: clampedCap,
    focus,
    include_sundays: includeSundays,
    bundle_by_owner: bundleByOwner,
    ...(activeCampaign?.id ? { campaign_id: activeCampaign.id } : {}),
  });

  function handleStartDateChange(val) {
    dirtyRef.current = true;
    setStartDate(val);
    if (val && endDate && val > endDate) {
      setEndDate(val);
    }
  }

  function handleEndDateChange(val) {
    dirtyRef.current = true;
    setEndDate(val);
    if (val && startDate && val < startDate) {
      setStartDate(val);
    }
  }

  return (
    <div className="space-y-5">
      <div className="bg-white p-4 rounded-xl border border-slate-200 flex flex-wrap items-end justify-between gap-3">
        <div className="flex flex-wrap items-end gap-3">
          <div>
            <label className="block text-[11px] font-semibold text-slate-600 mb-1">Campaign Start Date</label>
            <input type="date" value={startDate} onChange={(e) => handleStartDateChange(e.target.value)} className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs" />
          </div>
          <div>
            <label className="block text-[11px] font-semibold text-slate-600 mb-1">Target Cutoff Date (e.g. Dec 25)</label>
            <input type="date" value={endDate} min={startDate} onChange={(e) => handleEndDateChange(e.target.value)} className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs" />
          </div>
          <div>
            <label className="block text-[11px] font-semibold text-slate-600 mb-1">Daily CRE Call Cap</label>
            <input
              type="number"
              min={1}
              max={200}
              value={dailyCapInput}
              onChange={(e) => {
                dirtyRef.current = true;
                setDailyCapInput(e.target.value);
              }}
              onBlur={() => setDailyCapInput(String(clampedCap))}
              className="w-24 rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs"
            />
          </div>
          <div>
            <label className="block text-[11px] font-semibold text-slate-600 mb-1">Campaign Focus</label>
            <select
              value={focus}
              onChange={(e) => {
                dirtyRef.current = true;
                setFocus(e.target.value);
              }}
              className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs"
            >
              <option value="balanced">Max Conversions (All Priority)</option>
              <option value="retention">Retention + Parts Only (P1–P3)</option>
              <option value="pm_major">Paid PM Due & Major Overhaul (Excl. FS)</option>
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
          {saveState === "saving" && (
            <span className="text-[11px] text-slate-500 font-medium">Saving to campaign...</span>
          )}
          {saveState === "saved" && (
            <span className="inline-flex items-center gap-1 text-[11px] text-emerald-700 font-semibold">
              <CheckCircle2 className="w-3.5 h-3.5" /> Saved to Campaign
            </span>
          )}
          {saveState === "error" && (
            <span className="text-[11px] text-rose-600 font-semibold">Failed to save settings</span>
          )}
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
          <div className="text-xs text-slate-500">Campaign Slots ({data.num_days || 0} days × {clampedCap}/d)</div>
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
