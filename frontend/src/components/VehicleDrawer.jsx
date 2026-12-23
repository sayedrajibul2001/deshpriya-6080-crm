import React, { useEffect, useState } from "react";
import { X, Phone, MessageSquare, ShieldBan, Wrench, CheckCircle2, ExternalLink } from "lucide-react";
import { api, fmtINR, fmtNum } from "../api";
import { BucketBadge, CallStatusBadge, PMStatusBadge } from "./Badges";

const OUTCOMES = [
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
];

export default function VehicleDrawer({ vehKey, activeCampaign, currentUser, cres = [], onClose, onSaved, onBlacklist }) {
  const todayIst = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date());
  const creOptions = cres.length ? cres : ["Sefali", "Mukesh", "Dinesh"];
  const cleanDisplay = (currentUser?.display_name || "").replace(/\s*\([^)]*\)\s*$/, "").trim();
  const matchedCre = creOptions.find(
    (c) => cleanDisplay && c.toLowerCase() === cleanDisplay.toLowerCase()
  );
  const defaultCre = matchedCre || creOptions[0];

  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [lang, setLang] = useState("en");
  const [creName, setCreName] = useState(defaultCre);
  const [outcome, setOutcome] = useState("Booked");
  const [competitor, setCompetitor] = useState("");
  const [odo, setOdo] = useState("");
  const [cbDate, setCbDate] = useState("");
  const [notes, setNotes] = useState("");
  const [saving, setSaving] = useState(false);
  const [savedMsg, setSavedMsg] = useState("");
  const [waCopied, setWaCopied] = useState(false);
  const [waLogging, setWaLogging] = useState(false);

  useEffect(() => {
    if (!vehKey) return;
    setLoading(true);
    setSavedMsg("");
    setOutcome("Booked");
    setCompetitor("");
    setOdo("");
    setCbDate("");
    setNotes("");
    setCreName(defaultCre);
    api
      .vehicleDetail(vehKey, activeCampaign?.id)
      .then((res) => {
        setData(res);
        if (res?.recommended_lang) setLang(res.recommended_lang);
      })
      .catch(() => setData(null))
      .finally(() => setLoading(false));
  }, [vehKey, activeCampaign?.id]);

  if (!vehKey) return null;

  async function handleSaveDisp(e) {
    e.preventDefault();
    setSaving(true);
    setSavedMsg("");
    try {
      const targetPh = data?.vehicle?.owner_phone || data?.vehicle?.driver_phone || null;
      const res = await api.logDisposition({
        veh_key: vehKey,
        cre_name: creName,
        campaign_id: activeCampaign?.id || null,
        contact_phone: targetPh,
        bucket: data?.vehicle?.priority_bucket,
        outcome,
        competitor_name: outcome.startsWith("Servicing Elsewhere") ? (competitor || outcome) : null,
        actual_odometer_reported: odo ? Number(odo) : null,
        callback_date: cbDate || null,
        notes: notes || null,
      });
      if (res?.recalibrated?.pm_status) {
        setSavedMsg(`Saved & recalibrated: ${res.recalibrated.pm_status} (${fmtNum(res.recalibrated.projected_odo)} km)`);
      } else {
        setSavedMsg(`Saved to ${activeCampaign?.name || "campaign"}!`);
      }
      const refreshed = await api.vehicleDetail(vehKey, activeCampaign?.id);
      setData(refreshed);
      if (onSaved) onSaved();
    } catch (err) {
      setSavedMsg(`Error: ${err.message}`);
    } finally {
      setSaving(false);
    }
  }

  async function handleBlockPhone(ph) {
    if (!ph) return;
    await onBlacklist(ph);
    const refreshed = await api.vehicleDetail(vehKey, activeCampaign?.id);
    setData(refreshed);
  }

  const v = data?.vehicle;
  const wa = data?.whatsapp_previews?.[lang];
  const waT5 = data?.whatsapp_previews?.[`t5_${lang}`] || data?.whatsapp_previews?.t5_en;

  async function handleCopyWa() {
    if (!wa?.text) return;
    try {
      await navigator.clipboard.writeText(wa.text);
      setWaCopied(true);
      setTimeout(() => setWaCopied(false), 1800);
    } catch (_) {}
  }

  async function handleLogWaSent(tplOverride) {
    const targetPh = v?.owner_phone || v?.driver_phone;
    if (!targetPh || !v) return;
    setWaLogging(true);
    try {
      await api.logBulkWhatsapp({
        items: [{
          veh_key: v.veh_key,
          phone_e164: targetPh,
          bucket: v.priority_bucket,
          template_code: tplOverride || wa?.template_code || "T1",
        }],
        campaign_id: activeCampaign?.id || null,
        lang,
        cre_name: creName || "Sefali",
      });
      setSavedMsg("Logged as WhatsApp Sent!");
      const refreshed = await api.vehicleDetail(vehKey, activeCampaign?.id);
      setData(refreshed);
      if (onSaved) onSaved();
    } catch (err) {
      setSavedMsg(`Error: ${err.message}`);
    } finally {
      setWaLogging(false);
    }
  }

  return (
    <div className="fixed inset-0 z-40 bg-slate-900/40 flex justify-end" onClick={onClose}>
      <div
        className="w-full max-w-2xl bg-white h-full shadow-2xl overflow-y-auto flex flex-col"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="sticky top-0 z-10 bg-white border-b border-slate-200 px-5 py-4 flex items-start justify-between">
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-lg font-bold text-slate-900">
                {v?.reg_no || v?.chassis_no || vehKey}
              </h2>
              <BucketBadge bucket={v?.priority_bucket} />
              {v?.is_cng_ev_bus === 1 && (
                <span className="px-2 py-0.5 rounded bg-teal-100 text-teal-800 text-xs font-semibold">
                  CNG/EV/BUS → T8
                </span>
              )}
            </div>
            <div className="text-xs text-slate-500 mt-0.5">
              {v?.customer_name} • {v?.model} ({v?.platform} • {v?.obd_stage})
            </div>
          </div>
          <button onClick={onClose} className="p-1 rounded-lg text-slate-400 hover:bg-slate-100 hover:text-slate-700">
            <X className="w-5 h-5" />
          </button>
        </div>

        {loading ? (
          <div className="p-8 text-sm text-slate-500">Loading Vehicle 360° intelligence...</div>
        ) : !v ? (
          <div className="p-8 text-sm text-rose-600">Vehicle not found.</div>
        ) : (
          <div className="p-5 space-y-5">
            {/* Active Campaign Call Status Banner */}
            {(v.campaign_outcome || data.phone_campaign_history?.length > 0) && (
              <div className="p-3.5 rounded-xl border border-indigo-200 bg-indigo-50/60 space-y-1.5">
                <div className="flex items-center justify-between gap-2">
                  <div className="text-[11px] font-bold uppercase text-indigo-900">
                    Status in {activeCampaign?.name || "Active Campaign"}
                  </div>
                  <CallStatusBadge vehicle={v} />
                </div>
                {data.phone_campaign_history?.length > 0 && (
                  <div className="text-[11px] text-indigo-900/80 pt-1 border-t border-indigo-200/60 space-y-0.5">
                    {data.phone_campaign_history.slice(0, 3).map((ph) => (
                      <div key={ph.id}>
                        <b>{ph.outcome}</b> on {ph.sibling_reg_no || ph.veh_key} by {ph.cre_name} ({ph.call_date})
                        {ph.notes ? ` — "${ph.notes}"` : ""}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}

            {/* Key Metrics Strip */}
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              <div className="p-3 rounded-lg bg-slate-50 border border-slate-200">
                <div className="text-[11px] text-slate-500">6080 LTV</div>
                <div className="text-sm font-bold text-slate-900">{fmtINR(v.ltv_6080_inr)}</div>
                <div className="text-[11px] text-slate-500">{v.visits_6080} visits</div>
              </div>
              <div className="p-3 rounded-lg bg-slate-50 border border-slate-200">
                <div className="text-[11px] text-slate-500">Est. Ticket</div>
                <div className="text-sm font-bold text-indigo-700">{fmtINR(v.est_ticket_inr)}</div>
                <div className="text-[11px] text-slate-500">Risk {v.revenue_at_risk_score}/100</div>
              </div>
              <div className="p-3 rounded-lg bg-slate-50 border border-slate-200">
                <div className="text-[11px] text-slate-500">Projected Odo</div>
                <div className="text-sm font-bold text-slate-900">
                  {fmtNum(v.projected_odo)} {v.mileage_unit}
                </div>
                <div className="text-[11px] text-slate-500">{v.km_per_day} km/day</div>
              </div>
              <div className="p-3 rounded-lg bg-slate-50 border border-slate-200">
                <div className="text-[11px] text-slate-500">25km Corridor</div>
                <div className="text-sm font-bold text-slate-900">{v.days_25km_1y} days/yr</div>
                <div className="text-[11px] text-slate-500">{v.instances_25km_1y} GPS pings</div>
              </div>
            </div>

            {/* Contacts & Blacklist Controls */}
            <div className="p-4 rounded-xl border border-slate-200 bg-slate-50/70 space-y-2">
              <div className="text-xs font-semibold text-slate-700 uppercase tracking-wide">Verified Contacts (Owner-Wins)</div>
              <div className="flex flex-wrap items-center gap-4">
                <div className="flex items-center gap-2">
                  <Phone className="w-4 h-4 text-indigo-600" />
                  <span className="text-xs text-slate-500">Owner:</span>
                  {v.owner_phone ? (
                    <>
                      <a href={`tel:+${v.owner_phone}`} className="text-sm font-mono font-semibold text-indigo-700 hover:underline">
                        +{v.owner_phone}
                      </a>
                      <button
                        onClick={() => handleBlockPhone(v.owner_phone)}
                        className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-rose-50 text-rose-700 border border-rose-200 text-[11px] hover:bg-rose-100"
                      >
                        <ShieldBan className="w-3 h-3" /> Blacklist
                      </button>
                    </>
                  ) : (
                    <span className="text-xs text-slate-400">None / Blacklisted</span>
                  )}
                </div>

                <div className="flex items-center gap-2">
                  <Phone className="w-4 h-4 text-slate-500" />
                  <span className="text-xs text-slate-500">Driver:</span>
                  {v.driver_phone ? (
                    <>
                      <a href={`tel:+${v.driver_phone}`} className="text-sm font-mono font-medium text-slate-800 hover:underline">
                        +{v.driver_phone}
                      </a>
                      <button
                        onClick={() => handleBlockPhone(v.driver_phone)}
                        className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-rose-50 text-rose-700 border border-rose-200 text-[11px] hover:bg-rose-100"
                      >
                        <ShieldBan className="w-3 h-3" /> Blacklist
                      </button>
                    </>
                  ) : (
                    <span className="text-xs text-slate-400">None</span>
                  )}
                </div>
              </div>
              {v.action_reason && (
                <div className="text-xs text-slate-700 pt-1">
                  <span className="font-semibold">Trigger:</span> {v.action_reason}
                </div>
              )}
            </div>

            {/* VECV BI SRM Lead Card */}
            {data.srm_leads?.length > 0 && (
              <div className="p-4 rounded-xl border border-amber-200 bg-amber-50/50 space-y-2">
                <div className="flex items-center justify-between">
                  <div className="text-xs font-bold text-amber-950 uppercase">
                    VECV BI SRM Leads ({data.srm_leads.length})
                  </div>
                  {data.srm_leads[0].booking_taken === 1 && data.srm_leads[0].converted !== 1 && (
                    <span className="px-2 py-0.5 rounded bg-amber-200 text-amber-950 text-[10px] font-bold">
                      BOOKED NO-SHOW
                    </span>
                  )}
                </div>
                <div className="space-y-1.5">
                  {data.srm_leads.map((sl) => (
                    <div key={sl.srm_key} className="bg-white p-2.5 rounded-lg border border-amber-200/70 text-xs space-y-0.5">
                      <div className="flex flex-wrap justify-between gap-2">
                        <span className="font-semibold text-slate-900">
                          {sl.cal_month} • {sl.process_type || sl.service_type || "SRM"}
                        </span>
                        <span className="font-semibold text-indigo-700">{sl.lead_status || "Open"}</span>
                      </div>
                      <div className="text-[11px] text-slate-600">
                        Due: <b>{sl.service_due_dt || "—"}</b> | Call: {sl.last_call_status || "—"} ({sl.attempts || 0})
                        {sl.booking_id ? ` | Booking: ${sl.booking_id}` : ""}
                        {sl.jc_ro_no ? ` | JC/RO: ${sl.jc_ro_no}` : ""}
                      </div>
                      <div className="text-[11px] text-slate-600">
                        Pan-India Last Service: <b>{sl.last_service_dt || "—"}</b>{" "}
                        {sl.last_service_km ? `(${fmtNum(sl.last_service_km)} km)` : ""}
                        {sl.lost_customer === 1 && <span className="ml-2 text-rose-700 font-bold">• LOST</span>}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Schedule & OEM Pre-Quote */}
            <div className="p-4 rounded-xl border border-slate-200 space-y-2">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-700 uppercase">
                  <Wrench className="w-4 h-4 text-indigo-600" /> Schedule & OEM Pre-Quote
                </div>
                <PMStatusBadge status={v.pm_status} />
              </div>
              <div className="grid grid-cols-2 gap-2 text-xs text-slate-600">
                <div>Last 6080 Visit: <b>{v.last_6080_visit_dt || "Never"}</b></div>
                <div>Last PM Date: <b>{v.last_pm_dt || "N/A"}</b> ({v.last_pm_odo ? `${fmtNum(v.last_pm_odo)} km` : "—"})</div>
                <div>
                  Predicted Next PM:{" "}
                  {v.pm_status === "Dormant (>2yr)" ? (
                    <b className="text-slate-500">Dormant (&gt;2yr — verify odo)</b>
                  ) : v.predicted_next_pm_dt && v.predicted_next_pm_dt <= todayIst && (v.pm_status === "Overdue / Slipping" || v.pm_status === "Truly Churned (<2yr)" || v.pm_status === "PM Due Window") ? (
                    <b className="text-rose-700">Due Now (Overdue)</b>
                  ) : (
                    <b>{v.predicted_next_pm_dt || "N/A"}</b>
                  )}
                </div>
                <div>Next Free Service: <b>{v.next_fs_stage || "Completed/N/A"}</b> {v.predicted_next_fs_dt ? `(${v.predicted_next_fs_dt})` : ""}</div>
              </div>
              {data.oem_quote_items?.length > 0 && (
                <div className="mt-2 border-t border-slate-100 pt-2">
                  <div className="text-[11px] font-semibold text-slate-500 mb-1">Recommended OEM Consumables Pre-Quote:</div>
                  <div className="grid grid-cols-2 gap-1.5">
                    {data.oem_quote_items.map((qi, idx) => (
                      <div key={idx} className="flex justify-between text-xs bg-slate-50 px-2.5 py-1.5 rounded border border-slate-100">
                        <span className="text-slate-700 truncate pr-2">{qi.item} ({qi.qty})</span>
                        <span className="font-semibold text-slate-900 shrink-0">{fmtINR(qi.est_inr)}</span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>

            {/* Compliant WhatsApp Composer */}
            {wa && (
              <div className="p-4 rounded-xl border border-emerald-200 bg-emerald-50/40 space-y-2.5">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-1.5 text-xs font-semibold text-emerald-900">
                    <MessageSquare className="w-4 h-4" /> Guardrail-Checked WhatsApp ({wa.template_code})
                  </div>
                  <div className="flex items-center gap-1.5 flex-wrap">
                    {data?.recommended_lang && (
                      <span
                        className="px-2 py-0.5 rounded-full bg-indigo-50 border border-indigo-200 text-indigo-800 text-[10px] font-semibold"
                        title="Auto-selected language based on RTO state, corporate signal, and name"
                      >
                        Auto: {data.recommended_lang.toUpperCase()} • {data.recommended_lang_reason}
                      </span>
                    )}
                    <div className="flex gap-1">
                      {["en", "bn", "hi"].map((l) => (
                        <button
                          key={l}
                          type="button"
                          onClick={() => setLang(l)}
                          className={`px-2 py-0.5 rounded text-xs font-semibold uppercase ${
                            lang === l ? "bg-emerald-700 text-white" : "bg-white text-slate-700 border border-slate-200"
                          }`}
                        >
                          {l}
                        </button>
                      ))}
                    </div>
                  </div>
                </div>
                <pre className="whitespace-pre-wrap text-xs text-slate-800 bg-white p-3 rounded-lg border border-emerald-100 font-sans">
                  {wa.text}
                </pre>
                <div className="flex flex-wrap gap-2">
                  <a
                    href={wa.wa_me_url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-600 text-white text-xs font-semibold hover:bg-emerald-700"
                  >
                    <ExternalLink className="w-3.5 h-3.5" /> Open in WhatsApp
                  </a>
                  <button
                    type="button"
                    onClick={handleCopyWa}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-white border border-slate-300 text-slate-700 text-xs font-semibold hover:bg-slate-50"
                  >
                    {waCopied ? "Copied!" : "Copy Text"}
                  </button>
                  {(v?.owner_phone || v?.driver_phone) && (
                    <button
                      type="button"
                      disabled={waLogging}
                      onClick={() => handleLogWaSent()}
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-teal-50 border border-teal-300 text-teal-800 text-xs font-semibold hover:bg-teal-100 disabled:opacity-50"
                    >
                      <CheckCircle2 className="w-3.5 h-3.5" /> {waLogging ? "Logging..." : "Log as WA Sent"}
                    </button>
                  )}
                  {waT5 && (
                    <a
                      href={waT5.wa_me_url}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-white border border-emerald-300 text-emerald-800 text-xs font-semibold hover:bg-emerald-50"
                    >
                      <ExternalLink className="w-3.5 h-3.5" /> T5 Maps + Offer Card
                    </a>
                  )}
                </div>
              </div>
            )}

            {/* 1-Tap Disposition Logging */}
            <form onSubmit={handleSaveDisp} className="p-4 rounded-xl border border-indigo-200 bg-indigo-50/40 space-y-3">
              <div className="text-xs font-semibold text-indigo-900 uppercase">1-Tap CRE Disposition Log</div>
              {data.outreach_history?.[0]?.outcome?.startsWith("Servicing Elsewhere") && (
                <div className="p-2.5 rounded-lg bg-amber-50 border border-amber-200 text-xs text-amber-900">
                  <b>Objection-Aware Pitch Hint:</b> Last call noted{" "}
                  <i>{data.outreach_history[0].competitor_name || data.outreach_history[0].outcome}</i>. Emphasize{" "}
                  <b>Free Checkup + 5% Parts & 10% Labor discount</b> and direct NH-116 Talivata bay slot priority.
                </div>
              )}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                <div>
                  <label className="block text-[11px] font-medium text-slate-600 mb-0.5">CRE / Advisor</label>
                  <select value={creName} onChange={(e) => setCreName(e.target.value)} className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs bg-white">
                    {(cres.length ? cres : ["Sefali", "Mukesh", "Dinesh"]).map((c) => (
                      <option key={c} value={c}>{c}</option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-[11px] font-medium text-slate-600 mb-0.5">Outcome</label>
                  <select value={outcome} onChange={(e) => setOutcome(e.target.value)} className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs bg-white">
                    {OUTCOMES.map((o) => (
                      <option key={o} value={o}>{o}</option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-[11px] font-medium text-slate-600 mb-0.5">Actual Odometer Reported</label>
                  <input
                    type="number"
                    placeholder="e.g. 118500"
                    value={odo}
                    onChange={(e) => setOdo(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs bg-white"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-medium text-slate-600 mb-0.5">Callback / Booking Date</label>
                  <input
                    type="date"
                    value={cbDate}
                    onChange={(e) => setCbDate(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs bg-white"
                  />
                </div>
              </div>
              {outcome.startsWith("Servicing Elsewhere") && (
                <input
                  type="text"
                  placeholder="Reason (Price / TAT / Parts Wait / Distance)"
                  value={competitor}
                  onChange={(e) => setCompetitor(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs bg-white"
                />
              )}
              <input
                type="text"
                placeholder="Quick call notes..."
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs bg-white"
              />
              <div className="flex items-center justify-between">
                {savedMsg ? (
                  <span className="inline-flex items-center gap-1 text-xs font-semibold text-emerald-700">
                    <CheckCircle2 className="w-3.5 h-3.5" /> {savedMsg}
                  </span>
                ) : (
                  <span className="text-[11px] text-slate-500">Auto-attributes conversion if JC opens in 45 days</span>
                )}
                <button
                  type="submit"
                  disabled={saving}
                  className="px-4 py-1.5 rounded-lg bg-indigo-600 text-white text-xs font-semibold hover:bg-indigo-700 disabled:opacity-50"
                >
                  {saving ? "Saving..." : "Save Disposition"}
                </button>
              </div>
            </form>

            {/* Item Report Job & Parts History */}
            {data.recent_item_lines?.length > 0 && (
              <div>
                <div className="text-xs font-semibold text-slate-700 uppercase mb-2">
                  Item Report History (Last {data.recent_item_lines.length} Lines)
                </div>
                <div className="border border-slate-200 rounded-lg overflow-hidden max-h-56 overflow-y-auto">
                  <table className="w-full text-xs">
                    <thead className="bg-slate-50 text-slate-600 sticky top-0">
                      <tr>
                        <th className="text-left px-2.5 py-1.5">Date / JC</th>
                        <th className="text-left px-2.5 py-1.5">Type</th>
                        <th className="text-left px-2.5 py-1.5">Job / Material</th>
                        <th className="text-right px-2.5 py-1.5">Net ₹</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {data.recent_item_lines.map((ln, idx) => (
                        <tr key={idx}>
                          <td className="px-2.5 py-1.5 whitespace-nowrap">
                            <div>{ln.jc_invoice_dt}</div>
                            <div className="text-[10px] text-slate-400">{ln.jc_no}</div>
                          </td>
                          <td className="px-2.5 py-1.5 text-slate-600">{ln.order_type_desc}</td>
                          <td className="px-2.5 py-1.5">
                            <div className="font-medium text-slate-800">{ln.material_desc || ln.job_desc}</div>
                            <div className="text-[10px] text-slate-400">{ln.aggregate_name} • Odo {fmtNum(ln.odometer)}</div>
                          </td>
                          <td className="px-2.5 py-1.5 text-right font-mono">{fmtINR(ln.net_val_wo_tax)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}

            {/* Outreach Log */}
            {data.outreach_history?.length > 0 && (
              <div>
                <div className="text-xs font-semibold text-slate-700 uppercase mb-2">CRE Call History</div>
                <div className="space-y-1.5">
                  {data.outreach_history.map((oh) => (
                    <div key={oh.id} className="text-xs p-2.5 rounded-lg bg-slate-50 border border-slate-200 flex justify-between">
                      <div>
                        <span className="font-semibold text-slate-800">{oh.outcome}</span> by {oh.cre_name} ({oh.call_date})
                        {oh.notes && <div className="text-slate-500 mt-0.5">{oh.notes}</div>}
                      </div>
                      {oh.verified_conversion_jc_no && (
                        <span className="px-2 py-0.5 rounded bg-emerald-100 text-emerald-800 font-semibold h-fit">
                          Converted {oh.verified_conversion_jc_no} ({fmtINR(oh.recovered_revenue_inr)})
                        </span>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
