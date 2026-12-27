import { useState } from "react";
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
  user,
  logout,
  onHelp,
}) {
  const [isDark, setIsDark] = useState(
    () => document.documentElement.dataset.theme === "dark",
  );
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
    (tab) => !tab.adminOnly || currentRole.canViewSystemManagement,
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
                      (item) => item.interactive,
                    );
                    const index = interactiveTabs.findIndex(
                      (item) => item.key === tab.key,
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
          id="helpToggle"
          className="grid h-8 w-8 shrink-0 place-items-center rounded-md text-slate-500 hover:bg-slate-50 hover:text-slate-700 focus-visible:outline focus-visible:outline-2 focus-visible:outline-brand-600"
          type="button"
          aria-label="Uygulama rehberi"
          title="Uygulama rehberi"
          onClick={onHelp}
        >
          <svg className="h-5 w-5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <circle cx="12" cy="12" r="9" />
            <path d="M9.1 9a3 3 0 0 1 5.9.5c0 2-3 2.3-3 4.2M12 17h.01" />
          </svg>
        </button>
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
        <div className="hidden md:block text-right text-xs">
          <strong>{user.display_name}</strong>
          <div>{user.role}</div>
        </div>
        <button className="secondary" onClick={logout}>
          Çıkış
        </button>
      </div>
    </header>
  );
}
