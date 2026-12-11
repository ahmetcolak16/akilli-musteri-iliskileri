export const DECISION_CONFIRMATION_DURATION_MS = 4000;

export const MOCK_DECISION_OUTCOMES = [
  { id: "success", label: "Başarılı (200)" },
  { id: "error", label: "Kayıt hatası (500)" },
];

let requestCounter = 0;

export function getMockDecisionRequestCount() {
  return requestCounter;
}

export function resetMockDecisionRequestCount() {
  requestCounter = 0;
}

export function getInitialDecisionMockOutcome() {
  try {
    const param = new URLSearchParams(window.location.search).get(
      "decisionMock"
    );
    if (param === "error") return "error";
  } catch {
    // Query parsing may be unavailable.
  }
  return "success";
}

export async function saveInterventionDecision({
  subscriberId,
  decision,
  outcome = "success",
  delayMs = 350,
}) {
  requestCounter += 1;
  const currentRequestId = requestCounter;

  await new Promise((resolve) => {
    window.setTimeout(resolve, delayMs);
  });

  if (outcome === "error") {
    return {
      ok: false,
      status: 500,
      isMock: true,
      requestId: currentRequestId,
      subscriberId,
      decision,
      message:
        "Karar kaydedilemedi. Son kaydedilen durum korundu; lütfen tekrar deneyin.",
    };
  }

  return {
    ok: true,
    status: 200,
    isMock: true,
    requestId: currentRequestId,
    subscriberId,
    decision,
  };
}
