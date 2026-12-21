import React from "react";

const BUCKET_STYLES = {
  P1: "bg-rose-100 text-rose-800 border-rose-200",
  P2: "bg-amber-100 text-amber-800 border-amber-200",
  P3: "bg-indigo-100 text-indigo-800 border-indigo-200",
  P4: "bg-emerald-100 text-emerald-800 border-emerald-200",
  P5: "bg-sky-100 text-sky-800 border-sky-200",
};

export function BucketBadge({ bucket }) {
  if (!bucket) return <span className="text-xs text-slate-400">—</span>;
  const cls = BUCKET_STYLES[bucket] || "bg-slate-100 text-slate-700 border-slate-200";
  return (
    <span className={`inline-flex items-center px-2 py-0.5 rounded-full text-xs font-semibold border ${cls}`}>
      {bucket}
    </span>
  );
}

export function PMStatusBadge({ status }) {
  const map = {
    "PM Due Window": "bg-amber-100 text-amber-800",
    "Overdue / Slipping": "bg-orange-100 text-orange-800",
    "Truly Churned (<2yr)": "bg-rose-100 text-rose-800",
    "Healthy / Not Due Yet": "bg-emerald-100 text-emerald-800",
    "Dormant (>2yr)": "bg-slate-100 text-slate-600",
  };
  return (
    <span className={`inline-flex px-2 py-0.5 rounded text-xs font-medium ${map[status] || "bg-slate-100 text-slate-600"}`}>
      {status || "Unknown"}
    </span>
  );
}

export function PhoneActionCell({ phone, role, onBlacklist }) {
  if (!phone) return <span className="text-xs text-slate-400">No phone</span>;
  const disp = `+${phone.slice(0, 2)} ${phone.slice(2, 7)} ${phone.slice(7)}`;
  return (
    <div className="flex items-center gap-1.5">
      <a
        href={`tel:+${phone}`}
        onClick={(e) => e.stopPropagation()}
        className="text-xs font-mono font-medium text-indigo-700 hover:underline"
        title="Click to call"
      >
        {disp}
      </a>
      {role && <span className="text-[10px] uppercase px-1 rounded bg-slate-100 text-slate-600">{role}</span>}
      {onBlacklist && (
        <button
          type="button"
          onClick={(e) => {
            e.stopPropagation();
            onBlacklist(phone);
          }}
          title="Blacklist this number & refresh lists"
          className="text-[10px] px-1.5 py-0.5 rounded bg-rose-50 text-rose-700 hover:bg-rose-100 border border-rose-200"
        >
          Block
        </button>
      )}
    </div>
  );
}

export function CallStatusBadge({ vehicle }) {
  const out = vehicle?.campaign_outcome;
  if (!out) return <span className="text-slate-400">Uncalled</span>;

  let color = "bg-slate-100 text-slate-700";
  if (out === "Booked") color = "bg-emerald-100 text-emerald-800";
  else if (out === "Service Done - 6080") color = "bg-green-100 text-green-800 border border-green-300";
  else if (out === "WhatsApp Sent") color = "bg-teal-100 text-teal-800";
  else if (out === "Callback Scheduled") color = "bg-amber-100 text-amber-800";
  else if (out === "Vehicle Sold" || out === "Wrong Number") color = "bg-rose-100 text-rose-800";
  else if (out.startsWith("Servicing Elsewhere")) color = "bg-orange-100 text-orange-800";

  const label =
    out === "Callback Scheduled" && vehicle?.campaign_callback_date
      ? `Callback ${vehicle.campaign_callback_date}`
      : out;

  return (
    <div className="space-y-0.5 max-w-[190px]">
      <div className="flex items-center gap-1 flex-wrap">
        <span className={`inline-flex px-2 py-0.5 rounded text-[11px] font-semibold ${color}`}>
          {label}
        </span>
        {vehicle?.campaign_status_scope === "phone" && (
          <span className="px-1 py-0.5 rounded bg-indigo-50 text-indigo-700 text-[9px] font-bold uppercase" title="Matched via same phone number on another truck in this campaign">
            Phone Match
          </span>
        )}
      </div>
      {vehicle?.campaign_notes && (
        <div className="text-[10px] text-slate-600 truncate" title={vehicle.campaign_notes}>
          &ldquo;{vehicle.campaign_notes}&rdquo;
        </div>
      )}
      {vehicle?.campaign_call_date && (
        <div className="text-[10px] text-slate-400">
          {vehicle.campaign_cre_name} • {vehicle.campaign_call_date}
          {vehicle.campaign_call_count > 1 ? ` (${vehicle.campaign_call_count}x)` : ""}
        </div>
      )}
    </div>
  );
}
