import React, { useState } from "react";
import { PhoneCall, ChevronDown, ChevronUp, MessageSquare } from "lucide-react";

export default function CREProgressIsland({ progress, onOpenAudit }) {
  const [minimized, setMinimized] = useState(() => {
    try {
      return localStorage.getItem("crm_island_minimized") === "1";
    } catch (_) {
      return false;
    }
  });

  function toggleMinimized(e) {
    e.stopPropagation();
    setMinimized((prev) => {
      const next = !prev;
      try {
        localStorage.setItem("crm_island_minimized", next ? "1" : "0");
      } catch (_) {}
      return next;
    });
  }

  if (!progress) return null;

  const connected = Number(progress.connected || 0);
  const attempted = Number(progress.attempted || 0);
  const unconnected = Number(progress.unconnected || 0);
  const booked = Number(progress.booked || 0);
  const done6080 = Number(progress.service_done_6080 || 0);
  const waSent = Number(progress.whatsapp_sent || 0);
  const target = Math.max(1, Number(progress.daily_target || 20));
  const pct = Math.min(100, Math.round((100 * connected) / target));
  const barColor =
    pct >= 80 ? "bg-emerald-400" : pct >= 40 ? "bg-amber-400" : "bg-indigo-400";

  if (minimized) {
    return (
      <div className="fixed bottom-4 right-4 z-30 flex items-center gap-1.5 bg-slate-900/95 backdrop-blur text-white rounded-full px-3 py-2 shadow-2xl border border-slate-700/80 text-xs">
        <button
          onClick={onOpenAudit}
          className="flex items-center gap-2 hover:text-emerald-300 transition"
          title="Open CRE Activity & Audit"
        >
          <span className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse" />
          <span className="font-bold">
            {connected}/{target}
          </span>
          <span className="text-slate-400">Actual</span>
          <span className="text-slate-600">•</span>
          <span className="text-amber-300 font-semibold">{attempted} Att</span>
        </button>
        <button
          onClick={toggleMinimized}
          className="p-0.5 rounded-full hover:bg-slate-800 text-slate-400 hover:text-white"
          title="Expand Progress Island"
        >
          <ChevronUp className="w-3.5 h-3.5" />
        </button>
      </div>
    );
  }

  return (
    <div className="fixed bottom-4 left-1/2 -translate-x-1/2 md:left-[calc(50%+8rem)] z-30 max-w-[95vw]">
      <div className="flex items-center gap-3 bg-slate-900/95 backdrop-blur text-white rounded-2xl px-4 py-2.5 shadow-2xl border border-slate-700/80 text-xs">
        <button
          onClick={onOpenAudit}
          className="flex flex-wrap items-center gap-3 text-left group"
          title="Click to open CRE Activity & Audit"
        >
          <div className="flex items-center gap-1.5 shrink-0">
            <span className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse" />
            <PhoneCall className="w-3.5 h-3.5 text-emerald-400" />
            <span className="font-semibold text-slate-200 group-hover:text-white">
              {progress.label || "Today"}
            </span>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            <div className="font-bold text-white whitespace-nowrap">
              {connected}
              <span className="text-slate-400 font-normal">/{target}</span>{" "}
              <span className="text-emerald-300 font-semibold">Actual</span>
            </div>
            <div className="w-20 sm:w-28 bg-slate-700 rounded-full h-2 overflow-hidden">
              <div
                className={`${barColor} h-2 rounded-full transition-all duration-300`}
                style={{ width: `${pct}%` }}
              />
            </div>
            <span className="text-[11px] font-mono text-slate-300 w-8 text-right">{pct}%</span>
          </div>

          <div className="hidden sm:block h-4 w-px bg-slate-700" />

          <div className="flex items-center gap-2 whitespace-nowrap">
            <span className="px-2 py-0.5 rounded-full bg-slate-800 border border-slate-700 text-slate-200 font-semibold">
              {attempted} Att
              {unconnected > 0 && (
                <span className="ml-1 text-amber-300 font-normal">({unconnected} unreach.)</span>
              )}
            </span>

            {(booked > 0 || done6080 > 0) && (
              <span className="hidden md:inline-flex px-2 py-0.5 rounded-full bg-emerald-950/90 border border-emerald-700/60 text-emerald-200 font-semibold">
                {booked} Booked{done6080 > 0 ? ` • ${done6080} Done` : ""}
              </span>
            )}

            {waSent > 0 && (
              <span className="hidden lg:inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-teal-950/90 border border-teal-700/60 text-teal-200 font-semibold">
                <MessageSquare className="w-3 h-3" /> {waSent} WA
              </span>
            )}
          </div>
        </button>

        <button
          onClick={toggleMinimized}
          className="p-1 rounded-lg hover:bg-slate-800 text-slate-400 hover:text-white shrink-0"
          title="Minimize Progress Island"
        >
          <ChevronDown className="w-4 h-4" />
        </button>
      </div>
    </div>
  );
}
