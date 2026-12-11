import { useCallback, useMemo, useRef, useState } from "react";
import Header, { DEMO_ROLES } from "./components/Header";
import DataUploadView from "./components/DataUploadView";
import SubscribersView from "./components/SubscribersView";
import InterventionsView from "./components/InterventionsView";
import OutcomePreviewView from "./components/OutcomePreviewView";
import SystemManagementView from "./components/SystemManagementView";
import { SUBSCRIBERS } from "./data/subscribers";
import { DETAIL_EDGE_TEST_SUBSCRIBERS } from "./data/detailTestFixtures";

const APPROVED_STORAGE_KEY = "churn-prototype-approved-subscribers";
const REJECTED_STORAGE_KEY = "churn-prototype-rejected-subscribers";
const SIMULATED_STORAGE_KEY = "churn-prototype-simulated-interventions";

function isDetailEdgeTestEnabled() {
  try {
    return new URLSearchParams(window.location.search).get("detailTest") === "1";
  } catch {
    return false;
  }
}

function readStoredDecisions(subscribers) {
  const decisions = {};
  const validIds = new Set(subscribers.map((s) => s.id));
  try {
    const approvedRaw = JSON.parse(localStorage.getItem(APPROVED_STORAGE_KEY));
    if (Array.isArray(approvedRaw)) {
      approvedRaw
        .map(String)
        .filter((id) => validIds.has(id))
        .forEach((id) => {
          decisions[id] = "approved";
        });
    }
    const rejectedRaw = JSON.parse(localStorage.getItem(REJECTED_STORAGE_KEY));
    if (Array.isArray(rejectedRaw)) {
      rejectedRaw
        .map(String)
        .filter((id) => validIds.has(id))
        .forEach((id) => {
          decisions[id] = "rejected";
        });
    }
  } catch {
    // Local storage may be unavailable.
  }
  return decisions;
}

function readStoredStartedAt(subscribers, decisions) {
  const validIds = new Set(subscribers.map((s) => s.id));
  const startedAt = {};
  try {
    const saved = JSON.parse(localStorage.getItem(SIMULATED_STORAGE_KEY));
    if (Array.isArray(saved)) {
      for (const entry of saved) {
        if (!Array.isArray(entry)) continue;
        const [rawId, time] = entry;
        const id = String(rawId);
        if (
          validIds.has(id) &&
          decisions[id] === "approved" &&
          Number.isFinite(time) &&
          time >= 0
        ) {
          startedAt[id] = time;
        }
      }
    }
  } catch {
    // Keep simulation available in memory.
  }
  for (const [id, state] of Object.entries(decisions)) {
    if (state === "approved" && startedAt[id] === undefined) {
      startedAt[id] = Date.now();
    }
  }
  return startedAt;
}

function persistDecisions(decisions) {
  try {
    const approvedIds = Object.entries(decisions)
      .filter(([, state]) => state === "approved")
      .map(([id]) => id);
    const rejectedIds = Object.entries(decisions)
      .filter(([, state]) => state === "rejected")
      .map(([id]) => id);
    localStorage.setItem(APPROVED_STORAGE_KEY, JSON.stringify(approvedIds));
    localStorage.setItem(REJECTED_STORAGE_KEY, JSON.stringify(rejectedIds));
  } catch {
    // Keep decisions in memory if local storage is unavailable.
  }
}

function persistStartedAt(startedAt) {
  try {
    localStorage.setItem(
      SIMULATED_STORAGE_KEY,
      JSON.stringify(Object.entries(startedAt))
    );
  } catch {
    // Keep simulation timestamps in memory if local storage is unavailable.
  }
}

export default function App() {
  const [activeTab, setActiveTab] = useState("subscribers");
  const [currentRole, setCurrentRole] = useState(DEMO_ROLES[0]);
  const mainRef = useRef(null);
  const scrollPositionsRef = useRef(new Map());

  const subscribersData = useMemo(
    () =>
      isDetailEdgeTestEnabled()
        ? [...DETAIL_EDGE_TEST_SUBSCRIBERS, ...SUBSCRIBERS]
        : SUBSCRIBERS,
    []
  );

  const [decisions, setDecisions] = useState(() =>
    readStoredDecisions(subscribersData)
  );
  const [startedAt, setStartedAt] = useState(() =>
    readStoredStartedAt(subscribersData, readStoredDecisions(subscribersData))
  );

  const handleDecisionSaved = useCallback((subscriberId, decision) => {
    setDecisions((prev) => {
      const next = { ...prev, [subscriberId]: decision };
      persistDecisions(next);
      return next;
    });

    setStartedAt((prev) => {
      if (decision === "approved") {
        if (prev[subscriberId] !== undefined) return prev;
        const next = { ...prev, [subscriberId]: Date.now() };
        persistStartedAt(next);
        return next;
      }
      if (prev[subscriberId] === undefined) return prev;
      const next = { ...prev };
      delete next[subscriberId];
      persistStartedAt(next);
      return next;
    });
  }, []);

  function handleRoleChange(nextRole) {
    setCurrentRole(nextRole);
    if (activeTab === "systemManagement" && !nextRole.canViewSystemManagement) {
      setActiveTab("subscribers");
      requestAnimationFrame(() => {
        if (mainRef.current) {
          mainRef.current.scrollTop =
            scrollPositionsRef.current.get("subscribers") ?? 0;
        }
      });
    }
  }

  function handleTabChange(nextTab) {
    if (nextTab === "systemManagement" && !currentRole.canViewSystemManagement) {
      return;
    }
    if (nextTab === activeTab) return;
    if (mainRef.current) {
      scrollPositionsRef.current.set(activeTab, mainRef.current.scrollTop);
    }
    setActiveTab(nextTab);
    requestAnimationFrame(() => {
      if (mainRef.current) {
        mainRef.current.scrollTop = scrollPositionsRef.current.get(nextTab) ?? 0;
      }
    });
  }

  return (
    <>
      <Header
        activeTab={activeTab}
        onTabChange={handleTabChange}
        currentRole={currentRole}
        onRoleChange={handleRoleChange}
      />
      <main
        ref={mainRef}
        className="flex min-h-0 flex-1 w-full max-w-[1536px] mx-auto px-6 pt-6 flex-col space-y-4 overflow-y-auto overscroll-contain"
      >
        {activeTab === "subscribers" && (
          <SubscribersView
            subscribers={subscribersData}
            canDecide={currentRole.canDecideInterventions}
            decisions={decisions}
            onDecisionSaved={handleDecisionSaved}
          />
        )}
        {activeTab === "interventions" && (
          <InterventionsView
            subscribers={subscribersData}
            decisions={decisions}
            startedAt={startedAt}
          />
        )}
        {activeTab === "outcomePreview" && (
          <OutcomePreviewView
            subscribers={subscribersData}
            decisions={decisions}
            startedAt={startedAt}
          />
        )}
        {activeTab === "dataUpload" && <DataUploadView />}
        {activeTab === "systemManagement" &&
          currentRole.canViewSystemManagement && <SystemManagementView />}
      </main>
    </>
  );
}
