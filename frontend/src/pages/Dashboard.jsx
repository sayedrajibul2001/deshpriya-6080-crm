import React, { useEffect, useState } from "react";
import { Users, AlertTriangle, Wrench, Sparkles, TrendingUp, PhoneCall, CheckCircle2, ArrowRight } from "lucide-react";
import { api, fmtINR, fmtNum } from "../api";

export default function Dashboard({ onNavigate, onSelectVehicle, refreshTick, activeCampaign }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    setLoading(true);
    api
      .dashboard(activeCampaign?.id)
      .then(setData)
      .finally(() => setLoading(false));
  }, [refreshTick, activeCampaign?.id]);

  if (loading && !data) {
    return <div className="p-6 text-sm text-slate-500">Loading Deshpriya 6080 CRM metrics...</div>;
  }
  const k = data?.kpis || {};
  const rev = data?.revenue || {};
  const ir = data?.item_report || {};
  const out = data?.outreach || {};

  const BUCKET_CARDS = [
    { id: "P1", title: "P1: Ghosts & 6081 Defectors", count: k.p1_count, sub: `${k.active_ghosts || 0} Ghosts • ${k.defectors_6081 || 0} Contai 6081`, color: "border-rose-200 bg-rose-50/60 text-rose-900" },
    { id: "P2", title: "P2: Parts-Only Leakage", count: k.p2_count, sub: "OTC spares buyers w/ 0 bay visits (6m)", color: "border-amber-200 bg-amber-50/60 text-amber-900" },
    { id: "P3", title: "P3: PM, Major Overhaul & Walk-Away", count: k.p3_count, sub: `${k.major_overhaul_due || 0} Major • ${k.walkaways_2026 || 0} 2026 Walk-Aways`, color: "border-indigo-200 bg-indigo-50/60 text-indigo-900" },
    { id: "P4", title: "P4: Net-New Free Service OBDII", count: k.p4_count, sub: "Local Medinipur + 25km rescued coupons", color: "border-emerald-200 bg-emerald-50/60 text-emerald-900" },
    { id: "P5", title: "P5: 25km Corridor Conquest", count: k.p5_count, sub: "High-frequency NH-116 fleet trucks", color: "border-sky-200 bg-sky-50/60 text-sky-900" },
  ];

  return (
    <div className="space-y-6">
      {/* Top KPI Grid */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="bg-white p-4 rounded-xl border border-slate-200 shadow-sm">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500">
            <span>6080 Retail Fleet</span>
            <Users className="w-4 h-4 text-indigo-600" />
          </div>
          <div className="text-2xl font-bold text-slate-900 mt-1">{fmtNum(k.retail_6080_vehicles)}</div>
          <div className="text-xs text-slate-500 mt-1">
            Excludes {fmtNum(k.vecv_oem_vehicles)} VECV OEM & {fmtNum(k.b2b_quarantined)} B2B
          </div>
        </div>

        <div className="bg-white p-4 rounded-xl border border-slate-200 shadow-sm">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500">
            <span>6080 Service + OTC (Ageing)</span>
            <TrendingUp className="w-4 h-4 text-emerald-600" />
          </div>
          <div className="text-2xl font-bold text-slate-900 mt-1">
            {fmtINR((rev.service_6080_inr || 0) + (rev.otc_6080_inr || 0))}
          </div>
          <div className="text-xs text-slate-500 mt-1">
            Service {fmtINR(rev.service_6080_inr)} • OTC {fmtINR(rev.otc_6080_inr)}
          </div>
        </div>

        <div className="bg-white p-4 rounded-xl border border-slate-200 shadow-sm">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500">
            <span>Item Report Historical Spine</span>
            <Wrench className="w-4 h-4 text-amber-600" />
          </div>
          <div className="text-2xl font-bold text-slate-900 mt-1">{fmtNum(ir.item_lines_count)} lines</div>
          <div className="text-xs text-slate-500 mt-1">
            Valid Billing: {fmtINR(ir.item_rev_inr)} • Active Pipeline: {fmtINR(k.pipeline_est_inr)}
          </div>
        </div>

        <div className="bg-white p-4 rounded-xl border border-slate-200 shadow-sm">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500">
            <span>Actual Connected Calls Today</span>
            <CheckCircle2 className="w-4 h-4 text-emerald-600" />
          </div>
          <div className="text-2xl font-bold text-slate-900 mt-1">
            {fmtNum(out.today_connected)}{" "}
            <span className="text-xs font-medium text-slate-400">/ {fmtNum(out.daily_target || 20)} target</span>
          </div>
          <div className="w-full bg-slate-100 rounded-full h-1.5 mt-1.5 overflow-hidden">
            <div
              className="bg-emerald-600 h-1.5 rounded-full transition-all"
              style={{ width: `${Math.min(100, Math.round(100 * (out.today_connected || 0) / Math.max(1, out.daily_target || 20)))}%` }}
            />
          </div>
          <div className="text-[11px] text-slate-500 mt-1">
            {fmtNum(out.today_attempted)} attempted • {fmtNum(out.total_booked)} booked • {fmtNum(out.service_done_6080)} done (6080)
          </div>
        </div>
      </div>

      {/* Priority Buckets P1-P5 */}
      <div>
        <div className="flex items-center justify-between mb-3">
          <h2 className="text-sm font-semibold text-slate-800 uppercase tracking-wide">
            5-Bucket Priority CRM Queues (Full Rollout Active)
          </h2>
          <button
            onClick={() => onNavigate("queues")}
            className="text-xs font-semibold text-indigo-600 hover:underline flex items-center gap-1"
          >
            Open Daily CRE Workbench <ArrowRight className="w-3.5 h-3.5" />
          </button>
        </div>
        <div className="grid grid-cols-1 md:grid-cols-3 lg:grid-cols-5 gap-3">
          {BUCKET_CARDS.map((b) => (
            <button
              key={b.id}
              onClick={() => onNavigate("queues", b.id)}
              className={`text-left p-4 rounded-xl border transition hover:shadow-md ${b.color}`}
            >
              <div className="text-xs font-bold opacity-80">{b.title}</div>
              <div className="text-2xl font-extrabold mt-1">{fmtNum(b.count)}</div>
              <div className="text-[11px] opacity-80 mt-1">{b.sub}</div>
            </button>
          ))}
        </div>
      </div>

      {/* Quick Operational Launchers */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
        <button
          onClick={() => onNavigate("next_fs")}
          className="p-4 rounded-xl bg-white border border-slate-200 hover:border-indigo-300 text-left shadow-sm transition"
        >
          <div className="flex items-center gap-2 text-indigo-700 font-semibold text-sm">
            <Sparkles className="w-4 h-4" /> Predictable Next FS ({fmtNum(k.fs_pipeline)})
          </div>
          <p className="text-xs text-slate-600 mt-1">
            Forecast exact FS-1/FS-2/FS-3 coupon arrival dates across 6080 & 25km vehicles.
          </p>
        </button>

        <button
          onClick={() => onNavigate("best_roi")}
          className="p-4 rounded-xl bg-white border border-slate-200 hover:border-indigo-300 text-left shadow-sm transition"
        >
          <div className="flex items-center gap-2 text-emerald-700 font-semibold text-sm">
            <TrendingUp className="w-4 h-4" /> Best ROI Call List
          </div>
          <p className="text-xs text-slate-600 mt-1">
            Select any Start/End date range to surface highest Expected ₹ ROI calls.
          </p>
        </button>

        <button
          onClick={() => onNavigate("campaign_opt")}
          className="p-4 rounded-xl bg-white border border-slate-200 hover:border-indigo-300 text-left shadow-sm transition"
        >
          <div className="flex items-center gap-2 text-amber-700 font-semibold text-sm">
            <PhoneCall className="w-4 h-4" /> Campaign Conversion Optimizer
          </div>
          <p className="text-xs text-slate-600 mt-1">
            Maximize conversions by a target cutoff date (e.g. 25 Dec) with day-by-day CRE slots.
          </p>
        </button>

        <button
          onClick={() => onNavigate("whatsapp_report")}
          className="p-4 rounded-xl bg-white border border-slate-200 hover:border-indigo-300 text-left shadow-sm transition"
        >
          <div className="flex items-center gap-2 text-sky-700 font-semibold text-sm">
            <AlertTriangle className="w-4 h-4" /> Daily Boss WhatsApp Brief
          </div>
          <p className="text-xs text-slate-600 mt-1">
            1-click compact or detailed WhatsApp summary for management + T1–T8 CSV exports.
          </p>
        </button>
      </div>

      {/* Due Callbacks Today & Adaptive Bayesian Calibration */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
          <div className="px-4 py-3 border-b border-slate-200 flex items-center justify-between">
            <span className="font-semibold text-sm text-slate-800">Due Callbacks Today</span>
            <span className="px-2 py-0.5 rounded-full bg-amber-100 text-amber-800 text-xs font-semibold">
              {data?.due_callbacks?.length || 0} due
            </span>
          </div>
          {data?.due_callbacks?.length ? (
            <div className="divide-y divide-slate-100 max-h-56 overflow-y-auto">
              {data.due_callbacks.map((cb) => (
                <div
                  key={cb.veh_key}
                  onClick={() => onSelectVehicle(cb.veh_key)}
                  className="px-4 py-2.5 text-xs flex items-center justify-between hover:bg-amber-50/50 cursor-pointer"
                >
                  <div>
                    <div className="font-semibold text-slate-900">
                      {cb.reg_no || cb.chassis_no} • {cb.customer_name}
                    </div>
                    <div className="text-slate-500">
                      Promised: <b>{cb.last_callback_date || cb.campaign_callback_date}</b> • {cb.action_reason}
                    </div>
                  </div>
                  <span className="font-bold text-indigo-700 shrink-0">{fmtINR(cb.est_ticket_inr)}</span>
                </div>
              ))}
            </div>
          ) : (
            <div className="p-5 text-xs text-slate-500">
              No overdue or due-today callbacks scheduled. Scheduled callbacks automatically surface at the top of call lists on their due date.
            </div>
          )}
        </div>

        <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
          <div className="px-4 py-3 border-b border-slate-200 flex items-center justify-between">
            <span className="font-semibold text-sm text-slate-800">Adaptive Conversion Calibration (Live Learning)</span>
            <span className="text-[11px] text-slate-500">Bayesian outcome feedback</span>
          </div>
          <div className="p-4 space-y-3">
            <div className="grid grid-cols-5 gap-2">
              {["P1", "P2", "P3", "P4", "P5"].map((b) => {
                const bw = data?.adaptive?.bucket_weights?.[b] || {};
                const rate = Math.round((bw.smoothed_rate || 0.3) * 100);
                const d = bw.delta_logit || 0;
                return (
                  <div key={b} className="p-2 rounded-lg bg-slate-50 border border-slate-200 text-center">
                    <div className="text-xs font-bold text-slate-800">{b}</div>
                    <div className="text-sm font-extrabold text-indigo-700">{rate}%</div>
                    <div className={`text-[10px] font-semibold ${d > 0 ? "text-emerald-600" : d < 0 ? "text-rose-600" : "text-slate-400"}`}>
                      {d > 0 ? `+${d}` : d} logit ({bw.calls || 0}c)
                    </div>
                  </div>
                );
              })}
            </div>
            {data?.adaptive?.objections?.length > 0 && (
              <div className="text-xs text-slate-600">
                <span className="font-semibold text-slate-800">Top Objections Logged:</span>{" "}
                {data.adaptive.objections.slice(0, 3).map((ob) => `${ob.reason} (${ob.count})`).join(" • ")}
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Ingestion & Recent Outreach Tables */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
          <div className="px-4 py-3 border-b border-slate-200 flex items-center justify-between">
            <span className="font-semibold text-sm text-slate-800">Recent CRE Dispositions & Conversions</span>
            <button
              onClick={() => onNavigate("cre_tracker")}
              className="text-xs font-semibold text-indigo-600 hover:underline flex items-center gap-1"
            >
              Open CRE Audit & History <ArrowRight className="w-3.5 h-3.5" />
            </button>
          </div>
          {data?.recent_outreach?.length ? (
            <div className="divide-y divide-slate-100">
              {data.recent_outreach.map((o) => (
                <div
                  key={o.id}
                  onClick={() => onSelectVehicle(o.veh_key)}
                  className="px-4 py-2.5 text-xs flex items-center justify-between hover:bg-slate-50 cursor-pointer"
                >
                  <div>
                    <div className="font-semibold text-slate-900">
                      {o.reg_no || o.chassis_no} • {o.customer_name}
                    </div>
                    <div className="text-slate-500">
                      {o.outcome} by {o.cre_name} on {o.call_date}
                    </div>
                  </div>
                  {o.verified_conversion_jc_no ? (
                    <span className="px-2 py-0.5 rounded bg-emerald-100 text-emerald-800 font-semibold">
                      Converted {fmtINR(o.recovered_revenue_inr)}
                    </span>
                  ) : (
                    <span className="px-2 py-0.5 rounded bg-slate-100 text-slate-600">{o.bucket}</span>
                  )}
                </div>
              ))}
            </div>
          ) : (
            <div className="p-6 text-xs text-slate-500">
              No CRE dispositions logged yet. Open any vehicle to log calls in 1 tap.
            </div>
          )}
        </div>

        <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
          <div className="px-4 py-3 border-b border-slate-200 font-semibold text-sm text-slate-800">
            Data Pipeline Health (7 Verified Sources)
          </div>
          <div className="divide-y divide-slate-100">
            {(data?.recent_ingests || []).map((ing, i) => (
              <div key={i} className="px-4 py-2.5 text-xs flex items-center justify-between">
                <div>
                  <div className="font-medium text-slate-800">{ing.source_name}</div>
                  <div className="text-slate-400">{ing.run_at} ({ing.duration_sec}s)</div>
                </div>
                <div className="text-right">
                  <span className="font-mono font-semibold text-slate-900">{fmtNum(ing.rows_upserted)} rows</span>
                  <div className="text-[11px] text-slate-500">Delta: {ing.delta_rows}</div>
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
