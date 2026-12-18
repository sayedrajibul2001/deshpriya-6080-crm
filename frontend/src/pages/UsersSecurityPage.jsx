import React, { useEffect, useState } from "react";
import { KeyRound, UserPlus, Cloud, CheckCircle2, AlertCircle } from "lucide-react";
import { api } from "../api";

export default function UsersSecurityPage({ currentUser, cloudSync }) {
  const isAdmin = currentUser?.role === "admin";
  const [curPw, setCurPw] = useState("");
  const [newPw, setNewPw] = useState("");
  const [pwMsg, setPwMsg] = useState("");

  const [users, setUsers] = useState([]);
  const [uName, setUName] = useState("");
  const [dName, setDName] = useState("");
  const [uRole, setURole] = useState("cre");
  const [uPw, setUPw] = useState("");
  const [adminMsg, setAdminMsg] = useState("");
  const [syncMsg, setSyncMsg] = useState("");
  const [busy, setBusy] = useState(false);

  async function loadUsers() {
    if (!isAdmin) return;
    try {
      const res = await api.listUsers();
      setUsers(res.items || []);
    } catch (_) {}
  }

  useEffect(() => {
    loadUsers();
  }, [isAdmin]);

  async function handleChangePw(e) {
    e.preventDefault();
    setPwMsg("");
    try {
      await api.changePassword(curPw, newPw);
      setCurPw("");
      setNewPw("");
      setPwMsg("Password updated successfully.");
    } catch (err) {
      setPwMsg(`Error: ${err.message}`);
    }
  }

  async function handleUpsertUser(e) {
    e.preventDefault();
    setAdminMsg("");
    try {
      await api.upsertUser({
        username: uName,
        display_name: dName || uName,
        role: uRole,
        password: uPw || null,
      });
      setUName("");
      setDName("");
      setUPw("");
      setAdminMsg("User saved.");
      await loadUsers();
    } catch (err) {
      setAdminMsg(`Error: ${err.message}`);
    }
  }

  async function handleToggleUser(u) {
    setAdminMsg("");
    try {
      await api.updateUser(u.username, { is_active: u.is_active !== 1 });
      await loadUsers();
    } catch (err) {
      setAdminMsg(`Error: ${err.message}`);
    }
  }

  async function handleCloudBackup() {
    setBusy(true);
    setSyncMsg("");
    try {
      const res = await api.syncCloudSnapshot();
      if (!res.cloud_enabled) {
        setSyncMsg("Local SQLite mode active (set DATABASE_URL on Render to enable Neon cloud snapshots).");
      } else {
        setSyncMsg(`Cloud backup synced (${res.compressed_mb} MB compressed, sha=${res.sha256}).`);
      }
    } catch (err) {
      setSyncMsg(`Error: ${err.message}`);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6 max-w-4xl">
      {/* Change My Password */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-sm p-5 space-y-3">
        <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
          <KeyRound className="w-4 h-4 text-indigo-600" /> Change My Password ({currentUser?.display_name})
        </div>
        <form onSubmit={handleChangePw} className="flex flex-wrap gap-2.5 items-end">
          <div>
            <label className="block text-[11px] font-semibold text-slate-600 mb-1">Current Password</label>
            <input type="password" required value={curPw} onChange={(e) => setCurPw(e.target.value)} className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs" />
          </div>
          <div>
            <label className="block text-[11px] font-semibold text-slate-600 mb-1">New Password (min 6 chars)</label>
            <input type="password" required minLength={6} value={newPw} onChange={(e) => setNewPw(e.target.value)} className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs" />
          </div>
          <button type="submit" className="px-4 py-1.5 rounded-lg bg-indigo-600 text-white text-xs font-semibold hover:bg-indigo-700">
            Update Password
          </button>
        </form>
        {pwMsg && (
          <div className={`text-xs font-medium flex items-center gap-1 ${pwMsg.startsWith("Error") ? "text-rose-700" : "text-emerald-700"}`}>
            {pwMsg.startsWith("Error") ? <AlertCircle className="w-3.5 h-3.5" /> : <CheckCircle2 className="w-3.5 h-3.5" />}
            {pwMsg}
          </div>
        )}
      </div>

      {/* Admin-Only User Management & Cloud Sync */}
      {isAdmin && (
        <>
          <div className="bg-white rounded-xl border border-slate-200 shadow-sm p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="text-sm font-bold text-slate-900 flex items-center gap-2">
                  <Cloud className="w-4 h-4 text-indigo-600" /> Cloud Persistence Status
                </h3>
                <p className="text-xs text-slate-500">
                  {cloudSync
                    ? "Connected to Neon Cloud Postgres — all calls, blacklists, and user updates replicate live."
                    : "Running on local SQLite storage (PC mode)."}
                </p>
              </div>
              <button
                onClick={handleCloudBackup}
                disabled={busy}
                className="px-3.5 py-2 rounded-lg bg-slate-800 text-white text-xs font-semibold hover:bg-slate-900 disabled:opacity-50"
              >
                {busy ? "Syncing..." : "Push Full DB Snapshot to Cloud"}
              </button>
            </div>
            {syncMsg && <div className="p-2.5 rounded-lg bg-slate-50 border border-slate-200 text-xs text-slate-700">{syncMsg}</div>}
          </div>

          <div className="bg-white rounded-xl border border-slate-200 shadow-sm p-5 space-y-4">
            <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
              <UserPlus className="w-4 h-4 text-indigo-600" /> Workshop User Accounts (Admin Only)
            </div>

            <form onSubmit={handleUpsertUser} className="grid grid-cols-1 sm:grid-cols-5 gap-2.5 items-end">
              <div>
                <label className="block text-[11px] font-semibold text-slate-600 mb-1">Username</label>
                <input type="text" required placeholder="e.g. biswajit" value={uName} onChange={(e) => setUName(e.target.value)} className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs" />
              </div>
              <div>
                <label className="block text-[11px] font-semibold text-slate-600 mb-1">Display Name</label>
                <input type="text" placeholder="e.g. Biswajit (Store)" value={dName} onChange={(e) => setDName(e.target.value)} className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs" />
              </div>
              <div>
                <label className="block text-[11px] font-semibold text-slate-600 mb-1">Role</label>
                <select value={uRole} onChange={(e) => setURole(e.target.value)} className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs">
                  <option value="cre">CRE / Advisor</option>
                  <option value="admin">Admin / Management</option>
                </select>
              </div>
              <div>
                <label className="block text-[11px] font-semibold text-slate-600 mb-1">Password (new/reset)</label>
                <input type="password" placeholder="min 6 chars" value={uPw} onChange={(e) => setUPw(e.target.value)} className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs" />
              </div>
              <button type="submit" className="px-3 py-1.5 rounded-lg bg-indigo-600 text-white text-xs font-semibold hover:bg-indigo-700">
                Create / Update User
              </button>
            </form>

            {adminMsg && <div className="text-xs font-medium text-indigo-700">{adminMsg}</div>}

            <div className="border border-slate-200 rounded-lg overflow-hidden">
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-50 text-slate-600 border-b border-slate-200">
                  <tr>
                    <th className="px-3 py-2">Username</th>
                    <th className="px-3 py-2">Display Name</th>
                    <th className="px-3 py-2">Role</th>
                    <th className="px-3 py-2">Status</th>
                    <th className="px-3 py-2 text-right">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {users.map((u) => (
                    <tr key={u.username}>
                      <td className="px-3 py-2 font-mono font-semibold text-slate-900">{u.username}</td>
                      <td className="px-3 py-2 text-slate-800">{u.display_name}</td>
                      <td className="px-3 py-2">
                        <span className={`px-2 py-0.5 rounded text-[11px] font-semibold uppercase ${u.role === "admin" ? "bg-indigo-100 text-indigo-800" : "bg-slate-100 text-slate-700"}`}>
                          {u.role}
                        </span>
                      </td>
                      <td className="px-3 py-2">
                        <span className={`px-2 py-0.5 rounded-full text-[11px] font-semibold ${u.is_active === 1 ? "bg-emerald-100 text-emerald-800" : "bg-rose-100 text-rose-800"}`}>
                          {u.is_active === 1 ? "Active" : "Disabled"}
                        </span>
                      </td>
                      <td className="px-3 py-2 text-right">
                        {u.username !== currentUser.username && (
                          <button
                            onClick={() => handleToggleUser(u)}
                            className="px-2.5 py-1 rounded border border-slate-200 text-slate-700 hover:bg-slate-50 text-[11px]"
                          >
                            {u.is_active === 1 ? "Disable" : "Enable"}
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
