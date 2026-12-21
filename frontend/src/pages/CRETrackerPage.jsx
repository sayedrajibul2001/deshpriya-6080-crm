import React, { useEffect, useState } from "react";
import {
  PhoneCall,
  PhoneMissed,
  CheckCircle2,
  AlertTriangle,
  Download,
  Clock,
  ShieldAlert,
  Search,
} from "lucide-react";
import { api, fmtNum } from "../api";

function getIstToday() {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date());
}

function addDaysYmd(ymd, days) {
  const [y, m, d] = ymd.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d + days)).toISOString().slice(0, 10);
}

const OUTCOME_OPTIONS = [
  "ALL",
  "Booked",
  "Service Done - 6080",
  "Callback Scheduled",
  "Servicing Elsewhere — 6081 Contai",
  "Servicing Elsewhere — 6100 Barasat",
  "Servicing Elsewhere — Future Auto",
  "Servicing Elsewhere — Roadside/Local",
  "Vehicle Sold",
  "Wrong Number",
  "Not Reachable",
  "WhatsApp Sent",
];

function fmtGap(sec) {
  if (sec === null || sec === undefined) return "—";
  if (sec < 60) return `${sec}s`;
  const mins = Math.round(sec / 60);
  if (mins < 60) return `${mins}m`;
  const hrs = Math.floor(mins / 60);
  const rem = mins % 60;
  return `${hrs}h ${rem}m`;
}

function StatusPill({ status }) {
  if (status === "red_flag") {
    return (
      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-rose-100 text-rose-800 text-[10px] font-bold uppercase">
        <ShieldAlert className="w-3 h-3" /> Red Flag
      </span>
    );
  }
  if (status === "watch") {
    return (
      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-amber-100 text-amber-800 text-[10px] font-bold uppercase">
        <AlertTriangle className="w-3 h-3" /> Watch
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-800 text-[10px] font-bold uppercase">
      <CheckCircle2 className="w-3 h-3" /> On Track
    </span>
  );
}

function CallTypeBadge({ callType }) {
  if (callType === "connected") {
    return <span className="px-2 py-0.5 rounded bg-emerald-100 text-emerald-800 text-[10px] font-bold uppercase">Actual Call</span>;
  }
  if (callType === "attempted_only") {
    return <span className="px-2 py-0.5 rounded bg-amber-100 text-amber-800 text-[10px] font-bold uppercase">Attempt Only</span>;
  }
  return <span className="px-2 py-0.5 rounded bg-teal-100 text-teal-800 text-[10px] font-bold uppercase">WhatsApp</span>;
}

function OutcomeBadge({ outcome }) {
  let cls = "bg-slate-100 text-slate-700";
  if (outcome === "Booked") cls = "bg-emerald-100 text-emerald-800";
  else if (outcome === "Service Done - 6080") cls = "bg-green-100 text-green-800 border border-green-300";
  else if (outcome === "Callback Scheduled") cls = "bg-amber-100 text-amber-800";
  else if (outcome === "WhatsApp Sent") cls = "bg-teal-100 text-teal-800";
  else if (outcome === "Vehicle Sold" || outcome === "Wrong Number") cls = "bg-rose-100 text-rose-800";
  else if ((outcome || "").startsWith("Servicing Elsewhere")) cls = "bg-orange-100 text-orange-800";
  return <span className={`inline-flex px-2 py-0.5 rounded text-[11px] font-semibold ${cls}`}>{outcome}</span>;
}

export default function CRETrackerPage({ activeCampaign, onSelectVehicle, refreshTick }) {
  const today = getIstToday();
  const [preset, setPreset] = useState("today");
  const [startDate, setStartDate] = useState(today);
  const [endDate, setEndDate] = useState(today);
  const [scopeCampaign, setScopeCampaign] = useState(false);
  const [creFilter, setCreFilter] = useState("ALL");
  const [callType, setCallType] = useState("ALL");
  const [outcomeFilter, setOutcomeFilter] = useState("ALL");
  const [search, setSearch] = useState("");
  const [data, setData] = useState({ summary: {}, cre_scorecards: [], hourly: [], items: [] });
  const [loading, setLoading] = useState(true);

  function applyPreset(id) {
    setPreset(id);
    if (id === "today") {
      setStartDate(today);
      setEndDate(today);
      setScopeCampaign(false);
    } else if (id === "yesterday") {
      const y = addDaysYmd(today, -1);
      setStartDate(y);
      setEndDate(y);
      setScopeCampaign(false);
    } else if (id === "last7") {
      setStartDate(addDaysYmd(today, -6));
      setEndDate(today);
      setScopeCampaign(false);
    } else if (id === "campaign" && activeCampaign) {
      setStartDate(activeCampaign.start_date || today);
      setEndDate(activeCampaign.end_date || today);
      setScopeCampaign(true);
    } else if (id === "all") {
      setStartDate("ALL");
      setEndDate("ALL");
      setScopeCampaign(false);
    }
  }

  const queryParams = {
    start_date: startDate,
    end_date: endDate,
    cre_name: creFilter,
    call_type: callType,
    outcome: outcomeFilter,
    search,
    limit: "400",
    ...(scopeCampaign && activeCampaign?.id ? { campaign_id: String(activeCampaign.id) } : {}),
  };

  useEffect(() => {
    setLoading(true);
    api
      .creAudit(queryParams)
      .then(setData)
      .finally(() => setLoading(false));
  }, [startDate, endDate, creFilter, callType, outcomeFilter, search, scopeCampaign, activeCampaign?.id, refreshTick]);

  const s = data.summary || {};
  const scorecards = data.cre_scorecards || [];
  const hourly = data.hourly || [];
  const maxHourTotal = Math.max(1, ...hourly.map((h) => (h.connected || 0) + (h.attempted_only || 0)));

  return (
    <div className="space-y-5">
      {/* Date Presets & Filters */}
      <div className="bg-white p-4 rounded-xl border border-slate-200 shadow-sm space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap gap-1.5">
            {[
              { id: "today", label: "Today (IST)" },
              { id: "yesterday", label: "Yesterday" },
              { id: "last7", label: "Last 7 Days" },
              { id: "campaign", label: "Active Campaign" },
              { id: "all", label: "All Time" },
            ].map((p) => (
              <button
                key={p.id}
                onClick={() => applyPreset(p.id)}
                className={`px-3 py-1.5 rounded-lg text-xs font-semibold border transition ${
                  preset === p.id
                    ? "bg-indigo-600 text-white border-indigo-600"
                    : "bg-white text-slate-700 border-slate-200 hover:bg-slate-50"
                }`}
              >
                {p.label}
              </button>
            ))}
          </div>

          <a
            href={api.creAuditCsvUrl(queryParams)}
            className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-slate-900 text-white text-xs font-semibold hover:bg-slate-800"
          >
            <Download className="w-3.5 h-3.5" /> Export Audit CSV
          </a>
        </div>

        <div className="flex flex-wrap items-end gap-2.5">
          {startDate !== "ALL" && (
            <>
              <div>
                <label className="block text-[10px] font-semibold text-slate-500 mb-0.5">From Date</label>
                <input
                  type="date"
                  value={startDate}
                  onChange={(e) => {
                    setPreset("custom");
                    setStartDate(e.target.value);
                  }}
                  className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs"
                />
              </div>
              <div>
                <label className="block text-[10px] font-semibold text-slate-500 mb-0.5">To Date</label>
                <input
                  type="date"
                  value={endDate}
                  onChange={(e) => {
                    setPreset("custom");
                    setEndDate(e.target.value);
                  }}
                  className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs"
                />
              </div>
            </>
          )}

          <div>
            <label className="block text-[10px] font-semibold text-slate-500 mb-0.5">CRE</label>
            <select value={creFilter} onChange={(e) => setCreFilter(e.target.value)} className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs">
              <option value="ALL">All CREs</option>
              {scorecards.map((c) => (
                <option key={c.cre_name} value={c.cre_name}>{c.cre_name}</option>
              ))}
            </select>
          </div>

          <div>
            <label className="block text-[10px] font-semibold text-slate-500 mb-0.5">Call Type</label>
            <select value={callType} onChange={(e) => setCallType(e.target.value)} className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs">
              <option value="ALL">All Activity</option>
              <option value="connected">Actual Connected Calls Only</option>
              <option value="attempted_only">Unconnected Attempts Only</option>
              <option value="whatsapp">WhatsApp Only</option>
            </select>
          </div>

          <div>
            <label className="block text-[10px] font-semibold text-slate-500 mb-0.5">Outcome</label>
            <select value={outcomeFilter} onChange={(e) => setOutcomeFilter(e.target.value)} className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs">
              {OUTCOME_OPTIONS.map((o) => (
                <option key={o} value={o}>{o === "ALL" ? "All Outcomes" : o}</option>
              ))}
            </select>
          </div>

          <div className="flex-1 min-w-[180px] relative">
            <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-2.5" />
            <input
              type="text"
              placeholder="Search Reg, Customer, Phone, Remarks..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="w-full pl-8 pr-3 py-1.5 rounded-lg border border-slate-300 text-xs"
            />
          </div>
        </div>
      </div>

      {/* 4 KPI Cards — Actual Connected vs Attempted */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="bg-white p-4 rounded-xl border border-emerald-200 shadow-sm">
          <div className="flex items-center justify-between text-xs font-semibold text-emerald-700">
            <span>Actual Connected Calls</span>
            <PhoneCall className="w-4 h-4" />
          </div>
          <div className="text-2xl font-extrabold text-emerald-950 mt-1">
            {fmtNum(s.connected_calls)}{" "}
            <span className="text-xs font-medium text-emerald-700">/ {fmtNum(s.daily_target)} target</span>
          </div>
          <div className="w-full bg-emerald-100 rounded-full h-2 mt-2 overflow-hidden">
            <div
              className="bg-emerald-600 h-2 rounded-full transition-all"
              style={{ width: `${Math.min(100, s.target_pct || 0)}%` }}
            />
          </div>
          <div className="text-[11px] text-slate-600 mt-1.5">
            {s.target_pct || 0}% of target • Connect Rate: <b>{s.connect_rate_pct || 0}%</b>
          </div>
        </div>

        <div className="bg-white p-4 rounded-xl border border-amber-200 shadow-sm">
          <div className="flex items-center justify-between text-xs font-semibold text-amber-700">
            <span>Total Phone Attempts</span>
            <PhoneMissed className="w-4 h-4" />
          </div>
          <div className="text-2xl font-extrabold text-slate-900 mt-1">{fmtNum(s.attempted_calls)}</div>
          <div className="text-[11px] text-slate-600 mt-2">
            <b>{fmtNum(s.connected_calls)}</b> talked • <b className="text-amber-700">{fmtNum(s.unconnected_calls)}</b> unreachable / wrong
          </div>
          <div className="text-[10px] text-slate-400 mt-0.5">Unreachable calls do NOT count as Actual Calls.</div>
        </div>

        <div className="bg-white p-4 rounded-xl border border-indigo-200 shadow-sm">
          <div className="flex items-center justify-between text-xs font-semibold text-indigo-700">
            <span>Booked + Service Done (6080)</span>
            <CheckCircle2 className="w-4 h-4" />
          </div>
          <div className="text-2xl font-extrabold text-indigo-950 mt-1">
            {fmtNum((s.booked || 0) + (s.service_done_6080 || 0))}
          </div>
          <div className="text-[11px] text-slate-600 mt-2">
            Booked: <b>{fmtNum(s.booked)}</b> • Service Done: <b className="text-green-700">{fmtNum(s.service_done_6080)}</b>
          </div>
          <div className="text-[10px] text-indigo-700 font-semibold mt-0.5">
            {s.conversion_rate_pct || 0}% conversion of actual connected calls
          </div>
        </div>

        <div className="bg-white p-4 rounded-xl border border-slate-200 shadow-sm">
          <div className="flex items-center justify-between text-xs font-semibold text-slate-700">
            <span>Audit Alerts & WhatsApp</span>
            <ShieldAlert className={`w-4 h-4 ${s.red_flag_cres > 0 ? "text-rose-600" : "text-slate-400"}`} />
          </div>
          <div className={`text-2xl font-extrabold mt-1 ${s.red_flag_cres > 0 ? "text-rose-700" : "text-slate-900"}`}>
            {fmtNum(s.red_flag_cres)} <span className="text-xs font-medium text-slate-500">red flag CREs</span>
          </div>
          <div className="text-[11px] text-slate-600 mt-2">
            Callbacks logged: <b>{fmtNum(s.callbacks_scheduled)}</b> • WhatsApp Sent: <b className="text-teal-700">{fmtNum(s.whatsapp_sent)}</b>
          </div>
          <div className="text-[10px] text-slate-400 mt-0.5">WhatsApp tracked separately from calls.</div>
        </div>
      </div>

      {/* CRE Accountability Scorecard */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-x-auto">
        <div className="px-4 py-3 border-b border-slate-200 flex items-center justify-between">
          <div>
            <h3 className="text-sm font-bold text-slate-900">CRE Accountability Scorecard</h3>
            <p className="text-[11px] text-slate-500">Click any CRE row to filter the detailed call history log below</p>
          </div>
          {creFilter !== "ALL" && (
            <button onClick={() => setCreFilter("ALL")} className="text-xs font-semibold text-indigo-600 hover:underline">
              Show All CREs
            </button>
          )}
        </div>
        <table className="w-full text-left text-xs">
          <thead className="bg-slate-50 text-slate-600 border-b border-slate-200">
            <tr>
              <th className="px-3 py-2.5">CRE</th>
              <th className="px-3 py-2.5">Status</th>
              <th className="px-3 py-2.5 min-w-[150px]">Target Progress (Actual)</th>
              <th className="px-3 py-2.5 text-right">Actual</th>
              <th className="px-3 py-2.5 text-right">Attempts</th>
              <th className="px-3 py-2.5 text-right">Unreach.</th>
              <th className="px-3 py-2.5 text-right">Conn %</th>
              <th className="px-3 py-2.5 text-right">Booked / Done</th>
              <th className="px-3 py-2.5">First → Last (IST)</th>
              <th className="px-3 py-2.5 text-right">Max Gap</th>
              <th className="px-3 py-2.5">Audit Flags</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {scorecards.map((c) => (
              <tr
                key={c.cre_name}
                onClick={() => setCreFilter(creFilter === c.cre_name ? "ALL" : c.cre_name)}
                className={`cursor-pointer transition ${creFilter === c.cre_name ? "bg-indigo-50/70" : "hover:bg-slate-50"}`}
              >
                <td className="px-3 py-2.5 font-bold text-slate-900">{c.cre_name}</td>
                <td className="px-3 py-2.5"><StatusPill status={c.status} /></td>
                <td className="px-3 py-2.5">
                  <div className="flex items-center justify-between text-[10px] font-semibold mb-0.5">
                    <span>{c.connected_calls} / {c.daily_target}</span>
                    <span>{Math.round(c.target_pct)}%</span>
                  </div>
                  <div className="w-full bg-slate-100 rounded-full h-1.5 overflow-hidden">
                    <div
                      className={`h-1.5 rounded-full ${c.target_pct >= 80 ? "bg-emerald-600" : c.target_pct >= 50 ? "bg-amber-500" : "bg-rose-500"}`}
                      style={{ width: `${Math.min(100, c.target_pct)}%` }}
                    />
                  </div>
                </td>
                <td className="px-3 py-2.5 text-right font-extrabold text-emerald-700">{c.connected_calls}</td>
                <td className="px-3 py-2.5 text-right font-semibold text-slate-700">{c.attempted_calls}</td>
                <td className="px-3 py-2.5 text-right text-amber-700 font-medium">{c.unconnected_calls}</td>
                <td className="px-3 py-2.5 text-right font-mono">{c.connect_rate_pct}%</td>
                <td className="px-3 py-2.5 text-right whitespace-nowrap">
                  <span className="font-bold text-emerald-700">{c.booked}</span>
                  <span className="text-slate-400"> / </span>
                  <span className="font-bold text-green-700">{c.service_done_6080}</span>
                </td>
                <td className="px-3 py-2.5 whitespace-nowrap text-slate-600 font-mono text-[11px]">
                  {c.first_call_ist ? `${c.first_call_ist} → ${c.last_call_ist}` : "No calls"}
                </td>
                <td className={`px-3 py-2.5 text-right font-mono ${c.longest_idle_gap_min >= 90 ? "text-amber-700 font-bold" : "text-slate-600"}`}>
                  {c.longest_idle_gap_min > 0 ? `${c.longest_idle_gap_min}m` : "—"}
                </td>
                <td className="px-3 py-2.5">
                  {c.flags?.length ? (
                    <div className="flex flex-wrap gap-1">
                      {c.flags.map((fl, idx) => (
                        <span key={idx} className="px-1.5 py-0.5 rounded bg-rose-50 border border-rose-200 text-rose-800 text-[10px] font-medium whitespace-nowrap">
                          {fl}
                        </span>
                      ))}
                    </div>
                  ) : (
                    <span className="text-[11px] text-emerald-600 font-medium">Clean</span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {/* Hourly Calling Rhythm (09:00 - 20:00 IST) */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-sm p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Clock className="w-4 h-4 text-indigo-600" />
            <h3 className="text-sm font-bold text-slate-900">Hourly Calling Rhythm (IST)</h3>
          </div>
          <div className="flex items-center gap-4 text-[11px]">
            <span className="inline-flex items-center gap-1.5"><span className="w-2.5 h-2.5 rounded bg-emerald-600" /> Actual Connected</span>
            <span className="inline-flex items-center gap-1.5"><span className="w-2.5 h-2.5 rounded bg-amber-400" /> Unreachable / Wrong</span>
          </div>
        </div>
        <div className="grid grid-cols-12 gap-2 items-end h-32 pt-4">
          {hourly.map((h) => {
            const total = (h.connected || 0) + (h.attempted_only || 0);
            const connH = Math.round((100 * (h.connected || 0)) / maxHourTotal);
            const attH = Math.round((100 * (h.attempted_only || 0)) / maxHourTotal);
            return (
              <div key={h.hour} className="flex flex-col items-center justify-end h-full">
                <div className="text-[10px] font-semibold text-slate-500 mb-1">{total > 0 ? total : ""}</div>
                <div className="w-full max-w-[34px] flex flex-col justify-end flex-1 bg-slate-100 rounded-t overflow-hidden">
                  {attH > 0 && <div className="bg-amber-400 w-full" style={{ height: `${attH}%` }} title={`${h.attempted_only} unconnected`} />}
                  {connH > 0 && <div className="bg-emerald-600 w-full" style={{ height: `${connH}%` }} title={`${h.connected} connected`} />}
                </div>
                <div className="text-[10px] text-slate-500 mt-1 font-mono">{h.label}</div>
              </div>
            );
          })}
        </div>
      </div>

      {/* Full Searchable Call History & Audit Log */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-x-auto">
        <div className="px-4 py-3 border-b border-slate-200 flex items-center justify-between">
          <h3 className="text-sm font-bold text-slate-900">
            Detailed Call History & Audit Log ({fmtNum(s.total_logs_matching)} entries)
          </h3>
          <span className="text-[11px] text-slate-500">Rows in rose indicate &lt;20s rapid-click logging gap</span>
        </div>
        <table className="w-full text-left text-xs">
          <thead className="bg-slate-50 text-slate-600 border-b border-slate-200">
            <tr>
              <th className="px-3 py-2.5">IST Timestamp</th>
              <th className="px-3 py-2.5">CRE</th>
              <th className="px-3 py-2.5">Vehicle / Customer</th>
              <th className="px-3 py-2.5">Phone</th>
              <th className="px-3 py-2.5">Type</th>
              <th className="px-3 py-2.5">Outcome</th>
              <th className="px-3 py-2.5 text-right">Gap</th>
              <th className="px-3 py-2.5">Remarks / Callback</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {loading ? (
              <tr><td colSpan={8} className="p-6 text-center text-slate-500">Loading CRE audit history...</td></tr>
            ) : (data.items || []).length === 0 ? (
              <tr><td colSpan={8} className="p-6 text-center text-slate-500">No outreach logs found for this filter.</td></tr>
            ) : (
              (data.items || []).map((r) => (
                <tr
                  key={r.id}
                  onClick={() => onSelectVehicle(r.veh_key)}
                  className={`cursor-pointer transition ${r.is_rapid_burst ? "bg-rose-50/60 hover:bg-rose-100/50" : "hover:bg-indigo-50/30"}`}
                >
                  <td className="px-3 py-2.5 whitespace-nowrap font-mono text-[11px] text-slate-700">{r.logged_at_ist}</td>
                  <td className="px-3 py-2.5 font-semibold text-slate-900">{r.cre_name}</td>
                  <td className="px-3 py-2.5">
                    <div className="font-semibold text-slate-900">{r.reg_no || r.chassis_no || r.veh_key}</div>
                    <div className="text-[11px] text-slate-500 truncate max-w-[200px]">{r.customer_name}</div>
                  </td>
                  <td className="px-3 py-2.5 font-mono text-[11px] text-slate-700 whitespace-nowrap">
                    {r.contact_phone ? `+${r.contact_phone}` : "—"}
                  </td>
                  <td className="px-3 py-2.5 whitespace-nowrap"><CallTypeBadge callType={r.call_type} /></td>
                  <td className="px-3 py-2.5 whitespace-nowrap"><OutcomeBadge outcome={r.outcome} /></td>
                  <td className={`px-3 py-2.5 text-right font-mono whitespace-nowrap ${
                    r.is_rapid_burst
                      ? "text-rose-700 font-bold"
                      : r.gap_sec_from_prev >= 5400
                      ? "text-amber-700 font-bold"
                      : "text-slate-500"
                  }`}>
                    {fmtGap(r.gap_sec_from_prev)}
                    {r.is_rapid_burst ? " !" : ""}
                  </td>
                  <td className="px-3 py-2.5 max-w-[240px]">
                    {r.notes ? <div className="text-slate-700 truncate" title={r.notes}>{r.notes}</div> : <span className="text-slate-400 italic">No remarks</span>}
                    {r.callback_date && (
                      <div className="text-[10px] text-amber-700 font-semibold">Callback: {r.callback_date}</div>
                    )}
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
