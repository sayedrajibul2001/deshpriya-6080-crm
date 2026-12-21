import React, { useEffect, useState } from "react";
import { Plus, Calendar, ArrowRight, CheckCircle2, Archive, LogOut, Target, Pencil } from "lucide-react";
import { api, fmtINR, fmtNum } from "../api";
import LiveClock from "../components/LiveClock";

function getIstToday() {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date());
}

function addDaysYmd(ymd, days) {
  const [y, m, d] = ymd.split("-").map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d + days));
  return dt.toISOString().slice(0, 10);
}

export default function CampaignSelectorPage({ currentUser, onSelectCampaign, onLogout }) {
  const defaultToday = getIstToday();
  const [campaigns, setCampaigns] = useState([]);
  const [todayIst, setTodayIst] = useState(defaultToday);
  const [loading, setLoading] = useState(true);
  const [showCreate, setShowCreate] = useState(false);

  const [name, setName] = useState("");
  const [startDate, setStartDate] = useState(defaultToday);
  const [endDate, setEndDate] = useState(addDaysYmd(defaultToday, 14));
  const [dailyCap, setDailyCap] = useState("20");
  const [focus, setFocus] = useState("balanced");
  const [offerNote, setOfferNote] = useState("Free Checkup + 5% off Parts & 10% off Labor on servicing");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const [editingId, setEditingId] = useState(null);
  const [editForm, setEditForm] = useState({});
  const [editError, setEditError] = useState("");

  async function load() {
    setLoading(true);
    try {
      const res = await api.campaigns();
      setCampaigns(res.items || []);
      if (res.today_ist) {
        setTodayIst(res.today_ist);
        setStartDate(res.today_ist);
        setEndDate(addDaysYmd(res.today_ist, 14));
      }
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load();
  }, []);

  async function handleCreate(e) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const res = await api.createCampaign({
        name,
        start_date: startDate,
        end_date: endDate,
        daily_cap: Math.max(1, Math.min(200, Number(dailyCap) || 20)),
        focus,
        offer_note: offerNote,
      });
      setShowCreate(false);
      setName("");
      onSelectCampaign(res.campaign);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  function startEdit(c) {
    setEditingId(c.id);
    setEditError("");
    setEditForm({
      name: c.name,
      start_date: c.start_date,
      end_date: c.end_date,
      daily_cap: String(c.daily_cap || 20),
      focus: c.focus || "balanced",
      offer_note: c.offer_note || "",
    });
  }

  async function handleSaveEdit(e, id) {
    e.preventDefault();
    setBusy(true);
    setEditError("");
    try {
      await api.updateCampaign(id, {
        name: editForm.name,
        start_date: editForm.start_date,
        end_date: editForm.end_date,
        daily_cap: Math.max(1, Math.min(200, Number(editForm.daily_cap) || 20)),
        focus: editForm.focus,
        offer_note: editForm.offer_note,
      });
      setEditingId(null);
      await load();
    } catch (err) {
      setEditError(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function handleToggleStatus(c, nextStatus) {
    await api.updateCampaign(c.id, { status: nextStatus });
    load();
  }

  return (
    <div className="min-h-screen bg-slate-50 flex flex-col">
      {/* Header */}
      <header className="bg-slate-900 text-white px-6 py-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <div className="w-9 h-9 rounded-lg bg-indigo-600 flex items-center justify-center font-bold text-sm">
            6080
          </div>
          <div>
            <div className="font-bold text-base leading-tight">Deshpriya Engineering CRM — Campaign Hub</div>
            <div className="text-xs text-slate-400">Select an active campaign or create a new campaign workspace</div>
          </div>
        </div>

        <div className="flex items-center gap-3">
          <div className="[&_div]:bg-slate-800 [&_div]:border-slate-700 [&_div]:text-slate-100">
            <LiveClock />
          </div>
          <div className="text-xs text-right hidden sm:block">
            <div className="font-semibold">{currentUser?.display_name}</div>
            <div className="text-[10px] uppercase text-indigo-300">{currentUser?.role}</div>
          </div>
          <button
            onClick={onLogout}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs font-semibold border border-slate-700"
          >
            <LogOut className="w-3.5 h-3.5" /> Sign Out
          </button>
        </div>
      </header>

      <main className="flex-1 max-w-6xl w-full mx-auto p-6 space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-xl font-bold text-slate-900">Your Campaigns</h1>
            <p className="text-xs text-slate-500">
              Each campaign tracks its own call statuses, remarks, callbacks, and conversions cleanly — without mixing past campaigns.
            </p>
          </div>
          <button
            onClick={() => setShowCreate(!showCreate)}
            className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-indigo-600 text-white text-sm font-semibold hover:bg-indigo-700 shadow-sm"
          >
            <Plus className="w-4 h-4" /> Create New Campaign
          </button>
        </div>

        {showCreate && (
          <form onSubmit={handleCreate} className="bg-white rounded-xl border border-indigo-200 shadow-sm p-5 space-y-4">
            <div className="flex items-center gap-2 text-sm font-bold text-indigo-900">
              <Target className="w-4 h-4" /> Launch New Campaign Workspace
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
              <div className="sm:col-span-2">
                <label className="block text-[11px] font-semibold text-slate-600 mb-1">Campaign Name</label>
                <input
                  type="text"
                  required
                  placeholder="e.g. Jan 2027 Makar Sankranti PM Drive"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="block text-[11px] font-semibold text-slate-600 mb-1">Start Date</label>
                <input type="date" required value={startDate} onChange={(e) => setStartDate(e.target.value)} className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm" />
              </div>
              <div>
                <label className="block text-[11px] font-semibold text-slate-600 mb-1">End Date</label>
                <input type="date" required value={endDate} onChange={(e) => setEndDate(e.target.value)} className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm" />
              </div>
              <div>
                <label className="block text-[11px] font-semibold text-slate-600 mb-1">Daily CRE Call Cap</label>
                <input type="number" min={1} max={200} value={dailyCap} onChange={(e) => setDailyCap(e.target.value)} className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm" />
              </div>
              <div>
                <label className="block text-[11px] font-semibold text-slate-600 mb-1">Primary Focus</label>
                <select value={focus} onChange={(e) => setFocus(e.target.value)} className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm">
                  <option value="balanced">Balanced (Max Conversions)</option>
                  <option value="retention">Retention + Parts Only (P1–P3)</option>
                  <option value="pm_major">Paid PM Due & Major Overhaul (Excl. FS)</option>
                  <option value="fs_conquest">Free Service + 25km Conquest (P4–P5)</option>
                </select>
              </div>
              <div className="sm:col-span-2">
                <label className="block text-[11px] font-semibold text-slate-600 mb-1">Offer / Script Note</label>
                <input type="text" value={offerNote} onChange={(e) => setOfferNote(e.target.value)} className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm" />
              </div>
            </div>
            {error && <div className="text-xs text-rose-600 font-medium">{error}</div>}
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setShowCreate(false)} className="px-4 py-2 text-xs rounded-lg border border-slate-300 text-slate-700">
                Cancel
              </button>
              <button type="submit" disabled={busy} className="px-5 py-2 text-xs rounded-lg bg-indigo-600 text-white font-semibold hover:bg-indigo-700 disabled:opacity-50">
                {busy ? "Creating..." : "Create & Open Campaign"}
              </button>
            </div>
          </form>
        )}

        {loading ? (
          <div className="text-sm text-slate-500">Loading campaigns...</div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {campaigns.map((c) => (
              <div
                key={c.id}
                className={`bg-white rounded-xl border p-5 shadow-sm flex flex-col justify-between gap-4 transition hover:shadow-md ${
                  c.status === "active" ? "border-indigo-200" : "border-slate-200 opacity-85"
                }`}
              >
                {editingId === c.id ? (
                  <form onSubmit={(e) => handleSaveEdit(e, c.id)} className="space-y-3">
                    <div className="text-xs font-bold text-indigo-900">Edit Campaign #{c.id}</div>
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                      <div className="sm:col-span-2">
                        <label className="block text-[10px] font-semibold text-slate-600 mb-0.5">Name</label>
                        <input type="text" required value={editForm.name} onChange={(e) => setEditForm({ ...editForm, name: e.target.value })} className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs" />
                      </div>
                      <div>
                        <label className="block text-[10px] font-semibold text-slate-600 mb-0.5">Start Date</label>
                        <input type="date" required value={editForm.start_date} onChange={(e) => setEditForm({ ...editForm, start_date: e.target.value })} className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs" />
                      </div>
                      <div>
                        <label className="block text-[10px] font-semibold text-slate-600 mb-0.5">End Date</label>
                        <input type="date" required min={editForm.start_date} value={editForm.end_date} onChange={(e) => setEditForm({ ...editForm, end_date: e.target.value })} className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs" />
                      </div>
                      <div>
                        <label className="block text-[10px] font-semibold text-slate-600 mb-0.5">Daily Cap</label>
                        <input type="number" min={1} max={200} value={editForm.daily_cap} onChange={(e) => setEditForm({ ...editForm, daily_cap: e.target.value })} className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs" />
                      </div>
                      <div>
                        <label className="block text-[10px] font-semibold text-slate-600 mb-0.5">Focus</label>
                        <select value={editForm.focus} onChange={(e) => setEditForm({ ...editForm, focus: e.target.value })} className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs">
                          <option value="balanced">Balanced (Max Conversions)</option>
                          <option value="retention">Retention + Parts Only (P1–P3)</option>
                          <option value="pm_major">Paid PM Due & Major Overhaul (Excl. FS)</option>
                          <option value="fs_conquest">Free Service + 25km Conquest (P4–P5)</option>
                        </select>
                      </div>
                      <div className="sm:col-span-2">
                        <label className="block text-[10px] font-semibold text-slate-600 mb-0.5">Offer / Script Note</label>
                        <input type="text" value={editForm.offer_note} onChange={(e) => setEditForm({ ...editForm, offer_note: e.target.value })} className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs" />
                      </div>
                    </div>
                    {editError && <div className="text-xs text-rose-600 font-medium">{editError}</div>}
                    <div className="flex justify-end gap-2">
                      <button type="button" onClick={() => setEditingId(null)} className="px-3 py-1.5 text-xs rounded-lg border border-slate-300 text-slate-700">
                        Cancel
                      </button>
                      <button type="submit" disabled={busy} className="px-4 py-1.5 text-xs rounded-lg bg-indigo-600 text-white font-semibold hover:bg-indigo-700 disabled:opacity-50">
                        {busy ? "Saving..." : "Save Changes"}
                      </button>
                    </div>
                  </form>
                ) : (
                  <>
                    <div className="space-y-2">
                      <div className="flex items-start justify-between gap-2">
                        <div>
                          <span
                            className={`inline-flex px-2 py-0.5 rounded-full text-[10px] font-bold uppercase ${
                              c.status === "active"
                                ? "bg-emerald-100 text-emerald-800"
                                : c.status === "completed"
                                ? "bg-slate-200 text-slate-700"
                                : "bg-amber-100 text-amber-800"
                            }`}
                          >
                            {c.status}
                          </span>
                          <h2 className="text-base font-bold text-slate-900 mt-1">{c.name}</h2>
                        </div>
                        <span className="text-[11px] font-mono text-slate-400">#{c.id}</span>
                      </div>

                      <div className="flex flex-wrap items-center gap-3 text-xs text-slate-600">
                        <span className="inline-flex items-center gap-1">
                          <Calendar className="w-3.5 h-3.5 text-indigo-500" />
                          {c.start_date} → {c.end_date}
                        </span>
                        <span>• Cap: {c.daily_cap}/day</span>
                        <span className="capitalize">• {c.focus.replace("_", " ")}</span>
                      </div>

                      {c.offer_note && <div className="text-xs text-slate-500 italic">{c.offer_note}</div>}

                      <div className="grid grid-cols-4 gap-2 pt-2">
                        <div className="bg-slate-50 rounded-lg p-2 text-center border border-slate-100">
                          <div className="text-[10px] text-slate-500">Actual Calls</div>
                          <div className="text-sm font-bold text-slate-900">{fmtNum(c.actual_connected_calls ?? c.total_calls)}</div>
                          {c.total_calls > (c.actual_connected_calls ?? c.total_calls) && (
                            <div className="text-[9px] text-slate-400">{fmtNum(c.total_calls)} attempts</div>
                          )}
                        </div>
                        <div className="bg-emerald-50 rounded-lg p-2 text-center border border-emerald-100">
                          <div className="text-[10px] text-emerald-700">Booked</div>
                          <div className="text-sm font-bold text-emerald-900">{fmtNum(c.booked_count)}</div>
                        </div>
                        <div className="bg-amber-50 rounded-lg p-2 text-center border border-amber-100">
                          <div className="text-[10px] text-amber-700">Callbacks Due</div>
                          <div className="text-sm font-bold text-amber-900">{fmtNum(c.callbacks_due)}</div>
                        </div>
                        <div className="bg-indigo-50 rounded-lg p-2 text-center border border-indigo-100">
                          <div className="text-[10px] text-indigo-700">Converted</div>
                          <div className="text-sm font-bold text-indigo-900">{fmtINR(c.recovered_revenue_inr)}</div>
                        </div>
                      </div>
                    </div>

                    <div className="flex items-center justify-between pt-2 border-t border-slate-100">
                      <div className="flex gap-1.5">
                        <button
                          onClick={() => startEdit(c)}
                          className="inline-flex items-center gap-1 px-2.5 py-1 rounded border border-slate-200 text-xs text-slate-600 hover:bg-slate-50"
                        >
                          <Pencil className="w-3.5 h-3.5" /> Edit
                        </button>
                        {c.status === "active" ? (
                          <button
                            onClick={() => handleToggleStatus(c, "completed")}
                            className="inline-flex items-center gap-1 px-2.5 py-1 rounded border border-slate-200 text-xs text-slate-600 hover:bg-slate-50"
                          >
                            <CheckCircle2 className="w-3.5 h-3.5" /> Complete
                          </button>
                        ) : (
                          <button
                            onClick={() => handleToggleStatus(c, "active")}
                            className="inline-flex items-center gap-1 px-2.5 py-1 rounded border border-slate-200 text-xs text-slate-600 hover:bg-slate-50"
                          >
                            <Archive className="w-3.5 h-3.5" /> Reopen
                          </button>
                        )}
                      </div>
                      <button
                        onClick={() => onSelectCampaign(c)}
                        className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-indigo-600 text-white text-xs font-semibold hover:bg-indigo-700"
                      >
                        Open Campaign <ArrowRight className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  </>
                )}
              </div>
            ))}
          </div>
        )}

        <div className="text-[11px] text-slate-400 text-center">
          Today (IST): {todayIst} • Note: Vehicles marked &ldquo;Vehicle Sold&rdquo; stay permanently suppressed across all campaigns.
        </div>
      </main>
    </div>
  );
}
