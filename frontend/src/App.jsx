import { useMemo, useRef, useState } from "react";
import Header, { DEMO_ROLES } from "./components/Header";
import DataUploadView from "./components/DataUploadView";
import SubscribersView from "./components/SubscribersView";
import { SUBSCRIBERS } from "./data/subscribers";
import { DETAIL_EDGE_TEST_SUBSCRIBERS } from "./data/detailTestFixtures";

function isDetailEdgeTestEnabled() {
  try {
    return new URLSearchParams(window.location.search).get("detailTest") === "1";
  } catch {
    return false;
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

  function handleTabChange(nextTab) {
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
        onRoleChange={setCurrentRole}
      />
      <main
        ref={mainRef}
        className="flex min-h-0 flex-1 w-full max-w-[1536px] mx-auto px-6 pt-6 flex-col space-y-4 overflow-y-auto overscroll-contain"
      >
        {activeTab === "subscribers" && (
          <SubscribersView
            subscribers={subscribersData}
            canDecide={currentRole.canDecideInterventions}
          />
        )}
        {activeTab === "dataUpload" && <DataUploadView />}
      </main>
    </>
  );
}
