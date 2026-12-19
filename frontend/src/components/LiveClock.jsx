import React, { useEffect, useState } from "react";
import { Clock } from "lucide-react";
import { api } from "../api";

export default function LiveClock({ compact = false }) {
  const [offsetMs, setOffsetMs] = useState(0);
  const [nowMs, setNowMs] = useState(Date.now());

  useEffect(() => {
    let mounted = true;
    api
      .clock()
      .then((res) => {
        if (mounted && res?.epoch_ms) {
          setOffsetMs(res.epoch_ms - Date.now());
        }
      })
      .catch(() => {});

    const tick = setInterval(() => setNowMs(Date.now()), 1000);
    return () => {
      mounted = false;
      clearInterval(tick);
    };
  }, []);

  const istDate = new Date(nowMs + offsetMs);
  const datePart = istDate.toLocaleDateString("en-IN", {
    timeZone: "Asia/Kolkata",
    day: "2-digit",
    month: "short",
    year: "numeric",
  });
  const timePart = istDate.toLocaleTimeString("en-IN", {
    timeZone: "Asia/Kolkata",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: true,
  });
  const istHour = Number(
    istDate.toLocaleString("en-IN", {
      timeZone: "Asia/Kolkata",
      hour: "2-digit",
      hour12: false,
    })
  );
  const isOpen = istHour >= 9 && istHour < 20;

  return (
    <div className="flex items-center gap-2">
      <div className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-slate-100 border border-slate-200 text-xs font-mono text-slate-800 whitespace-nowrap">
        <Clock className="w-3.5 h-3.5 text-indigo-600 shrink-0" />
        <span>{compact ? `${timePart.toUpperCase()} IST` : `${datePart} • ${timePart.toUpperCase()} IST`}</span>
      </div>
      <span
        className={`hidden md:inline-flex px-2.5 py-1 rounded-full text-[11px] font-semibold whitespace-nowrap ${
          isOpen ? "bg-emerald-100 text-emerald-800" : "bg-amber-100 text-amber-800"
        }`}
      >
        {isOpen ? "IST Open (09–20h)" : "IST Locked"}
      </span>
    </div>
  );
}
