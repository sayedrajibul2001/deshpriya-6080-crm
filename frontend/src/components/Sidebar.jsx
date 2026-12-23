import React from "react";
import {
  LayoutDashboard,
  Layers,
  Sparkles,
  Wrench,
  TrendingUp,
  Target,
  FileSpreadsheet,
  MessageSquareText,
  ClipboardCheck,
  ShieldBan,
  Upload,
  ShieldCheck,
  LogOut,
} from "lucide-react";

const NAV_ITEMS = [
  { id: "dashboard", label: "Executive Dashboard", icon: LayoutDashboard },
  { id: "queues", label: "CRM Queues (P1–P5)", icon: Layers },
  { id: "next_fs", label: "Predictable Next FS", icon: Sparkles },
  { id: "pm_vehicles", label: "PM & Major Overhaul", icon: Wrench },
  { id: "best_roi", label: "Best ROI Call List", icon: TrendingUp },
  { id: "campaign_opt", label: "Campaign Optimizer", icon: Target },
  { id: "vecv_srm", label: "VECV SRM", icon: FileSpreadsheet },
  { id: "whatsapp_report", label: "Bulk WhatsApp & Offers", icon: MessageSquareText },
  { id: "cre_tracker", label: "CRE Activity & Audit", icon: ClipboardCheck },
  { id: "blacklist", label: "Blacklist & Fleets", icon: ShieldBan },
  { id: "security", label: "Users & Security", icon: ShieldCheck },
];

export default function Sidebar({
  activeTab,
  setActiveTab,
  pendingBlacklistCount,
  onOpenUpload,
  currentUser,
  onLogout,
  activeCampaign,
  onSwitchCampaign,
}) {
  return (
    <aside className="w-64 shrink-0 bg-slate-900 text-slate-100 flex flex-col min-h-screen">
      <div className="p-4 border-b border-slate-800 space-y-2.5">
        <div className="flex items-center gap-2.5">
          <div className="w-9 h-9 rounded-lg bg-indigo-600 flex items-center justify-center font-bold text-white text-sm">
            6080
          </div>
          <div>
            <div className="font-semibold text-sm leading-tight">Deshpriya Engineering</div>
            <div className="text-[11px] text-slate-400">Eicher PRO CRM • NH-116</div>
          </div>
        </div>
        {activeCampaign && (
          <button
            onClick={onSwitchCampaign}
            className="w-full text-left px-2.5 py-2 rounded-lg bg-indigo-950/80 border border-indigo-700/60 hover:bg-indigo-900/80 transition"
          >
            <div className="text-[10px] uppercase tracking-wide text-indigo-300 font-semibold flex justify-between">
              <span>Active Campaign</span>
              <span className="underline">Switch</span>
            </div>
            <div className="text-xs font-semibold text-white truncate mt-0.5">{activeCampaign.name}</div>
            <div className="text-[10px] text-indigo-200/80">
              {activeCampaign.start_date} → {activeCampaign.end_date}
            </div>
          </button>
        )}
      </div>

      <nav className="flex-1 p-3 space-y-1">
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          const active = activeTab === item.id;
          return (
            <button
              key={item.id}
              onClick={() => setActiveTab(item.id)}
              className={`w-full flex items-center justify-between px-3 py-2.5 rounded-lg text-sm font-medium transition ${
                active
                  ? "bg-indigo-600 text-white shadow-sm"
                  : "text-slate-300 hover:bg-slate-800 hover:text-white"
              }`}
            >
              <span className="flex items-center gap-2.5">
                <Icon className="w-4 h-4 shrink-0" />
                <span>{item.label}</span>
              </span>
              {item.id === "blacklist" && pendingBlacklistCount > 0 && (
                <span className="px-1.5 py-0.5 text-[10px] font-bold rounded-full bg-amber-500 text-slate-950">
                  {pendingBlacklistCount}
                </span>
              )}
            </button>
          );
        })}
      </nav>

      <div className="p-3 border-t border-slate-800 space-y-2">
        {currentUser?.role === "admin" && (
          <button
            onClick={onOpenUpload}
            className="w-full flex items-center justify-center gap-2 px-3 py-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-100 text-xs font-semibold border border-slate-700"
          >
            <Upload className="w-3.5 h-3.5" />
            Upload / Sync SAP Exports
          </button>
        )}
        <div className="flex items-center justify-between bg-slate-800/70 rounded-lg px-2.5 py-2 text-xs">
          <div className="truncate pr-2">
            <div className="font-semibold text-slate-100 truncate">{currentUser?.display_name}</div>
            <div className="text-[10px] uppercase text-indigo-300">{currentUser?.role}</div>
          </div>
          <button
            onClick={onLogout}
            title="Sign Out"
            className="p-1.5 rounded hover:bg-slate-700 text-slate-300 hover:text-white"
          >
            <LogOut className="w-3.5 h-3.5" />
          </button>
        </div>
        <div className="text-[11px] text-slate-400 px-1 leading-relaxed">
          <div>CRE Desk: +91 81700 39909</div>
          <div>Helpline: +91 81700 39914</div>
        </div>
      </div>
    </aside>
  );
}
