import { useState } from "react";
import Header, { DEMO_ROLES } from "./components/Header";
import DataUploadView from "./components/DataUploadView";

export default function App() {
  const [currentRole, setCurrentRole] = useState(DEMO_ROLES[0]);

  return (
    <>
      <Header currentRole={currentRole} onRoleChange={setCurrentRole} />
      <main className="flex min-h-0 flex-1 w-full max-w-[1536px] mx-auto px-6 pt-6 flex-col space-y-4 overflow-y-auto overscroll-contain">
        <DataUploadView />
      </main>
    </>
  );
}
