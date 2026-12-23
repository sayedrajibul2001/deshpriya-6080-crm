import React, { useState } from "react";
import { X, Upload, CheckCircle2, AlertCircle } from "lucide-react";
import { api } from "../api";

const FILE_TYPES = [
  { value: "gate_register", label: "Gate Register 6080 (.XLSX)" },
  { value: "ageing", label: "Customer Ageing Report 6080-81 (.XLSX)" },
  { value: "item_report", label: "Item Report Historical ALLTIME (.csv)" },
  { value: "free_service", label: "Free Service Opportunities (.csv)" },
  { value: "visit_25km", label: "VISIT 1Y 25KM Telematics (.csv)" },
  { value: "density", label: "Density Merged Telematics (.csv)" },
  { value: "bi_srm", label: "VECV BI SRM Report (.csv)" },
];

export default function UploadModal({ onClose, onComplete }) {
  const [fileType, setFileType] = useState("gate_register");
  const [file, setFile] = useState(null);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");

  async function handleSubmit(e) {
    e.preventDefault();
    if (!file) return;
    setBusy(true);
    setError("");
    setResult(null);
    try {
      const res = await api.uploadSource(fileType, file);
      setResult(res);
      if (onComplete) onComplete();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 bg-slate-900/50 flex items-center justify-center p-4">
      <div className="bg-white rounded-xl shadow-xl w-full max-w-lg border border-slate-200 overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-200 flex items-center justify-between">
          <h3 className="font-semibold text-slate-900">Incremental SAP / Telematics Upload</h3>
          <button onClick={onClose} className="text-slate-400 hover:text-slate-700">
            <X className="w-5 h-5" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="p-5 space-y-4">
          <p className="text-xs text-slate-600">
            Idempotent upsert: uploading newer monthly exports adds new records, updates vehicle scores, and automatically marks 45-day closed-loop conversions.
          </p>

          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">Dataset Type</label>
            <select
              value={fileType}
              onChange={(e) => setFileType(e.target.value)}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            >
              {FILE_TYPES.map((ft) => (
                <option key={ft.value} value={ft.value}>
                  {ft.label}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">Select Export File</label>
            <input
              type="file"
              onChange={(e) => setFile(e.target.files?.[0] || null)}
              className="w-full text-sm text-slate-700 file:mr-3 file:py-2 file:px-3 file:rounded-lg file:border-0 file:bg-indigo-50 file:text-indigo-700 file:font-semibold hover:file:bg-indigo-100"
            />
          </div>

          {error && (
            <div className="flex items-center gap-2 p-3 rounded-lg bg-rose-50 text-rose-800 text-xs">
              <AlertCircle className="w-4 h-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          {result && (
            <div className="flex items-start gap-2 p-3 rounded-lg bg-emerald-50 text-emerald-800 text-xs">
              <CheckCircle2 className="w-4 h-4 shrink-0 mt-0.5" />
              <div>
                <div className="font-semibold">Ingest complete: {result.rows_upserted} rows processed</div>
                <div>New rows delta: {result.delta_rows} | Retail 6080 vehicles: {result.summary?.retail_6080}</div>
              </div>
            </div>
          )}

          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={onClose} className="px-4 py-2 text-sm rounded-lg border border-slate-300 text-slate-700 hover:bg-slate-50">
              Close
            </button>
            <button
              type="submit"
              disabled={!file || busy}
              className="px-4 py-2 text-sm rounded-lg bg-indigo-600 text-white font-semibold hover:bg-indigo-700 disabled:opacity-50 flex items-center gap-1.5"
            >
              <Upload className="w-4 h-4" />
              {busy ? "Ingesting & Rescoring..." : "Upload & Rescore"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
