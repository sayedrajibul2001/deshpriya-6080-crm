import React, { useEffect, useState } from "react";
import { Package } from "lucide-react";
import { api, fmtINR, fmtNum } from "../api";
import { CallStatusBadge, PhoneActionCell, PMStatusBadge } from "../components/Badges";

const TABS = [
  { id: "pm_due", label: "PM Due Window" },
  { id: "overdue", label: "Overdue / Slipping" },
  { id: "major_overhaul", label: "Major Overhaul Pre-Quotes" },
  { id: "engine_hours", label: "Engine-Hour Tippers" },
  { id: "churned", label: "Truly Churned (<2yr)" },
  { id: "warranty_cliff", label: "60d Warranty Cliff" },
];

export default function PMVehiclesPage({ onSelectVehicle, onBlacklist, refreshTick, activeCampaign }) {
  const todayIst = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date());
  const [tab, setTab] = useState("pm_due");
  const [segment, setSegment] = useState("ALL");
  const [search, setSearch] = useState("");
  const [showForecast, setShowForecast] = useState(false);
  const [data, setData] = useState({ counts: {}, items: [], consumables_forecast_15d: null });
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    setLoading(true);
    api
      .pmVehicles({
        tab,
        segment,
        search,
        limit: 200,
        ...(activeCampaign?.id ? { campaign_id: activeCampaign.id } : {}),
      })
      .then(setData)
      .finally(() => setLoading(false));
  }, [tab, segment, search, refreshTick, activeCampaign?.id]);

  const counts = data.counts || {};
  const fc = data.consumables_forecast_15d;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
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
              {t.label} ({fmtNum(counts[t.id] || 0)})
            </button>
          ))}
        </div>
        <button
          onClick={() => setShowForecast(!showForecast)}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-amber-50 border border-amber-200 text-amber-900 text-xs font-semibold hover:bg-amber-100"
        >
          <Package className="w-4 h-4" />
          {showForecast ? "Hide" : "Show"} 15-Day Store Consumables Forecast
        </button>
      </div>

      {showForecast && fc && (
        <div className="bg-amber-50/70 border border-amber-200 rounded-xl p-4 space-y-2">
          <div className="flex items-center justify-between">
            <div className="text-xs font-bold text-amber-950 uppercase">
              Talivata Main Store — Next 15-Day Consumables Pre-Staging ({fc.booked_vehicles} Booked + {fc.pipeline_due_vehicles} PM/FS Due)
            </div>
            <div className="text-xs font-bold text-amber-900">Est. Stock Value: {fmtINR(fc.total_est_stock_value_inr)}</div>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2">
            {fc.items.slice(0, 12).map((it) => (
              <div key={it.material_code} className="bg-white p-2.5 rounded-lg border border-amber-200/80 text-xs flex justify-between gap-2">
                <div className="truncate">
                  <div className="font-semibold text-slate-800 truncate">{it.material_desc}</div>
                  <div className="text-[10px] text-slate-500">{it.material_code} • MRP {fmtINR(it.unit_mrp)}</div>
                </div>
                <div className="text-right shrink-0">
                  <div className="font-bold text-indigo-700">{it.est_qty}</div>
                  <div className="text-[10px] text-slate-500">{fmtINR(it.est_value_inr)}</div>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="bg-white p-3 rounded-xl border border-slate-200 flex flex-wrap items-center gap-3">
        <input
          type="text"
          placeholder="Search Reg, Chassis, Fleet..."
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          className="flex-1 min-w-[200px] rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
        />
        <select value={segment} onChange={(e) => setSegment(e.target.value)} className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm">
          <option value="ALL">All Segments</option>
          <option value="HD">HD</option>
          <option value="LMD">LMD</option>
          <option value="BUS">BUS</option>
        </select>
      </div>

      <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead className="bg-slate-50 text-slate-600 border-b border-slate-200">
            <tr>
              <th className="px-3 py-2.5">Vehicle / Platform</th>
              <th className="px-3 py-2.5">Customer</th>
              <th className="px-3 py-2.5">Contact</th>
              <th className="px-3 py-2.5">Last PM & Cycle Ratio</th>
              <th className="px-3 py-2.5">Major Overhaul / Repeat Risk</th>
              <th className="px-3 py-2.5 text-right">Proj Odo</th>
              <th className="px-3 py-2.5 text-right">Pre-Quote Est ₹</th>
              <th className="px-3 py-2.5">Call Status</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {loading ? (
              <tr><td colSpan={8} className="p-6 text-center text-slate-500">Loading schedule-aware PM vehicles...</td></tr>
            ) : data.items.length === 0 ? (
              <tr><td colSpan={8} className="p-6 text-center text-slate-500">No vehicles in this view.</td></tr>
            ) : (
              data.items.map((v) => (
                <tr key={v.veh_key} onClick={() => onSelectVehicle(v.veh_key)} className="hover:bg-indigo-50/40 cursor-pointer">
                  <td className="px-3 py-2.5">
                    <div className="font-semibold text-slate-900">{v.reg_no || v.chassis_no}</div>
                    <div className="text-[11px] text-slate-500">{v.model} ({v.obd_stage})</div>
                  </td>
                  <td className="px-3 py-2.5 max-w-[190px] truncate font-medium text-slate-800">{v.customer_name}</td>
                  <td className="px-3 py-2.5">
                    <PhoneActionCell phone={v.owner_phone || v.driver_phone} role={v.owner_phone ? "OWN" : "DRV"} onBlacklist={onBlacklist} />
                  </td>
                  <td className="px-3 py-2.5">
                    <div>
                      Last PM: <b>{v.last_pm_dt || "—"}</b> • Ratio: <b>{v.pm_cycle_ratio ?? "—"}</b>
                    </div>
                    <div className="mt-0.5 flex items-center gap-1.5 flex-wrap">
                      <PMStatusBadge status={v.pm_status} />
                      {v.pm_status === "Dormant (>2yr)" ? (
                        <span className="text-[10px] text-slate-500">Verify odo</span>
                      ) : v.predicted_next_pm_dt && v.predicted_next_pm_dt <= todayIst ? (
                        <span className="text-[10px] font-semibold text-rose-700">Due Now (Overdue)</span>
                      ) : v.predicted_next_pm_dt ? (
                        <span className="text-[10px] text-slate-500">Next: {v.predicted_next_pm_dt}</span>
                      ) : null}
                    </div>
                  </td>
                  <td className="px-3 py-2.5">
                    {v.major_overhaul_due === 1 ? (
                      <span className="px-2 py-0.5 rounded bg-indigo-100 text-indigo-800 font-semibold">
                        Major: {v.major_overhaul_items}
                      </span>
                    ) : (
                      <span className="text-slate-500">Standard PM</span>
                    )}
                    {v.repeat_aggregate && (
                      <div className="text-[10px] text-rose-600 mt-0.5">Repeat: {v.repeat_aggregate}</div>
                    )}
                  </td>
                  <td className="px-3 py-2.5 text-right font-mono">
                    {fmtNum(v.projected_odo)} {v.mileage_unit}
                  </td>
                  <td className="px-3 py-2.5 text-right font-bold text-indigo-700">
                    {fmtINR(v.est_ticket_inr)}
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
