import React, { useEffect, useState } from "react";
import { api, fmtINR, fmtNum } from "../api";
import { BucketBadge, PhoneActionCell, PMStatusBadge } from "../components/Badges";

const BUCKETS = [
  { id: "ALL", label: "All Priority (P1–P5)" },
  { id: "P1", label: "P1: Ghosts & 6081" },
  { id: "P2", label: "P2: Parts Leakage" },
  { id: "P3", label: "P3: PM / Major / Walkaway" },
  { id: "P4", label: "P4: Free Service OBDII" },
  { id: "P5", label: "P5: 25km Conquest" },
];

export default function QueuesPage({ initialBucket = "P1", onSelectVehicle, onBlacklist, refreshTick }) {
  const [bucket, setBucket] = useState(initialBucket || "P1");
  const [creCap, setCreCap] = useState(true);
  const [partsIntercept, setPartsIntercept] = useState(false);
  const [segment, setSegment] = useState("ALL");
  const [search, setSearch] = useState("");
  const [data, setData] = useState({ items: [], total_matching: 0 });
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (initialBucket) setBucket(initialBucket);
  }, [initialBucket]);

  useEffect(() => {
    setLoading(true);
    api
      .queue(bucket, {
        cre_cap: creCap,
        cap_limit: 20,
        segment,
        search,
        parts_intercept_only: partsIntercept,
        limit: 150,
      })
      .then(setData)
      .finally(() => setLoading(false));
  }, [bucket, creCap, segment, search, partsIntercept, refreshTick]);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap gap-1.5">
          {BUCKETS.map((b) => (
            <button
              key={b.id}
              onClick={() => setBucket(b.id)}
              className={`px-3 py-1.5 rounded-lg text-xs font-semibold border transition ${
                bucket === b.id
                  ? "bg-indigo-600 text-white border-indigo-600"
                  : "bg-white text-slate-700 border-slate-200 hover:bg-slate-50"
              }`}
            >
              {b.label}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <label className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-white border border-slate-200 text-xs font-medium cursor-pointer">
            <input type="checkbox" checked={creCap} onChange={(e) => setCreCap(e.target.checked)} className="rounded text-indigo-600" />
            Daily CRE Cap (Top 20)
          </label>
          <label className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-amber-50 border border-amber-200 text-xs font-medium text-amber-900 cursor-pointer">
            <input type="checkbox" checked={partsIntercept} onChange={(e) => setPartsIntercept(e.target.checked)} className="rounded text-amber-600" />
            Parts-Counter Intercept
          </label>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-3 bg-white p-3 rounded-xl border border-slate-200">
        <input
          type="text"
          placeholder="Search Reg No, Chassis, Customer, or Phone..."
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          className="flex-1 min-w-[220px] rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
        />
        <select value={segment} onChange={(e) => setSegment(e.target.value)} className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm">
          <option value="ALL">All Segments</option>
          <option value="HD">HD</option>
          <option value="LMD">LMD</option>
          <option value="BUS">BUS</option>
        </select>
        <div className="text-xs text-slate-500">
          Showing <b>{data.items.length}</b> of <b>{fmtNum(data.total_matching)}</b> eligible vehicles
        </div>
      </div>

      <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead className="bg-slate-50 text-slate-600 border-b border-slate-200">
            <tr>
              <th className="px-3 py-2.5">Bucket</th>
              <th className="px-3 py-2.5">Vehicle / Model</th>
              <th className="px-3 py-2.5">Customer Fleet</th>
              <th className="px-3 py-2.5">Contact (Owner-Wins)</th>
              <th className="px-3 py-2.5">Schedule / Reason</th>
              <th className="px-3 py-2.5 text-right">6080 LTV / 25km</th>
              <th className="px-3 py-2.5 text-right">Est. Ticket</th>
              <th className="px-3 py-2.5">Last Disposition</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {loading ? (
              <tr><td colSpan={8} className="p-6 text-center text-slate-500">Loading queue...</td></tr>
            ) : data.items.length === 0 ? (
              <tr><td colSpan={8} className="p-6 text-center text-slate-500">No matching vehicles found.</td></tr>
            ) : (
              data.items.map((v) => (
                <tr
                  key={v.veh_key}
                  onClick={() => onSelectVehicle(v.veh_key)}
                  className="hover:bg-indigo-50/40 cursor-pointer transition"
                >
                  <td className="px-3 py-2.5">
                    <BucketBadge bucket={v.priority_bucket} />
                    <div className="text-[10px] text-slate-400 mt-0.5">{v.recommended_template}</div>
                  </td>
                  <td className="px-3 py-2.5">
                    <div className="font-semibold text-slate-900">{v.reg_no || v.chassis_no}</div>
                    <div className="text-[11px] text-slate-500">{v.model} ({v.obd_stage})</div>
                  </td>
                  <td className="px-3 py-2.5 max-w-[200px] truncate font-medium text-slate-800">
                    {v.customer_name}
                  </td>
                  <td className="px-3 py-2.5">
                    <PhoneActionCell
                      phone={v.owner_phone || v.driver_phone}
                      role={v.owner_phone ? "OWN" : "DRV"}
                      onBlacklist={onBlacklist}
                    />
                  </td>
                  <td className="px-3 py-2.5 max-w-[240px]">
                    <div className="text-slate-800 font-medium truncate">{v.action_reason}</div>
                    <div className="mt-0.5"><PMStatusBadge status={v.pm_status} /></div>
                  </td>
                  <td className="px-3 py-2.5 text-right whitespace-nowrap">
                    <div className="font-semibold text-slate-900">{fmtINR(v.ltv_6080_inr)}</div>
                    <div className="text-[11px] text-slate-500">{v.days_25km_1y}d in 25km</div>
                  </td>
                  <td className="px-3 py-2.5 text-right font-bold text-indigo-700 whitespace-nowrap">
                    {fmtINR(v.est_ticket_inr)}
                  </td>
                  <td className="px-3 py-2.5">
                    {v.last_disposition ? (
                      <span className="px-2 py-0.5 rounded bg-slate-100 text-slate-700 font-medium">
                        {v.last_disposition}
                      </span>
                    ) : (
                      <span className="text-slate-400">Uncalled</span>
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
