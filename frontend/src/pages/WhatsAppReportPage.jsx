import React, { useEffect, useState } from "react";
import {
  Copy,
  Check,
  ExternalLink,
  Download,
  ShieldCheck,
  Send,
  Tag,
  FileBarChart2,
  CheckCircle2,
  AlertTriangle,
  RotateCcw,
  Eye,
} from "lucide-react";
import { api, fmtINR } from "../api";

const TABS = [
  { id: "bulk", label: "Bulk Sender & Queue", icon: Send },
  { id: "offers", label: "Offer Editor", icon: Tag },
  { id: "reports", label: "Daily Boss Report & Full CSV", icon: FileBarChart2 },
];

export default function WhatsAppReportPage({ istLock, refreshTick, activeCampaign, currentUser, onUpdated }) {
  const [subTab, setSubTab] = useState(() => {
    try {
      const s = localStorage.getItem("crm_wa_subtab");
      return TABS.some((t) => t.id === s) ? s : "bulk";
    } catch (_) {
      return "bulk";
    }
  });

  function switchTab(id) {
    setSubTab(id);
    try {
      localStorage.setItem("crm_wa_subtab", id);
    } catch (_) {}
  }

  // --- Shared Offers State ---
  const [offersForm, setOffersForm] = useState({
    offer_en: "",
    offer_bn: "",
    offer_hi: "",
    validity_text: "",
    sender_name: "Sefali",
  });
  const [offerMeta, setOfferMeta] = useState({ defaults: null, effective_validity: "", campaign_name: "" });
  const [offerMsg, setOfferMsg] = useState("");
  const [offerSaving, setOfferSaving] = useState(false);
  const [previewLang, setPreviewLang] = useState("en");

  async function loadOffers() {
    try {
      const res = await api.getOffers(activeCampaign?.id);
      setOffersForm({
        offer_en: res.offer_en || "",
        offer_bn: res.offer_bn || "",
        offer_hi: res.offer_hi || "",
        validity_text: res.validity_text || "",
        sender_name: res.sender_name || "Sefali",
      });
      setOfferMeta({
        defaults: res.defaults || null,
        effective_validity: res.effective_validity || "",
        campaign_name: res.campaign_name || "",
      });
    } catch (_) {}
  }

  useEffect(() => {
    loadOffers();
  }, [activeCampaign?.id, refreshTick]);

  async function handleSaveOffers(e) {
    e.preventDefault();
    setOfferSaving(true);
    setOfferMsg("");
    try {
      const res = await api.saveOffers({
        ...offersForm,
        campaign_id: activeCampaign?.id || null,
      });
      setOfferMeta({
        defaults: res.offers?.defaults || offerMeta.defaults,
        effective_validity: res.offers?.effective_validity || "",
        campaign_name: res.offers?.campaign_name || "",
      });
      setOfferMsg("Offers saved & guardrail-verified! All WhatsApp templates, CSV exports, and previews are updated.");
      if (onUpdated) onUpdated();
    } catch (err) {
      setOfferMsg(`Error: ${err.message}`);
    } finally {
      setOfferSaving(false);
    }
  }

  function handleResetOffers() {
    if (!offerMeta.defaults) return;
    setOffersForm({ ...offerMeta.defaults });
    setOfferMsg("");
  }

  // --- Bulk Sender State ---
  const [bSource, setBSource] = useState("pm_major");
  const [bBucket, setBBucket] = useState("ALL");
  const [bFocus, setBFocus] = useState(activeCampaign?.focus || "pm_major");
  const [bQueueType, setBQueueType] = useState("owners");
  const [bLang, setBLang] = useState("auto");
  const [bLimit, setBLimit] = useState(50);
  const [bSkipSent, setBSkipSent] = useState(true);
  const [bulkData, setBulkData] = useState({ items: [], count: 0, skipped_already_sent: 0, ist_lock: null });
  const [bulkLoading, setBulkLoading] = useState(false);
  const [selectedKeys, setSelectedKeys] = useState(new Set());
  const [sessionSent, setSessionSent] = useState(new Set());
  const [expandedKey, setExpandedKey] = useState(null);
  const [bulkToast, setBulkToast] = useState("");
  const [copiedKey, setCopiedKey] = useState("");

  async function loadBulkQueue() {
    setBulkLoading(true);
    try {
      const params = {
        source: bSource,
        bucket: bBucket,
        focus: bFocus,
        queue_type: bQueueType,
        lang: bLang,
        limit: String(bLimit),
        skip_already_sent: String(bSkipSent),
        ...(activeCampaign?.id ? { campaign_id: String(activeCampaign.id) } : {}),
        ...(activeCampaign?.start_date ? { start_date: activeCampaign.start_date } : {}),
        ...(activeCampaign?.end_date ? { end_date: activeCampaign.end_date } : {}),
      };
      const res = await api.bulkWhatsappQueue(params);
      setBulkData(res);
      setSelectedKeys(new Set());
    } finally {
      setBulkLoading(false);
    }
  }

  useEffect(() => {
    if (subTab === "bulk") {
      loadBulkQueue();
    }
  }, [subTab, bSource, bBucket, bFocus, bQueueType, bLang, bLimit, bSkipSent, activeCampaign?.id, refreshTick]);

  const bulkParams = {
    source: bSource,
    bucket: bBucket,
    focus: bFocus,
    queue_type: bQueueType,
    lang: bLang,
    limit: String(bLimit),
    skip_already_sent: String(bSkipSent),
    ...(activeCampaign?.id ? { campaign_id: String(activeCampaign.id) } : {}),
    ...(activeCampaign?.start_date ? { start_date: activeCampaign.start_date } : {}),
    ...(activeCampaign?.end_date ? { end_date: activeCampaign.end_date } : {}),
  };

  function showBulkToast(msg) {
    setBulkToast(msg);
    setTimeout(() => setBulkToast(""), 3000);
  }

  async function sendOneRow(item) {
    // Open WhatsApp Web/App in one reused tab so browser stays tidy during rapid sending
    window.open(item.wa_me_url, "deshpriya_wa_bulk");
    try {
      await api.logBulkWhatsapp({
        items: [{
          veh_key: item.veh_key,
          phone_e164: item.phone_e164,
          bucket: item.priority_bucket,
          template_code: item.template_code,
          lang: item.lang || bLang,
        }],
        campaign_id: activeCampaign?.id || null,
        lang: item.lang || bLang,
        cre_name: (currentUser?.display_name || "Sefali").replace(/\s*\([^)]*\)\s*$/, "").trim() || "Sefali",
      });
      setSessionSent((prev) => new Set(prev).add(item.phone_e164));
      showBulkToast(`Opened WhatsApp & logged sent for ${item.reg_no || item.customer_name}`);
    } catch (err) {
      showBulkToast(`Opened WA (log failed: ${err.message})`);
    }
  }

  function handleSendNext() {
    const nextItem = (bulkData.items || []).find(
      (it) => !it.already_sent && !sessionSent.has(it.phone_e164)
    );
    if (!nextItem) {
      showBulkToast("All contacts in this batch have already been sent!");
      return;
    }
    sendOneRow(nextItem);
  }

  async function handleMarkSelectedSent() {
    const chosen = (bulkData.items || []).filter((it) => selectedKeys.has(it.phone_e164));
    if (!chosen.length) return;
    try {
      const res = await api.logBulkWhatsapp({
        items: chosen.map((it) => ({
          veh_key: it.veh_key,
          phone_e164: it.phone_e164,
          bucket: it.priority_bucket,
          template_code: it.template_code,
          lang: it.lang || bLang,
        })),
        campaign_id: activeCampaign?.id || null,
        lang: bLang,
        cre_name: (currentUser?.display_name || "Sefali").replace(/\s*\([^)]*\)\s*$/, "").trim() || "Sefali",
      });
      setSessionSent((prev) => {
        const next = new Set(prev);
        chosen.forEach((it) => next.add(it.phone_e164));
        return next;
      });
      setSelectedKeys(new Set());
      showBulkToast(`Marked ${res.logged} contacts as WhatsApp Sent.`);
      if (onUpdated) onUpdated();
    } catch (err) {
      showBulkToast(`Error: ${err.message}`);
    }
  }

  async function handleCopyAllNumbers() {
    const nums = (bulkData.items || []).map((it) => it.phone_e164).join("\n");
    if (!nums) return;
    try {
      await navigator.clipboard.writeText(nums);
      showBulkToast(`Copied ${bulkData.items.length} E.164 numbers to clipboard.`);
    } catch (_) {}
  }

  async function handleCopyMsg(it) {
    try {
      await navigator.clipboard.writeText(it.message_text);
      setCopiedKey(it.phone_e164);
      setTimeout(() => setCopiedKey(""), 1600);
    } catch (_) {}
  }

  function toggleAll() {
    if (selectedKeys.size === (bulkData.items || []).length) {
      setSelectedKeys(new Set());
    } else {
      setSelectedKeys(new Set((bulkData.items || []).map((it) => it.phone_e164)));
    }
  }

  function toggleOne(ph) {
    setSelectedKeys((prev) => {
      const next = new Set(prev);
      if (next.has(ph)) next.delete(ph);
      else next.add(ph);
      return next;
    });
  }

  const sentCount = (bulkData.items || []).filter(
    (it) => it.already_sent || sessionSent.has(it.phone_e164)
  ).length;
  const activeLock = bulkData.ist_lock || istLock;

  // --- Daily Boss Report State ---
  const [reportDate, setReportDate] = useState(
    istLock?.ist_date || new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date())
  );
  const [mode, setMode] = useState("detailed");
  const [bossPhone, setBossPhone] = useState("");
  const [report, setReport] = useState(null);
  const [copied, setCopied] = useState(false);

  const [expBucket, setExpBucket] = useState("ALL");
  const [expLang, setExpLang] = useState("auto");

  useEffect(() => {
    if (subTab !== "reports") return;
    api
      .dailyWhatsAppReport({
        report_date: reportDate,
        mode,
        recipient_phone: bossPhone,
        ...(activeCampaign?.id ? { campaign_id: activeCampaign.id } : {}),
      })
      .then(setReport);
  }, [subTab, reportDate, mode, bossPhone, refreshTick, activeCampaign?.id]);

  function handleCopyReport() {
    if (!report?.text) return;
    navigator.clipboard.writeText(report.text);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  }

  const sampleOfferText =
    previewLang === "bn" ? offersForm.offer_bn : previewLang === "hi" ? offersForm.offer_hi : offersForm.offer_en;
  const sampleValText = offersForm.validity_text || offerMeta.effective_validity || "";

  return (
    <div className="space-y-5">
      {/* Sub-Tabs */}
      <div className="flex flex-wrap gap-2">
        {TABS.map((t) => {
          const Icon = t.icon;
          const active = subTab === t.id;
          return (
            <button
              key={t.id}
              onClick={() => switchTab(t.id)}
              className={`inline-flex items-center gap-2 px-4 py-2 rounded-xl text-xs font-semibold border transition ${
                active
                  ? "bg-emerald-700 text-white border-emerald-700 shadow-sm"
                  : "bg-white text-slate-700 border-slate-200 hover:bg-slate-50"
              }`}
            >
              <Icon className="w-4 h-4" />
              {t.label}
            </button>
          );
        })}
      </div>

      {/* TAB 1: BULK SENDER & QUEUE */}
      {subTab === "bulk" && (
        <div className="space-y-4">
          {activeLock && !activeLock.is_open && (
            <div className="p-3 rounded-xl bg-amber-50 border border-amber-200 text-amber-900 text-xs flex items-center gap-2 font-medium">
              <AlertTriangle className="w-4 h-4 shrink-0" />
              Outside IST outreach window (09:00–20:00 IST). Prepare CSV exports now, and avoid sending customer WhatsApp messages until 09:00 AM IST.
            </div>
          )}

          {/* Filters */}
          <div className="bg-white p-4 rounded-xl border border-slate-200 shadow-sm flex flex-wrap items-end gap-3">
            <div>
              <label className="block text-[11px] font-semibold text-slate-600 mb-1">Audience Source</label>
              <select value={bSource} onChange={(e) => setBSource(e.target.value)} className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs">
                <option value="pm_major">Paid PM & Major Overhaul (Excl. FS)</option>
                <option value="campaign_optimizer">Active Campaign Optimizer</option>
                <option value="bucket">Priority Bucket (P1–P5)</option>
                <option value="next_fs">Predictable Free Service (FS-1/2/3)</option>
              </select>
            </div>

            {bSource === "bucket" && (
              <div>
                <label className="block text-[11px] font-semibold text-slate-600 mb-1">Bucket</label>
                <select value={bBucket} onChange={(e) => setBBucket(e.target.value)} className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs">
                  <option value="ALL">All (P1–P5)</option>
                  <option value="P1">P1: Ghosts & 6081 Defectors</option>
                  <option value="P2">P2: Parts Leakage</option>
                  <option value="P3">P3: PM / Major / Walkaway</option>
                  <option value="P4">P4: Free Service</option>
                  <option value="P5">P5: 25km Conquest</option>
                </select>
              </div>
            )}

            {bSource === "campaign_optimizer" && (
              <div>
                <label className="block text-[11px] font-semibold text-slate-600 mb-1">Optimizer Focus</label>
                <select value={bFocus} onChange={(e) => setBFocus(e.target.value)} className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs">
                  <option value="balanced">Balanced (Max Conv)</option>
                  <option value="retention">Retention + Parts (P1–P3)</option>
                  <option value="pm_major">Paid PM & Major (Excl. FS)</option>
                  <option value="fs_conquest">FS + 25km Conquest (P4–P5)</option>
                </select>
              </div>
            )}

            <div>
              <label className="block text-[11px] font-semibold text-slate-600 mb-1">Recipient Role</label>
              <select value={bQueueType} onChange={(e) => setBQueueType(e.target.value)} className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs">
                <option value="owners">Owners (Owner-Wins)</option>
                <option value="drivers">Drivers (Zero Overlap)</option>
              </select>
            </div>

            <div>
              <label className="block text-[11px] font-semibold text-slate-600 mb-1">Language</label>
              <select value={bLang} onChange={(e) => setBLang(e.target.value)} className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs">
                <option value="auto">Auto (Smart EN/BN/HI)</option>
                <option value="en">English</option>
                <option value="bn">Bengali (বাংলা)</option>
                <option value="hi">Hindi (हिन्दी)</option>
              </select>
            </div>

            <div>
              <label className="block text-[11px] font-semibold text-slate-600 mb-1">Batch Size</label>
              <select value={bLimit} onChange={(e) => setBLimit(Number(e.target.value))} className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs">
                <option value={20}>20</option>
                <option value={50}>50</option>
                <option value={100}>100</option>
                <option value={200}>200</option>
              </select>
            </div>

            <label className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border border-slate-200 text-xs font-medium cursor-pointer">
              <input type="checkbox" checked={bSkipSent} onChange={(e) => setBSkipSent(e.target.checked)} />
              Skip already WA-sent/booked
            </label>
          </div>

          {/* Bulk Action Bar */}
          <div className="bg-emerald-50/70 border border-emerald-200 rounded-xl p-4 flex flex-wrap items-center justify-between gap-3">
            <div className="space-y-0.5">
              <div className="text-xs font-bold text-emerald-950">
                Zero-Reply Broadcast Batch: {sentCount} / {bulkData.count || 0} Sent
                {bulkData.skipped_already_sent > 0 && (
                  <span className="ml-2 text-emerald-700 font-normal">({bulkData.skipped_already_sent} skipped as already sent/booked)</span>
                )}
              </div>
              <div className="text-[11px] text-emerald-800">
                Every message includes the vehicle no, active offer, Google Maps link, direct call number, and a no-reply-needed action footer.
                {bLang === "auto" && bulkData.lang_breakdown && (
                  <span className="ml-2 font-semibold text-emerald-950">
                    • Auto Mix: BN {bulkData.lang_breakdown.bn || 0} | HI {bulkData.lang_breakdown.hi || 0} | EN {bulkData.lang_breakdown.en || 0}
                  </span>
                )}
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <button
                onClick={handleSendNext}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-emerald-600 text-white text-xs font-semibold hover:bg-emerald-700 shadow-sm"
              >
                <Send className="w-3.5 h-3.5" /> Send Next via WhatsApp
              </button>
              {selectedKeys.size > 0 && (
                <button
                  onClick={handleMarkSelectedSent}
                  className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-teal-700 text-white text-xs font-semibold hover:bg-teal-800"
                >
                  <CheckCircle2 className="w-3.5 h-3.5" /> Mark {selectedKeys.size} Sent
                </button>
              )}
              <button
                onClick={handleCopyAllNumbers}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-white border border-slate-300 text-slate-700 text-xs font-semibold hover:bg-slate-50"
              >
                <Copy className="w-3.5 h-3.5" /> Copy All Numbers
              </button>
              <a
                href={api.bulkWhatsappCsvUrl(bulkParams)}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-indigo-600 text-white text-xs font-semibold hover:bg-indigo-700"
              >
                <Download className="w-3.5 h-3.5" /> Bulk CSV
              </a>
            </div>
          </div>

          {bulkToast && (
            <div className="px-4 py-2 rounded-lg bg-slate-900 text-white text-xs font-medium">{bulkToast}</div>
          )}

          {/* Queue Table */}
          <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 text-slate-600 border-b border-slate-200">
                <tr>
                  <th className="px-3 py-2.5 w-8">
                    <input
                      type="checkbox"
                      checked={bulkData.items?.length > 0 && selectedKeys.size === bulkData.items.length}
                      onChange={toggleAll}
                    />
                  </th>
                  <th className="px-3 py-2.5">Vehicle / Customer</th>
                  <th className="px-3 py-2.5">Phone ({bQueueType === "owners" ? "Owner" : "Driver"})</th>
                  <th className="px-3 py-2.5">Template</th>
                  <th className="px-3 py-2.5 text-right">Est Ticket</th>
                  <th className="px-3 py-2.5">Status</th>
                  <th className="px-3 py-2.5 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {bulkLoading ? (
                  <tr><td colSpan={7} className="p-6 text-center text-slate-500">Preparing deduplicated WhatsApp batch...</td></tr>
                ) : (bulkData.items || []).length === 0 ? (
                  <tr><td colSpan={7} className="p-6 text-center text-slate-500">No unsent contacts match this filter.</td></tr>
                ) : (
                  (bulkData.items || []).map((it) => {
                    const isSent = it.already_sent || sessionSent.has(it.phone_e164);
                    const isExpanded = expandedKey === it.phone_e164;
                    return (
                      <React.Fragment key={it.phone_e164}>
                        <tr className={isSent ? "bg-emerald-50/40" : "hover:bg-slate-50"}>
                          <td className="px-3 py-2.5">
                            <input
                              type="checkbox"
                              checked={selectedKeys.has(it.phone_e164)}
                              onChange={() => toggleOne(it.phone_e164)}
                            />
                          </td>
                          <td className="px-3 py-2.5">
                            <div className="font-semibold text-slate-900">
                              {it.reg_no || it.chassis_no}{" "}
                              {it.priority_bucket && (
                                <span className="ml-1 px-1.5 py-0.5 rounded bg-slate-100 text-[10px] text-slate-700">{it.priority_bucket}</span>
                              )}
                            </div>
                            <div className="text-[11px] text-slate-500 truncate max-w-[230px]">
                              {it.customer_name} • {it.model}
                            </div>
                          </td>
                          <td className="px-3 py-2.5 font-mono text-slate-800 whitespace-nowrap">+{it.phone_e164}</td>
                          <td className="px-3 py-2.5">
                            <div className="flex items-center gap-1 flex-wrap">
                              <span className={`px-2 py-0.5 rounded text-[11px] font-semibold ${it.is_cng_ev_bus ? "bg-teal-100 text-teal-800" : "bg-indigo-50 text-indigo-800"}`}>
                                {it.template_code}
                              </span>
                              {it.lang && (
                                <span
                                  className={`px-1.5 py-0.5 rounded text-[10px] font-bold uppercase ${
                                    it.lang === "bn"
                                      ? "bg-amber-100 text-amber-800"
                                      : it.lang === "hi"
                                      ? "bg-orange-100 text-orange-800"
                                      : "bg-sky-100 text-sky-800"
                                  }`}
                                  title={it.lang_reason || "Auto-selected"}
                                >
                                  {it.lang}
                                </span>
                              )}
                            </div>
                          </td>
                          <td className="px-3 py-2.5 text-right font-semibold text-slate-700">{fmtINR(it.est_ticket_inr)}</td>
                          <td className="px-3 py-2.5">
                            {isSent ? (
                              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-teal-100 text-teal-800 text-[11px] font-semibold">
                                <CheckCircle2 className="w-3 h-3" /> Sent
                              </span>
                            ) : (
                              <span className="text-slate-400">Ready</span>
                            )}
                          </td>
                          <td className="px-3 py-2.5 text-right whitespace-nowrap">
                            <div className="inline-flex items-center gap-1.5">
                              <button
                                onClick={() => setExpandedKey(isExpanded ? null : it.phone_e164)}
                                className="px-2 py-1 rounded border border-slate-200 text-slate-600 hover:bg-slate-100"
                                title="Preview message"
                              >
                                <Eye className="w-3.5 h-3.5" />
                              </button>
                              <button
                                onClick={() => handleCopyMsg(it)}
                                className="px-2 py-1 rounded border border-slate-200 text-slate-700 hover:bg-slate-100"
                                title="Copy message text"
                              >
                                {copiedKey === it.phone_e164 ? <Check className="w-3.5 h-3.5 text-emerald-600" /> : <Copy className="w-3.5 h-3.5" />}
                              </button>
                              <button
                                onClick={() => sendOneRow(it)}
                                className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-emerald-600 text-white font-semibold hover:bg-emerald-700"
                              >
                                <ExternalLink className="w-3 h-3" /> Send WA
                              </button>
                            </div>
                          </td>
                        </tr>
                        {isExpanded && (
                          <tr className="bg-slate-50">
                            <td colSpan={7} className="px-5 py-3">
                              <pre className="whitespace-pre-wrap text-xs bg-white p-3 rounded-lg border border-slate-200 font-sans text-slate-800">
                                {it.message_text}
                              </pre>
                            </td>
                          </tr>
                        )}
                      </React.Fragment>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* TAB 2: OFFER EDITOR */}
      {subTab === "offers" && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          <form onSubmit={handleSaveOffers} className="bg-white rounded-xl border border-slate-200 shadow-sm p-5 space-y-4">
            <div className="flex items-start justify-between gap-2">
              <div>
                <h3 className="text-base font-bold text-slate-900">Live WhatsApp Offer Editor</h3>
                <p className="text-xs text-slate-500">
                  Changes apply immediately to all Bulk Queues, CSV exports, and Vehicle 360° WhatsApp previews (auto-synced to Neon).
                </p>
              </div>
              <button
                type="button"
                onClick={handleResetOffers}
                className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-200 text-xs text-slate-600 hover:bg-slate-50"
              >
                <RotateCcw className="w-3.5 h-3.5" /> Reset Default
              </button>
            </div>

            <div className="space-y-3">
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">English Offer Line</label>
                <textarea
                  rows={2}
                  required
                  value={offersForm.offer_en}
                  onChange={(e) => setOffersForm({ ...offersForm, offer_en: e.target.value })}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">Bengali Offer Line (বাংলা)</label>
                <textarea
                  rows={2}
                  required
                  value={offersForm.offer_bn}
                  onChange={(e) => setOffersForm({ ...offersForm, offer_bn: e.target.value })}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">Hindi Offer Line (हिन्दी)</label>
                <textarea
                  rows={2}
                  required
                  value={offersForm.offer_hi}
                  onChange={(e) => setOffersForm({ ...offersForm, offer_hi: e.target.value })}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                />
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">Validity Date / Note (Optional)</label>
                  <input
                    type="text"
                    placeholder={offerMeta.effective_validity ? `Auto: ${offerMeta.effective_validity}` : "e.g. 31 Dec 2026"}
                    value={offersForm.validity_text}
                    onChange={(e) => setOffersForm({ ...offersForm, validity_text: e.target.value })}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                  />
                  <div className="text-[10px] text-slate-400 mt-0.5">
                    Leave blank to auto-use active campaign cutoff date.
                  </div>
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">CRE Sender Name</label>
                  <input
                    type="text"
                    value={offersForm.sender_name}
                    onChange={(e) => setOffersForm({ ...offersForm, sender_name: e.target.value })}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                  />
                </div>
              </div>
            </div>

            <div className="p-3 rounded-lg bg-slate-50 border border-slate-200 text-[11px] text-slate-600 flex items-start gap-2">
              <ShieldCheck className="w-4 h-4 text-emerald-600 shrink-0 mt-0.5" />
              <span>
                Compliance guardrails stay enforced automatically: blocks forbidden terms (<code>"90-minute"</code>, <code>"pin"</code>, <code>"wheel alignment"</code>, <code>"silverline"</code>) and blocks AdBlue/DEF inside global offers so CNG/EV/Bus <code>T8</code> messages stay safe.
              </span>
            </div>

            {offerMsg && (
              <div className={`p-2.5 rounded-lg text-xs font-medium ${offerMsg.startsWith("Error") ? "bg-rose-50 text-rose-800 border border-rose-200" : "bg-emerald-50 text-emerald-800 border border-emerald-200"}`}>
                {offerMsg}
              </div>
            )}

            <button
              type="submit"
              disabled={offerSaving}
              className="w-full py-2.5 rounded-xl bg-emerald-600 text-white text-sm font-semibold hover:bg-emerald-700 disabled:opacity-50"
            >
              {offerSaving ? "Validating & Saving..." : "Save Offer Settings"}
            </button>
          </form>

          {/* Live Zero-Reply Preview */}
          <div className="bg-white rounded-xl border border-slate-200 shadow-sm p-5 space-y-4">
            <div className="flex items-center justify-between">
              <div>
                <h3 className="text-base font-bold text-slate-900">Live Zero-Reply Message Preview</h3>
                <p className="text-xs text-slate-500">How customers receive your offer without needing to reply</p>
              </div>
              <div className="flex gap-1">
                {["en", "bn", "hi"].map((l) => (
                  <button
                    key={l}
                    type="button"
                    onClick={() => setPreviewLang(l)}
                    className={`px-2.5 py-1 rounded text-xs font-semibold uppercase ${
                      previewLang === l ? "bg-emerald-700 text-white" : "bg-slate-100 text-slate-700"
                    }`}
                  >
                    {l}
                  </button>
                ))}
              </div>
            </div>

            <div className="space-y-3">
              <div>
                <div className="text-[11px] font-bold text-slate-600 uppercase mb-1">Sample T1 — Paid PM & Major Overhaul</div>
                <pre className="whitespace-pre-wrap bg-emerald-50/70 border border-emerald-200 rounded-xl p-3.5 text-xs font-sans text-slate-900 leading-relaxed">
{previewLang === "bn"
  ? `*WB29C1872 — প্রিভেন্টিভ মেইনটেন্যান্স (PM) অ্যালার্ট*\nনমস্কার ABC Logistics, আইশার ট্রাকস অ্যান্ড বাসেস সার্ভিস - দেশপ্রিয়া ইঞ্জিনিয়ারিং থেকে ${offersForm.sender_name || "Sefali"} বলছি।\n\nআপনার PRO 6048 (~1,20,000 km) এখন সার্ভিসিংয়ের উপযুক্ত সময়ে রয়েছে।\n\n*বিশেষ সার্ভিস অফার:*\n• ${sampleOfferText}${sampleValText ? `\n• *মেয়াদ:* ${sampleValText} পর্যন্ত` : ""}\n\n*ঠিকানা:* NH-116 হাইওয়ে, তালিবাতা, নন্দকুমার\n*ম্যাপ:* https://maps.google.com/?q=22.1781784,87.932851\n*বুকিং:* +91 81700 39909 | *২৪×৭ হেল্পলাইন:* +91 81700 39914\n\n_রিপ্লাই দেওয়ার প্রয়োজন নেই — সরাসরি কল করুন বা ড্রাইভারকে ফরওয়ার্ড করে অগ্রাধিকার বে-তে সার্ভিস নিন।_`
  : previewLang === "hi"
  ? `*WB29C1872 — प्रिवेंटिव मेंटेनेंस (PM) अलर्ट*\nनमस्ते ABC Logistics, आयशर ट्रक्स एंड बसेस सर्विस - देशप्रिया इंजीनियरिंग से ${offersForm.sender_name || "Sefali"} बात कर रही हूँ।\n\nआपकी PRO 6048 (~1,20,000 km) सर्विसिंग के सही समय पर है।\n\n*विशेष सर्विस ऑफर:*\n• ${sampleOfferText}${sampleValText ? `\n• *वैधता:* ${sampleValText} तक` : ""}\n\n*पता:* NH-116 हाईवे, तालिवाता, नंदकुमार\n*मैप:* https://maps.google.com/?q=22.1781784,87.932851\n*बुकिंग:* +91 81700 39909 | *24×7 हेल्पलाइन:* +91 81700 39914\n\n_रिप्लाई करने की ज़रूरत नहीं — सीधे कॉल करें या यह मैसेज ड्राइवर को फॉरवर्ड कर प्राथमिकता बे में एंट्री पाएं।_`
  : `*WB29C1872 — Preventive Maintenance (PM) Due*\nNamaskar ABC Logistics, ${offersForm.sender_name || "Sefali"} from Eicher Trucks & Buses Service - Deshpriya Engineering.\n\nYour PRO 6048 (~1,20,000 km) is right in its scheduled PM window. Timely service prevents costly highway breakdowns and protects fuel economy.\n\n*Active Workshop Privilege:*\n• ${sampleOfferText}${sampleValText ? `\n• *Valid till:* ${sampleValText}` : ""}\n\n*Location:* NH-116 Highway, Talivata, Nandakumar\n*Maps:* https://maps.google.com/?q=22.1781784,87.932851\n*Booking:* +91 81700 39909 | *24x7 Helpline:* +91 81700 39914\n\n_No need to reply — tap to call +91 81700 39909 or forward this message to your driver for direct priority bay entry._`}
                </pre>
              </div>
              <div>
                <div className="text-[11px] font-bold text-slate-600 uppercase mb-1">Sample T4 — NH-116 Zero-Reply Conquest</div>
                <div className="text-xs text-slate-600 bg-slate-50 border border-slate-200 rounded-lg p-3">
                  Unlike the old message that waited for a reply before sending the map & offer, <b>T4 now delivers the full Offer, Highway Landmark, Google Maps Link, 24×7 Helpline, and Forward-to-Driver CTA immediately</b> on the very first touch.
                </div>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* TAB 3: DAILY BOSS REPORT & FULL CSV EXPORTS */}
      {subTab === "reports" && (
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
                onClick={handleCopyReport}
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
                <h3 className="text-base font-bold text-slate-900">Full Fleet Command Center CSV Exports</h3>
                <p className="text-xs text-slate-500">Zero Owner–Driver phone overlap • Uses live edited offers</p>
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
                <li>Injects your latest saved Offer, Google Maps link, and zero-reply footer across all templates.</li>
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
                  <option value="auto">Auto (Smart EN/BN/HI)</option>
                  <option value="en">English</option>
                  <option value="bn">Bengali (বাংলা)</option>
                  <option value="hi">Hindi (हिन्दी)</option>
                </select>
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-2">
              <a
                href={api.whatsappExportUrl("owners", expBucket, expLang, activeCampaign?.id)}
                className="flex items-center justify-center gap-2 px-4 py-3 rounded-xl bg-indigo-600 text-white text-xs font-semibold hover:bg-indigo-700"
              >
                <Download className="w-4 h-4" /> Download wa_fleet_owners.csv
              </a>
              <a
                href={api.whatsappExportUrl("drivers", expBucket, expLang, activeCampaign?.id)}
                className="flex items-center justify-center gap-2 px-4 py-3 rounded-xl bg-slate-800 text-white text-xs font-semibold hover:bg-slate-900"
              >
                <Download className="w-4 h-4" /> Download wa_drivers.csv
              </a>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
