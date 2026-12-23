import React, { useEffect, useState } from "react";
import { Download, Upload, AlertTriangle, CheckCircle2, PhoneCall, Radio } from "lucide-react";
import { api, fmtINR, fmtNum } from "../api";
import { BucketBadge, CallStatusBadge, PhoneActionCell } from "../components/Badges";

const TABS = [
  { id: "open", label: "Open Actionable" },
  { id: "booked_no_show", label: "Booked No-Shows" },
  { id: "pending", label: "Pending / Follow-up" },
  { id: "converted", label: "Converted" },
  { id: "lost", label: "Lost Customers" },
  { id: "closed", label: "No Service / Removed" },
  { id: "all", label: "All Leads" },
];

function SrmStatusPill({ status }) {
  if (!status) return <span className="text-slate-400 text-[11px]">—</span>;
  const s = status.toLowerCase();
  let cls = "bg-slate-100 text-slate-700";
  if (s.includes("booking confirmed")) cls = "bg-emerald-100 text-emerald-800";
  else if (s.includes("follow up")) cls = "bg-indigo-100 text-indigo-800";
  else if (s.includes("try again") || s.includes("pending")) cls = "bg-amber-100 text-amber-800";
  else if (s.includes("no service") || s.includes("removed")) cls = "bg-slate-200 text-slate-600";
  return <span className={`inline-flex px-2 py-0.5 rounded text-[11px] font-semibold ${cls}`}>{status}</span>;
}

export default function VECVSRMPage({
  activeCampaign,
  currentUser,
  onSelectVehicle,
  onBlacklist,
  onOpenUpload,
  refreshTick,
}) {
  const [month, setMonth] = useState("ALL");
  const [tab, setTab] = useState("open");
  const [processType, setProcessType] = useState("ALL");
  const [search, setSearch] = useState("");
  const [data, setData] = useState({
    months: [],
    process_types: [],
    kpis: {},
    monthly_funnel: [],
    tab_counts: {},
    lead_status_breakdown: [],
    call_status_breakdown: [],
    items: [],
  });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let alive = true;
    setLoading(true);
    setError("");
    api
      .vecvSrm({
        month,
        tab,
        process_type: processType,
        search,
        limit: 500,
        ...(activeCampaign?.id ? { campaign_id: activeCampaign.id } : {}),
      })
      .then((res) => {
        if (alive) setData(res);
      })
      .catch((err) => {
        if (alive) setError(err.message);
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [month, tab, processType, search, activeCampaign?.id, refreshTick]);

  const k = data.kpis || {};
  const tc = data.tab_counts || {};
  const exportUrl = api.vecvSrmCsvUrl({
    month,
    tab,
    process_type: processType,
    search,
    ...(activeCampaign?.id ? { campaign_id: activeCampaign.id } : {}),
  });

  return (
    <div className="space-y-4">
      {/* Top Filters & Actions */}
      <div className="bg-white p-3.5 rounded-xl border border-slate-200 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2.5 flex-1">
          <select
            value={month}
            onChange={(e) => setMonth(e.target.value)}
            className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold bg-white"
          >
            <option value="ALL">All Months</option>
            {(data.months || []).map((m) => (
              <option key={m} value={m}>
                {m}
              </option>
            ))}
          </select>

          <select
            value={processType}
            onChange={(e) => setProcessType(e.target.value)}
            className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold bg-white"
          >
            <option value="ALL">All Process Types</option>
            {(data.process_types || []).map((pt) => (
              <option key={pt} value={pt}>
                {pt}
              </option>
            ))}
          </select>

          <input
            type="text"
            placeholder="Search Reg, Chassis, Customer, Phone, Booking ID..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="flex-1 min-w-[220px] rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
          />
        </div>

        <div className="flex items-center gap-2">
          {currentUser?.role === "admin" && onOpenUpload && (
            <button
              onClick={onOpenUpload}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-900 text-white text-xs font-semibold hover:bg-slate-800"
            >
              <Upload className="w-3.5 h-3.5" />
              Upload SRM CSV
            </button>
          )}
          <a
            href={exportUrl}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-600 text-white text-xs font-semibold hover:bg-emerald-700"
          >
            <Download className="w-3.5 h-3.5" />
            Export CRM-Enriched CSV
          </a>
        </div>
      </div>

      {error && (
        <div className="p-3 rounded-lg bg-rose-50 border border-rose-200 text-rose-800 text-xs">{error}</div>
      )}

      {/* 6 KPI Summary Cards (VECV BI SRM Funnel + CRM Enrichment) */}
      <div className="grid grid-cols-2 lg:grid-cols-6 gap-3">
        <div className="bg-white p-3.5 rounded-xl border border-slate-200">
          <div className="text-[11px] font-semibold text-slate-500 uppercase">Total SRM Leads</div>
          <div className="text-2xl font-bold text-slate-900 mt-0.5">{fmtNum(k.total_leads)}</div>
          <div className="text-[11px] text-emerald-700 font-medium mt-1">
            {fmtNum(k.with_phone)} / {fmtNum(k.crm_matched)} w/ phone ({k.crm_phone_coverage_pct || 0}%)
          </div>
        </div>

        <div className="bg-white p-3.5 rounded-xl border border-slate-200">
          <div className="text-[11px] font-semibold text-slate-500 uppercase">Attempted %</div>
          <div className="text-2xl font-bold text-indigo-700 mt-0.5">{k.attempted_pct || 0}%</div>
          <div className="text-[11px] text-slate-500 mt-1">{fmtNum(k.attempted_leads)} attempted</div>
        </div>

        <div className="bg-white p-3.5 rounded-xl border border-slate-200">
          <div className="text-[11px] font-semibold text-slate-500 uppercase">Booking %</div>
          <div className="text-2xl font-bold text-sky-700 mt-0.5">{k.booking_pct || 0}%</div>
          <div className="text-[11px] text-slate-500 mt-1">{fmtNum(k.booked_leads)} booked</div>
        </div>

        <div className="bg-white p-3.5 rounded-xl border border-slate-200">
          <div className="text-[11px] font-semibold text-slate-500 uppercase">Conversion %</div>
          <div className="text-2xl font-bold text-emerald-700 mt-0.5">{k.conversion_pct || 0}%</div>
          <div className="text-[11px] text-slate-500 mt-1">
            {fmtNum(k.converted_leads)} converted (pot. {k.conversion_potential_pct || 0}%)
          </div>
        </div>

        <button
          onClick={() => setTab("booked_no_show")}
          className="text-left bg-amber-50 p-3.5 rounded-xl border border-amber-300 hover:bg-amber-100/70 transition"
        >
          <div className="text-[11px] font-semibold text-amber-900 uppercase flex items-center gap-1">
            <PhoneCall className="w-3.5 h-3.5" /> Booked No-Shows
          </div>
          <div className="text-2xl font-bold text-amber-900 mt-0.5">{fmtNum(k.booked_no_shows)}</div>
          <div className="text-[11px] text-amber-800 font-medium mt-1">
            Est. {fmtINR(k.booked_no_show_value_inr)} recovery
          </div>
        </button>

        <div className="bg-rose-50/70 p-3.5 rounded-xl border border-rose-200">
          <div className="text-[11px] font-semibold text-rose-900 uppercase flex items-center gap-1">
            <AlertTriangle className="w-3.5 h-3.5" /> Lost &amp; Drift
          </div>
          <div className="text-2xl font-bold text-rose-800 mt-0.5">{fmtNum(k.lost_customers)} lost</div>
          <div className="text-[11px] text-slate-700 mt-1">
            {fmtNum(k.newer_pan_india_service_count)} newer Pan-India svc
          </div>
        </div>
      </div>

      {/* Monthly KPI Funnel Table (Replicating VECV BI SRM) + Status Breakdown */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div className="lg:col-span-2 bg-white rounded-xl border border-slate-200 overflow-hidden">
          <div className="px-4 py-2.5 border-b border-slate-200 flex items-center justify-between">
            <div className="text-xs font-bold text-slate-800 uppercase">
              Monthly VECV SRM Funnel (click a row to filter)
            </div>
            {month !== "ALL" && (
              <button
                onClick={() => setMonth("ALL")}
                className="text-[11px] font-semibold text-indigo-600 hover:underline"
              >
                Show All Months
              </button>
            )}
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead className="bg-slate-50 text-slate-600">
                <tr>
                  <th className="text-left px-3 py-2 font-semibold">Month</th>
                  <th className="text-right px-2 py-2 font-semibold">Leads</th>
                  <th className="text-right px-2 py-2 font-semibold">Attempt %</th>
                  <th className="text-right px-2 py-2 font-semibold">Book %</th>
                  <th className="text-right px-2 py-2 font-semibold">Conv %</th>
                  <th className="text-right px-2 py-2 font-semibold text-amber-800">No-Show</th>
                  <th className="text-right px-2 py-2 font-semibold">Open</th>
                  <th className="text-right px-3 py-2 font-semibold text-rose-700">Lost</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {(data.monthly_funnel || []).map((mf) => {
                  const selected = month === mf.month;
                  return (
                    <tr
                      key={mf.month}
                      onClick={() => setMonth(selected ? "ALL" : mf.month)}
                      className={`cursor-pointer transition ${
                        selected ? "bg-indigo-50 font-semibold" : "hover:bg-slate-50"
                      }`}
                    >
                      <td className="px-3 py-2 text-slate-900">{mf.month}</td>
                      <td className="px-2 py-2 text-right">{fmtNum(mf.total_leads)}</td>
                      <td className="px-2 py-2 text-right">{mf.attempted_pct}%</td>
                      <td className="px-2 py-2 text-right text-sky-700">{mf.booking_pct}%</td>
                      <td className="px-2 py-2 text-right text-emerald-700">{mf.conversion_pct}%</td>
                      <td className="px-2 py-2 text-right text-amber-800 font-semibold">
                        {fmtNum(mf.booked_no_shows)}
                      </td>
                      <td className="px-2 py-2 text-right text-indigo-700">{fmtNum(mf.open_actionable)}</td>
                      <td className="px-3 py-2 text-right text-rose-700">{fmtNum(mf.lost_customers)}</td>
                    </tr>
                  );
                })}
                {(!data.monthly_funnel || data.monthly_funnel.length === 0) && (
                  <tr>
                    <td colSpan={8} className="px-4 py-6 text-center text-slate-400">
                      No VECV SRM records loaded yet. Upload BI SRM Report.csv to populate.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-4 space-y-3">
          <div>
            <div className="text-[11px] font-bold text-slate-700 uppercase mb-1.5">Lead Status Mix</div>
            <div className="flex flex-wrap gap-1.5">
              {(data.lead_status_breakdown || []).slice(0, 8).map((s) => (
                <span
                  key={s.status}
                  className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-slate-100 text-[11px] text-slate-700"
                >
                  <span>{s.status}</span>
                  <b className="text-slate-900">{s.count}</b>
                </span>
              ))}
            </div>
          </div>
          <div className="border-t border-slate-100 pt-2.5">
            <div className="text-[11px] font-bold text-slate-700 uppercase mb-1.5">Last Call Status</div>
            <div className="flex flex-wrap gap-1.5">
              {(data.call_status_breakdown || []).slice(0, 8).map((s) => (
                <span
                  key={s.status}
                  className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-indigo-50 text-[11px] text-indigo-800"
                >
                  <span>{s.status}</span>
                  <b>{s.count}</b>
                </span>
              ))}
            </div>
          </div>
          <div className="border-t border-slate-100 pt-2 text-[11px] text-slate-600 flex justify-between">
            <span>Est. Open Pipeline:</span>
            <b className="text-slate-900">{fmtINR(k.est_pipeline_inr)}</b>
          </div>
        </div>
      </div>

      {/* Sub-Tabs */}
      <div className="flex flex-wrap gap-1.5">
        {TABS.map((t) => (
          <button
            key={t.id}
            onClick={() => setTab(t.id)}
            className={`px-3 py-1.5 rounded-lg text-xs font-semibold border transition ${
              tab === t.id
                ? "bg-indigo-600 text-white border-indigo-600"
                : "bg-white text-slate-700 border-slate-200 hover:bg-slate-50"
            }`}
          >
            {t.label} ({fmtNum(tc[t.id] || 0)})
          </button>
        ))}
      </div>

      {/* CRM-Supercharged Lead Table */}
      <div className="bg-white rounded-xl border border-slate-200 overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead className="bg-slate-50 text-slate-600 border-b border-slate-200">
              <tr>
                <th className="text-left px-3 py-2.5 font-semibold">Vehicle</th>
                <th className="text-left px-3 py-2.5 font-semibold">Customer &amp; Verified Phone</th>
                <th className="text-left px-3 py-2.5 font-semibold">SRM Lead &amp; Booking</th>
                <th className="text-left px-3 py-2.5 font-semibold">Pan-India Last Service</th>
                <th className="text-right px-3 py-2.5 font-semibold">6080 Value</th>
                <th className="text-left px-3 py-2.5 font-semibold">CRM Campaign Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {loading ? (
                <tr>
                  <td colSpan={6} className="px-4 py-10 text-center text-slate-400">
                    Loading VECV SRM leads...
                  </td>
                </tr>
              ) : (data.items || []).length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-4 py-10 text-center text-slate-400">
                    No matching SRM leads in this view.
                  </td>
                </tr>
              ) : (
                data.items.map((row) => (
                  <tr
                    key={row.srm_key}
                    onClick={() => onSelectVehicle && onSelectVehicle(row.veh_key)}
                    className={`cursor-pointer hover:bg-indigo-50/50 transition ${
                      row.is_booked_no_show ? "bg-amber-50/30" : ""
                    }`}
                  >
                    <td className="px-3 py-2.5 align-top">
                      <div className="flex items-center gap-1.5 flex-wrap">
                        <span className="font-bold text-slate-900">{row.reg_no || row.chassis_no}</span>
                        <BucketBadge bucket={row.priority_bucket} />
                        {row.is_booked_no_show === 1 && (
                          <span className="px-1.5 py-0.5 rounded bg-amber-200 text-amber-950 text-[10px] font-bold">
                            NO-SHOW
                          </span>
                        )}
                        {row.converted === 1 && (
                          <span className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded bg-emerald-100 text-emerald-800 text-[10px] font-bold">
                            <CheckCircle2 className="w-3 h-3" /> CONV
                          </span>
                        )}
                        {row.lost_customer === 1 && (
                          <span className="px-1.5 py-0.5 rounded bg-rose-100 text-rose-800 text-[10px] font-bold">
                            LOST
                          </span>
                        )}
                      </div>
                      <div className="text-[11px] text-slate-500 mt-0.5 flex items-center gap-1.5 flex-wrap">
                        <span className="font-mono">{row.chassis_no}</span>
                        {row.telematics_enabled === "Y" && (
                          <span className="inline-flex items-center gap-0.5 px-1 rounded bg-sky-100 text-sky-800 text-[10px] font-semibold">
                            <Radio className="w-2.5 h-2.5" /> GPS
                          </span>
                        )}
                      </div>
                      <div className="text-[11px] text-slate-500">{row.model || "—"}</div>
                    </td>

                    <td className="px-3 py-2.5 align-top space-y-1">
                      <div className="font-semibold text-slate-800">
                        {row.customer_name || (row.crm_matched ? "UNKNOWN" : "New Chassis (Not in 6080 DB)")}
                      </div>
                      <PhoneActionCell phone={row.owner_phone} role="Owner" onBlacklist={onBlacklist} />
                      {row.driver_phone && (
                        <PhoneActionCell phone={row.driver_phone} role="Driver" onBlacklist={onBlacklist} />
                      )}
                    </td>

                    <td className="px-3 py-2.5 align-top space-y-1">
                      <div className="flex items-center gap-1.5 flex-wrap">
                        <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded bg-slate-100 text-slate-700">
                          {row.cal_month}
                        </span>
                        <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded bg-indigo-50 text-indigo-800">
                          {row.process_type || row.service_type || "SERVICE"}
                        </span>
                      </div>
                      <div>
                        <SrmStatusPill status={row.lead_status} />
                      </div>
                      <div className="text-[11px] text-slate-600">
                        Due: <b>{row.service_due_dt || "—"}</b> • Call: {row.last_call_status || "—"} ({row.attempts || 0})
                      </div>
                      {row.booking_id && (
                        <div className="text-[11px] text-sky-800 font-medium">
                          Booking: {row.booking_id} {row.booking_slot ? `(${row.booking_slot})` : ""}
                        </div>
                      )}
                      {row.jc_ro_no && (
                        <div className="text-[11px] text-emerald-700 font-medium">
                          JC/RO: {row.jc_ro_no} {row.jc_ro_bill_dt ? `(${row.jc_ro_bill_dt})` : ""}
                        </div>
                      )}
                    </td>

                    <td className="px-3 py-2.5 align-top space-y-1">
                      <div className="text-slate-800 font-medium">{row.last_service_dt || "—"}</div>
                      <div className="text-[11px] text-slate-600">
                        {row.last_service_km ? `${fmtNum(row.last_service_km)} km` : "—"}
                        {row.last_service_type ? ` • ${row.last_service_type}` : ""}
                      </div>
                      {row.newer_pan_india_service === 1 && (
                        <div className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-amber-100 text-amber-900 text-[10px] font-semibold">
                          Newer than 6080 ({row.last_6080_visit_dt || "No 6080"})
                        </div>
                      )}
                    </td>

                    <td className="px-3 py-2.5 align-top text-right">
                      <div className="font-bold text-slate-900">{fmtINR(row.ltv_6080_inr)}</div>
                      <div className="text-[11px] text-indigo-700 font-medium">
                        Est. {fmtINR(row.est_ticket_inr || 18000)}
                      </div>
                      <div className="text-[10px] text-slate-500">
                        6080: {row.last_6080_visit_dt || "Never"}
                      </div>
                    </td>

                    <td className="px-3 py-2.5 align-top">
                      <CallStatusBadge vehicle={row} />
                      {row.campaign_notes && (
                        <div className="text-[10px] text-slate-500 mt-1 max-w-[180px] truncate" title={row.campaign_notes}>
                          {row.campaign_notes}
                        </div>
                      )}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
