import React, { useEffect, useState } from "react";
import { Copy, Check, ExternalLink, Download, ShieldCheck } from "lucide-react";
import { api } from "../api";

export default function WhatsAppReportPage({ istLock, refreshTick, activeCampaign }) {
  const [reportDate, setReportDate] = useState(
    istLock?.ist_date || new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date())
  );
  const [mode, setMode] = useState("detailed");
  const [bossPhone, setBossPhone] = useState("");
  const [report, setReport] = useState(null);
  const [copied, setCopied] = useState(false);

  const [expBucket, setExpBucket] = useState("ALL");
  const [expLang, setExpLang] = useState("en");

  useEffect(() => {
    api
      .dailyWhatsAppReport({
        report_date: reportDate,
        mode,
        recipient_phone: bossPhone,
        ...(activeCampaign?.id ? { campaign_id: activeCampaign.id } : {}),
      })
      .then(setReport);
  }, [reportDate, mode, bossPhone, refreshTick, activeCampaign?.id]);

  function handleCopy() {
    if (!report?.text) return;
    navigator.clipboard.writeText(report.text);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  }

  return (
    <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
      {/* Daily Higher-Authority WhatsApp Report */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-sm p-5 space-y-4">
        <div className="flex items-center justify-between">
          <div>
            <h3 className="text-base font-bold text-slate-900">Daily Higher-Authority WhatsApp Report</h3>
            <p className="text-xs text-slate-500">One-click executive brief for Management / Dealer Principal</p>
          </div>
          <span className="px-2.5 py-1 rounded-full bg-emerald-100 text-emerald-800 text-xs font-semibold">Live DB</span>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
          <div>
            <label className="block text-[11px] font-semibold text-slate-600 mb-1">Report Date</label>
            <input type="date" value={reportDate} onChange={(e) => setReportDate(e.target.value)} className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs" />
          </div>
          <div>
            <label className="block text-[11px] font-semibold text-slate-600 mb-1">Format</label>
            <select value={mode} onChange={(e) => setMode(e.target.value)} className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs">
              <option value="compact">Compact (1-Screen Mobile)</option>
              <option value="detailed">Detailed (+ Top 3 VIPs)</option>
            </select>
          </div>
          <div>
            <label className="block text-[11px] font-semibold text-slate-600 mb-1">Authority WhatsApp (Opt.)</label>
            <input
              type="text"
              placeholder="e.g. 98300xxxxx"
              value={bossPhone}
              onChange={(e) => setBossPhone(e.target.value)}
              className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs"
            />
          </div>
        </div>

        <pre className="whitespace-pre-wrap bg-slate-900 text-slate-100 p-4 rounded-xl text-xs leading-relaxed font-sans max-h-[420px] overflow-y-auto">
          {report?.text || "Generating report..."}
        </pre>

        <div className="flex flex-wrap gap-2.5">
          <button
            onClick={handleCopy}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg border border-slate-300 bg-white text-slate-800 text-xs font-semibold hover:bg-slate-50"
          >
            {copied ? <Check className="w-4 h-4 text-emerald-600" /> : <Copy className="w-4 h-4" />}
            {copied ? "Copied!" : "Copy WhatsApp Text"}
          </button>
          {report?.wa_me_url && (
            <a
              href={report.wa_me_url}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-emerald-600 text-white text-xs font-semibold hover:bg-emerald-700"
            >
              <ExternalLink className="w-4 h-4" /> Send via WhatsApp Web / App
            </a>
          )}
        </div>
      </div>

      {/* WhatsApp Command Center CSV Exports */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-sm p-5 space-y-4">
        <div className="flex items-start justify-between gap-2">
          <div>
            <h3 className="text-base font-bold text-slate-900">WhatsApp Command Center CSV Exports</h3>
            <p className="text-xs text-slate-500">Zero Owner–Driver phone overlap • Strict T8 routing for CNG/EV/Bus</p>
          </div>
          <span className={`px-2.5 py-1 rounded-full text-xs font-semibold ${istLock?.is_open ? "bg-emerald-100 text-emerald-800" : "bg-amber-100 text-amber-800"}`}>
            {istLock?.status_label || "IST 09:00–20:00"}
          </span>
        </div>

        <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200 space-y-2 text-xs text-slate-700">
          <div className="font-semibold text-slate-900 flex items-center gap-1.5">
            <ShieldCheck className="w-4 h-4 text-emerald-600" /> Active Export Guardrails
          </div>
          <ul className="list-disc pl-5 space-y-1">
            <li>Excludes all active Blacklisted numbers, VECV OEM units, and B2B garages (`Kapoor`, `Future Auto`, `Shree Motors`).</li>
            <li>Enforces 12-digit Indian E.164 (`91XXXXXXXXXX`) and Owner-Wins deduplication.</li>
            <li>Automatically routes CNG, EV, and Bus vehicles to `T8` with zero AdBlue/DEF copy.</li>
            <li>Includes `Free Checkup + 5% off Parts & 10% off Labor` and Google Maps anchor (never `"pin"`, `"90-minute"`, or `"wheel alignment"`).</li>
          </ul>
        </div>

        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="block text-[11px] font-semibold text-slate-600 mb-1">Priority Bucket</label>
            <select value={expBucket} onChange={(e) => setExpBucket(e.target.value)} className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs">
              <option value="ALL">All Priority (P1–P5)</option>
              <option value="P1">P1: Ghosts & 6081 Defectors</option>
              <option value="P2">P2: Parts-Only Leakage</option>
              <option value="P3">P3: PM / Major Overhaul</option>
              <option value="P4">P4: Free Service OBDII</option>
              <option value="P5">P5: 25km Corridor Conquest</option>
            </select>
          </div>
          <div>
            <label className="block text-[11px] font-semibold text-slate-600 mb-1">Template Language</label>
            <select value={expLang} onChange={(e) => setExpLang(e.target.value)} className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs">
              <option value="en">English</option>
              <option value="bn">Bengali (বাংলা)</option>
              <option value="hi">Hindi (हिन्दी)</option>
            </select>
          </div>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-2">
          <a
            href={api.whatsappExportUrl("owners", expBucket, expLang)}
            className="flex items-center justify-center gap-2 px-4 py-3 rounded-xl bg-indigo-600 text-white text-xs font-semibold hover:bg-indigo-700"
          >
            <Download className="w-4 h-4" /> Download wa_fleet_owners.csv
          </a>
          <a
            href={api.whatsappExportUrl("drivers", expBucket, expLang)}
            className="flex items-center justify-center gap-2 px-4 py-3 rounded-xl bg-slate-800 text-white text-xs font-semibold hover:bg-slate-900"
          >
            <Download className="w-4 h-4" /> Download wa_drivers.csv
          </a>
        </div>
      </div>
    </div>
  );
}
