import React, { useEffect, useState } from "react";
import { Search, RefreshCw, Repeat } from "lucide-react";
import { api } from "./api";
import Sidebar from "./components/Sidebar";
import LiveClock from "./components/LiveClock";
import CREProgressIsland from "./components/CREProgressIsland";
import VehicleDrawer from "./components/VehicleDrawer";
import UploadModal from "./components/UploadModal";
import Dashboard from "./pages/Dashboard";
import QueuesPage from "./pages/QueuesPage";
import NextFSPage from "./pages/NextFSPage";
import PMVehiclesPage from "./pages/PMVehiclesPage";
import BestROIPage from "./pages/BestROIPage";
import CampaignOptimizerPage from "./pages/CampaignOptimizerPage";
import VECVSRMPage from "./pages/VECVSRMPage";
import WhatsAppReportPage from "./pages/WhatsAppReportPage";
import CRETrackerPage from "./pages/CRETrackerPage";
import BlacklistEntitiesPage from "./pages/BlacklistEntitiesPage";
import LoginPage from "./pages/LoginPage";
import UsersSecurityPage from "./pages/UsersSecurityPage";
import CampaignSelectorPage from "./pages/CampaignSelectorPage";

const TITLES = {
  dashboard: "Executive Overview",
  queues: "Prioritized CRM Queues (P1–P5)",
  next_fs: "Predictable Next Free Service (FS) Vehicles",
  pm_vehicles: "Preventive Maintenance & Major Overhaul",
  best_roi: "Best ROI Call List (Date Range)",
  campaign_opt: "Campaign Conversion Optimizer",
  vecv_srm: "VECV SRM Command & Funnel Tracker",
  whatsapp_report: "Daily Boss WhatsApp Brief & Campaign Exports",
  cre_tracker: "CRE Activity, Call History & Accountability Audit",
  blacklist: "Phone Blacklist Manager & Fleet Resolution",
  security: "Users, Passwords & Cloud Security",
};

export default function App() {
  const [authChecking, setAuthChecking] = useState(true);
  const [currentUser, setCurrentUser] = useState(null);
  const [cloudSync, setCloudSync] = useState(false);
  const [activeCampaign, setActiveCampaign] = useState(() => {
    try {
      const saved = localStorage.getItem("crm_active_campaign");
      return saved ? JSON.parse(saved) : null;
    } catch (_) {
      return null;
    }
  });

  const [activeTab, setActiveTabState] = useState(() => {
    try {
      const saved = localStorage.getItem("crm_active_tab");
      return saved && TITLES[saved] ? saved : "dashboard";
    } catch (_) {
      return "dashboard";
    }
  });

  function setActiveTab(tab) {
    const valid = TITLES[tab] ? tab : "dashboard";
    setActiveTabState(valid);
    try {
      localStorage.setItem("crm_active_tab", valid);
    } catch (_) {}
  }
  const [queueBucket, setQueueBucket] = useState("P1");
  const [selectedVehKey, setSelectedVehKey] = useState(null);
  const [showUpload, setShowUpload] = useState(false);
  const [refreshTick, setRefreshTick] = useState(0);

  const [meta, setMeta] = useState({ ist_lock: null, blacklist: {}, cres: [], outreach: {}, my_today: null });
  const [globalQ, setGlobalQ] = useState("");
  const [searchResults, setSearchResults] = useState([]);
  const [toast, setToast] = useState("");

  function triggerRefresh() {
    setRefreshTick((t) => t + 1);
  }

  useEffect(() => {
    api
      .me()
      .then((res) => {
        setCurrentUser(res.user);
        setCloudSync(Boolean(res.cloud_sync));
      })
      .catch(() => setCurrentUser(null))
      .finally(() => setAuthChecking(false));

    const onUnauth = () => setCurrentUser(null);
    window.addEventListener("crm:unauthorized", onUnauth);
    return () => window.removeEventListener("crm:unauthorized", onUnauth);
  }, []);

  useEffect(() => {
    if (!currentUser) return;
    api
      .campaigns()
      .then((res) => {
        const list = res.items || [];
        setActiveCampaign((prev) => {
          if (!prev?.id) return prev;
          const fresh = list.find((c) => c.id === prev.id);
          if (fresh) {
            try {
              localStorage.setItem("crm_active_campaign", JSON.stringify(fresh));
            } catch (_) {}
            return fresh;
          }
          try {
            localStorage.removeItem("crm_active_campaign");
          } catch (_) {}
          return null;
        });
      })
      .catch(() => {});
  }, [currentUser]);

  useEffect(() => {
    if (!currentUser || !activeCampaign) return;
    api.dashboard(activeCampaign.id).then((d) => {
      setMeta({
        ist_lock: d.ist_lock,
        blacklist: d.blacklist || {},
        cres: d.cres || [],
        outreach: d.outreach || {},
        my_today: d.my_today || null,
      });
    });
  }, [currentUser, activeCampaign?.id, refreshTick]);

  useEffect(() => {
    if (globalQ.trim().length < 2) {
      setSearchResults([]);
      return;
    }
    const timer = setTimeout(() => {
      api.searchVehicles(globalQ).then((r) => setSearchResults(r.items || []));
    }, 200);
    return () => clearTimeout(timer);
  }, [globalQ]);

  async function handleQuickBlacklist(phone) {
    try {
      const res = await api.addBlacklist({
        phone,
        reason: "Blocked inline from CRM list",
        added_by: "WorkshopUser",
      });
      setToast(`Blocked +${res.phone_e164} & refreshed all call lists.`);
      setTimeout(() => setToast(""), 3500);
      triggerRefresh();
    } catch (err) {
      setToast(`Error: ${err.message}`);
      setTimeout(() => setToast(""), 3500);
    }
  }

  function handleNavigate(tab, bucket) {
    setActiveTab(tab);
    if (bucket) setQueueBucket(bucket);
  }

  function updateActiveCampaign(camp) {
    if (!camp) return;
    setActiveCampaign(camp);
    try {
      localStorage.setItem("crm_active_campaign", JSON.stringify(camp));
    } catch (_) {}
  }

  function selectCampaign(camp) {
    setActiveCampaign(camp);
    if (camp) {
      localStorage.setItem("crm_active_campaign", JSON.stringify(camp));
    } else {
      localStorage.removeItem("crm_active_campaign");
    }
    setActiveTab("dashboard");
    setSelectedVehKey(null);
    triggerRefresh();
  }

  async function handleLogout() {
    try {
      await api.logout();
    } catch (_) {}
    setCurrentUser(null);
    setSelectedVehKey(null);
  }

  if (authChecking) {
    return (
      <div className="min-h-screen bg-slate-900 text-slate-200 flex items-center justify-center text-sm">
        Checking workshop session...
      </div>
    );
  }

  if (!currentUser) {
    return (
      <LoginPage
        onLoginSuccess={(u, cs) => {
          setCurrentUser(u);
          setCloudSync(Boolean(cs));
          setActiveTab("dashboard");
          triggerRefresh();
        }}
      />
    );
  }

  if (!activeCampaign) {
    return (
      <CampaignSelectorPage
        currentUser={currentUser}
        onSelectCampaign={selectCampaign}
        onLogout={handleLogout}
      />
    );
  }

  return (
    <div className="min-h-screen flex bg-slate-50 text-slate-900">
      <Sidebar
        activeTab={activeTab}
        setActiveTab={setActiveTab}
        pendingBlacklistCount={meta.blacklist?.suggested_pending || 0}
        onOpenUpload={() => setShowUpload(true)}
        currentUser={currentUser}
        onLogout={handleLogout}
        activeCampaign={activeCampaign}
        onSwitchCampaign={() => selectCampaign(null)}
      />

      <div className="flex-1 flex flex-col min-w-0">
        {/* Top Bar */}
        <header className="sticky top-0 z-20 bg-white border-b border-slate-200 px-6 py-3 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-lg font-bold text-slate-900">{TITLES[activeTab]}</h1>
            <div className="text-xs text-slate-500">
              Deshpriya Engineers Pvt Ltd • Dealer Code 6080 ONLY • Talivata, NH-116
            </div>
          </div>

          <div className="flex items-center gap-3">
            {/* Global Search */}
            <div className="relative">
              <Search className="w-4 h-4 text-slate-400 absolute left-3 top-2.5" />
              <input
                type="text"
                placeholder="Quick search Reg / Chassis / Phone..."
                value={globalQ}
                onChange={(e) => setGlobalQ(e.target.value)}
                className="w-64 sm:w-72 pl-9 pr-3 py-1.5 rounded-lg border border-slate-300 text-xs focus:outline-none focus:ring-2 focus:ring-indigo-500"
              />
              {searchResults.length > 0 && (
                <div className="absolute right-0 mt-1 w-96 bg-white rounded-xl border border-slate-200 shadow-xl z-30 max-h-80 overflow-y-auto divide-y divide-slate-100">
                  {searchResults.map((sr) => (
                    <button
                      key={sr.veh_key}
                      onClick={() => {
                        setSelectedVehKey(sr.veh_key);
                        setGlobalQ("");
                        setSearchResults([]);
                      }}
                      className="w-full text-left px-3 py-2 hover:bg-indigo-50 text-xs flex justify-between items-center"
                    >
                      <div>
                        <div className="font-semibold text-slate-900">{sr.reg_no || sr.chassis_no}</div>
                        <div className="text-[11px] text-slate-500">{sr.customer_name} • {sr.model}</div>
                      </div>
                      <span className="px-1.5 py-0.5 rounded bg-slate-100 font-semibold text-slate-700">
                        {sr.is_vecv_oem ? "OEM" : sr.priority_bucket || "Active"}
                      </span>
                    </button>
                  ))}
                </div>
              )}
            </div>

            <button
              onClick={() => selectCampaign(null)}
              className="hidden lg:inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-indigo-50 border border-indigo-200 text-indigo-800 text-xs font-semibold hover:bg-indigo-100 whitespace-nowrap"
              title="Switch active campaign"
            >
              <Repeat className="w-3.5 h-3.5" />
              <span className="max-w-[160px] truncate">{activeCampaign.name}</span>
            </button>

            <LiveClock />

            <button
              onClick={triggerRefresh}
              title="Refresh current view"
              className="p-2 rounded-lg border border-slate-200 text-slate-600 hover:bg-slate-50"
            >
              <RefreshCw className="w-4 h-4" />
            </button>
          </div>
        </header>

        {toast && (
          <div className="mx-6 mt-3 px-4 py-2 rounded-lg bg-slate-900 text-white text-xs font-medium shadow">
            {toast}
          </div>
        )}

        <main className="flex-1 p-6 pb-24 max-w-[1600px] w-full mx-auto">
          {activeTab === "dashboard" && (
            <Dashboard
              activeCampaign={activeCampaign}
              onNavigate={handleNavigate}
              onSelectVehicle={setSelectedVehKey}
              refreshTick={refreshTick}
            />
          )}
          {activeTab === "queues" && (
            <QueuesPage
              activeCampaign={activeCampaign}
              initialBucket={queueBucket}
              onSelectVehicle={setSelectedVehKey}
              onBlacklist={handleQuickBlacklist}
              refreshTick={refreshTick}
            />
          )}
          {activeTab === "next_fs" && (
            <NextFSPage
              activeCampaign={activeCampaign}
              onSelectVehicle={setSelectedVehKey}
              onBlacklist={handleQuickBlacklist}
              refreshTick={refreshTick}
            />
          )}
          {activeTab === "pm_vehicles" && (
            <PMVehiclesPage
              activeCampaign={activeCampaign}
              onSelectVehicle={setSelectedVehKey}
              onBlacklist={handleQuickBlacklist}
              refreshTick={refreshTick}
            />
          )}
          {activeTab === "best_roi" && (
            <BestROIPage
              activeCampaign={activeCampaign}
              onSelectVehicle={setSelectedVehKey}
              onBlacklist={handleQuickBlacklist}
              refreshTick={refreshTick}
            />
          )}
          {activeTab === "campaign_opt" && (
            <CampaignOptimizerPage
              activeCampaign={activeCampaign}
              onCampaignUpdated={updateActiveCampaign}
              onSelectVehicle={setSelectedVehKey}
              onBlacklist={handleQuickBlacklist}
              refreshTick={refreshTick}
            />
          )}
          {activeTab === "vecv_srm" && (
            <VECVSRMPage
              activeCampaign={activeCampaign}
              currentUser={currentUser}
              onSelectVehicle={setSelectedVehKey}
              onBlacklist={handleQuickBlacklist}
              onOpenUpload={() => setShowUpload(true)}
              refreshTick={refreshTick}
            />
          )}
          {activeTab === "whatsapp_report" && (
            <WhatsAppReportPage
              activeCampaign={activeCampaign}
              currentUser={currentUser}
              istLock={meta.ist_lock}
              refreshTick={refreshTick}
              onUpdated={triggerRefresh}
            />
          )}
          {activeTab === "cre_tracker" && (
            <CRETrackerPage
              activeCampaign={activeCampaign}
              onSelectVehicle={setSelectedVehKey}
              refreshTick={refreshTick}
            />
          )}
          {activeTab === "blacklist" && (
            <BlacklistEntitiesPage onRefreshAll={triggerRefresh} refreshTick={refreshTick} />
          )}
          {activeTab === "security" && (
            <UsersSecurityPage currentUser={currentUser} cloudSync={cloudSync} onRestored={triggerRefresh} />
          )}
        </main>
      </div>

      {selectedVehKey && (
        <VehicleDrawer
          vehKey={selectedVehKey}
          activeCampaign={activeCampaign}
          currentUser={currentUser}
          cres={meta.cres}
          onClose={() => setSelectedVehKey(null)}
          onSaved={triggerRefresh}
          onBlacklist={handleQuickBlacklist}
        />
      )}

      {showUpload && (
        <UploadModal onClose={() => setShowUpload(false)} onComplete={triggerRefresh} />
      )}

      <CREProgressIsland
        progress={
          currentUser?.role === "cre" && meta.my_today
            ? {
                label: `${meta.my_today.cre_name} Today`,
                connected: meta.my_today.connected,
                attempted: meta.my_today.attempted,
                unconnected: meta.my_today.unconnected,
                booked: meta.my_today.booked,
                service_done_6080: meta.my_today.service_done_6080,
                whatsapp_sent: meta.my_today.whatsapp_sent,
                daily_target: meta.my_today.daily_target,
              }
            : {
                label: "Team Today",
                connected: meta.outreach?.today_connected || 0,
                attempted: meta.outreach?.today_attempted || 0,
                unconnected: meta.outreach?.today_unconnected || 0,
                booked: meta.outreach?.today_booked || 0,
                service_done_6080: meta.outreach?.today_service_done_6080 || 0,
                whatsapp_sent: meta.outreach?.today_whatsapp || 0,
                daily_target: meta.outreach?.daily_target || 20,
              }
        }
        onOpenAudit={() => setActiveTab("cre_tracker")}
      />
    </div>
  );
}
