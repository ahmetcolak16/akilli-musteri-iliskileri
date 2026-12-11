import { useEffect, useRef, useState } from "react";

export const DEMO_ROLES = [
  {
    id: "admin",
    name: "Ahmet Çolak",
    roleTitle: "Sistem Yöneticisi",
    initials: "AÇ",
    canViewSystemManagement: true,
    canDecideInterventions: false,
  },
  {
    id: "representative",
    name: "Selin Yılmaz",
    roleTitle: "Müşteri İlişkileri Yetkilisi",
    initials: "SY",
    canViewSystemManagement: false,
    canDecideInterventions: true,
  },
];

const NAV_TABS = [
  {
    id: "subscribersTab",
    key: "subscribers",
    label: "Aboneler",
    controls: "subscribersView",
    interactive: true,
  },
  {
    id: "interventionsTab",
    key: "interventions",
    label: "Müdahale Sonuçları",
    controls: "interventionsView",
    interactive: true,
  },
  {
    id: "outcomePreviewTab",
    key: "outcomePreview",
    label: "Sonuç Önizleme",
    controls: "outcomePreviewView",
    interactive: true,
  },
  {
    id: "dataUploadTab",
    key: "dataUpload",
    label: "Veri Yükle",
    controls: "dataUploadView",
    interactive: true,
  },
  {
    id: "systemManagementTab",
    key: "systemManagement",
    label: "Sistem Yönetimi",
    controls: "systemManagementView",
    interactive: true,
    adminOnly: true,
  },
];

export default function Header({
  activeTab,
  onTabChange,
  currentRole,
  onRoleChange,
}) {
  const [isDark, setIsDark] = useState(
    () => document.documentElement.dataset.theme === "dark"
  );
  const [notificationsOpen, setNotificationsOpen] = useState(false);
  const [roleMenuOpen, setRoleMenuOpen] = useState(false);

  const notificationBellRef = useRef(null);
  const notificationPanelRef = useRef(null);
  const roleButtonRef = useRef(null);
  const roleMenuRef = useRef(null);

  useEffect(() => {
    function handleDocumentClick(event) {
      if (
        notificationsOpen &&
        notificationPanelRef.current &&
        notificationBellRef.current &&
        !notificationPanelRef.current.contains(event.target) &&
        !notificationBellRef.current.contains(event.target)
      ) {
        setNotificationsOpen(false);
      }

      if (
        roleMenuOpen &&
        roleMenuRef.current &&
        roleButtonRef.current &&
        !roleMenuRef.current.contains(event.target) &&
        !roleButtonRef.current.contains(event.target)
      ) {
        setRoleMenuOpen(false);
      }
    }

    function handleKeyDown(event) {
      if (event.key !== "Escape") return;
      if (notificationsOpen) {
        setNotificationsOpen(false);
        notificationBellRef.current?.focus();
      }
      if (roleMenuOpen) {
        setRoleMenuOpen(false);
        roleButtonRef.current?.focus();
      }
    }

    document.addEventListener("click", handleDocumentClick);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("click", handleDocumentClick);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [notificationsOpen, roleMenuOpen]);

  function handleThemeToggle() {
    const root = document.documentElement;
    const nextTheme = root.dataset.theme === "dark" ? "light" : "dark";
    root.setAttribute("data-theme-switching", "");
    root.dataset.theme = nextTheme;
    setIsDark(nextTheme === "dark");
    void root.offsetWidth;
    root.removeAttribute("data-theme-switching");
    try {
      localStorage.setItem("churn-prototype-theme", nextTheme);
    } catch {
      // Theme storage may be unavailable.
    }
  }

  const visibleTabs = NAV_TABS.filter(
    (tab) => !tab.adminOnly || currentRole.canViewSystemManagement
  );

  return (
    <header className="w-full shrink-0 bg-white border-b border-slate-200 sticky top-0 z-30 px-3 sm:px-6 py-2.5 flex items-center justify-between gap-2">
      <div className="flex min-w-0 items-center gap-3 sm:gap-6">
        <div className="w-8 h-8 shrink-0 bg-[#0d2352] rounded flex items-center justify-center text-white font-bold text-lg tracking-wider shadow-sm">
          X
        </div>
        <nav aria-label="Ana ekranlar">
          <div
            className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs sm:gap-x-6 sm:text-sm"
            id="dashboardTabs"
            role="tablist"
            aria-label="Ana ekranlar"
          >
            {visibleTabs.map((tab) => {
              const isSelected = tab.key === activeTab;
              return (
                <button
                  key={tab.id}
                  type="button"
                  className={`dashboard-tab${tab.id === "interventionsTab" ? " relative" : ""}`}
                  id={tab.id}
                  role="tab"
                  aria-selected={isSelected ? "true" : "false"}
                  aria-controls={tab.controls}
                  tabIndex={isSelected ? 0 : -1}
                  onClick={() => {
                    if (tab.interactive) onTabChange(tab.key);
                  }}
                  onKeyDown={(event) => {
                    const interactiveTabs = visibleTabs.filter(
                      (item) => item.interactive
                    );
                    const index = interactiveTabs.findIndex(
                      (item) => item.key === tab.key
                    );
                    if (index === -1) return;
                    const nextMap = {
                      ArrowLeft:
                        (index + interactiveTabs.length - 1) %
                        interactiveTabs.length,
                      ArrowRight: (index + 1) % interactiveTabs.length,
                      Home: 0,
                      End: interactiveTabs.length - 1,
                    };
                    const nextIndex = nextMap[event.key];
                    if (nextIndex === undefined) return;
                    event.preventDefault();
                    const nextTab = interactiveTabs[nextIndex];
                    onTabChange(nextTab.key);
                    document.getElementById(nextTab.id)?.focus();
                  }}
                >
                  {tab.label}
                </button>
              );
            })}
          </div>
        </nav>
      </div>

      <div className="flex shrink-0 items-center gap-3 sm:gap-5">
        <button
          id="themeToggle"
          className="grid h-8 w-8 shrink-0 place-items-center rounded-md text-slate-500 hover:bg-slate-50 hover:text-slate-700 focus-visible:outline focus-visible:outline-2 focus-visible:outline-brand-600"
          type="button"
          aria-label="Koyu tema"
          aria-pressed={isDark ? "true" : "false"}
          onClick={handleThemeToggle}
        >
          <svg
            data-theme-icon="moon"
            className="h-5 w-5"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.75"
            strokeLinecap="round"
            strokeLinejoin="round"
            aria-hidden="true"
          >
            <path d="M20.9 13.35A9 9 0 0 1 10.65 3.1 9 9 0 1 0 20.9 13.35Z" />
          </svg>
          <svg
            data-theme-icon="sun"
            className="h-5 w-5"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.75"
            strokeLinecap="round"
            aria-hidden="true"
          >
            <circle cx="12" cy="12" r="4" />
            <path d="M12 2v2m0 16v2M2 12h2m16 0h2M4.9 4.9l1.4 1.4m11.4 11.4 1.4 1.4m0-14.2-1.4 1.4M6.3 17.7l-1.4 1.4" />
          </svg>
        </button>

        <button
          ref={notificationBellRef}
          id="notificationBell"
          aria-expanded={notificationsOpen ? "true" : "false"}
          aria-controls="notificationPanel"
          aria-label="Bildirimler"
          className="text-slate-500 hover:text-slate-700 transition relative p-1"
          type="button"
          onClick={() => {
            setRoleMenuOpen(false);
            setNotificationsOpen((prev) => !prev);
          }}
        >
          <svg
            className="w-5 h-5"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.75"
            viewBox="0 0 24 24"
            aria-hidden="true"
          >
            <path
              d="M14.857 17.082a23.848 23.848 0 005.454-1.31A8.967 8.967 0 0118 9.75v-.7V9A6 6 0 006 9v.75a8.967 8.967 0 01-2.312 6.022c1.733.64 3.56 1.085 5.455 1.31m5.714 0a24.255 24.255 0 01-5.714 0m5.714 0a3 3 0 11-5.714 0"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </svg>
        </button>

        <section
          ref={notificationPanelRef}
          id="notificationPanel"
          aria-labelledby="notificationTitle"
          className={`${
            notificationsOpen ? "" : "hidden "
          }absolute right-3 top-full mt-2 w-[min(20rem,calc(100vw-1.5rem))] overflow-hidden rounded-lg border border-slate-200 bg-white shadow-lg sm:right-6`}
        >
          <h2
            id="notificationTitle"
            className="border-b border-slate-100 px-4 py-3 text-sm font-semibold text-slate-900"
          >
            Bildirimler
          </h2>
          <p id="notificationEmpty" className="px-4 py-5 text-sm text-slate-500">
            Henüz bildirim yok.
          </p>
        </section>

        <div className="h-6 w-px bg-slate-200" />

        <div className="relative">
          <button
            ref={roleButtonRef}
            id="demoRoleButton"
            type="button"
            className="flex items-center space-x-2.5 rounded-md text-left focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-600"
            aria-expanded={roleMenuOpen ? "true" : "false"}
            aria-controls="demoRoleMenu"
            aria-label={`Aktif demo rolü: ${currentRole.name}, ${currentRole.roleTitle}. Rol değiştirmek için tıklayın.`}
            onClick={() => {
              setNotificationsOpen(false);
              setRoleMenuOpen((prev) => !prev);
            }}
          >
            <div className="w-8 h-8 rounded-full bg-blue-100 text-[#1d4ed8] flex items-center justify-center font-bold text-xs">
              {currentRole.initials}
            </div>
            <div className="hidden flex-col text-left md:flex">
              <span className="text-[13px] font-semibold text-slate-900 leading-tight">
                {currentRole.name}
              </span>
              <span className="text-[11px] text-slate-400 font-normal leading-tight">
                {currentRole.roleTitle}
              </span>
            </div>
          </button>

          {roleMenuOpen && (
            <div
              ref={roleMenuRef}
              id="demoRoleMenu"
              className="absolute right-0 top-full mt-2 w-64 overflow-hidden rounded-lg border border-slate-200 bg-white py-1.5 shadow-lg z-40"
              role="menu"
              aria-label="Demo rolü seç"
            >
              <p className="border-b border-slate-100 px-3 py-2 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                Demo rolü değiştir
              </p>
              {DEMO_ROLES.map((role) => {
                const selected = role.id === currentRole.id;
                return (
                  <button
                    key={role.id}
                    type="button"
                    role="menuitemradio"
                    aria-checked={selected ? "true" : "false"}
                    className={`w-full px-3 py-2 text-left text-xs hover:bg-slate-50 flex items-center justify-between gap-2 ${
                      selected ? "bg-blue-50/50 font-semibold text-brand-600" : "text-slate-700"
                    }`}
                    onClick={() => {
                      onRoleChange(role);
                      setRoleMenuOpen(false);
                      roleButtonRef.current?.focus();
                    }}
                  >
                    <span>
                      <span className="block text-[13px] text-slate-900">{role.name}</span>
                      <span className="block text-[11px] font-normal text-slate-500">
                        {role.roleTitle}
                      </span>
                    </span>
                    {selected && (
                      <span className="text-[11px] font-semibold text-brand-600">Aktif</span>
                    )}
                  </button>
                );
              })}
            </div>
          )}
        </div>
      </div>
    </header>
  );
}
