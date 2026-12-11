export const OBSERVATION_DELAY_MS = 2500;

export const SIMULATED_SESSIONS_WITHOUT_INTERVENTION = [
  1, 0, 2, 0, 0, 1, 0, 0, 1, 0, 2, 0, 1, 0, 2, 0, 0, 1, 0, 2, 0, 1, 0, 0, 2,
];

export const SIMULATED_SESSIONS_WITH_INTERVENTION = [
  3, 4, 2, 0, 1, 0, 2, 0, 2, 0, 5, 1, 0, 2, 1, 3, 0, 0, 3, 2, 4, 3, 3, 2, 2,
];

export const MOCK_INTERVENTION_MODES = [
  { id: "default", label: "Normal (25 kayıt)" },
  { id: "empty", label: "Boş liste" },
  { id: "error", label: "Yükleme hatası" },
];

export function getInitialInterventionMockMode() {
  try {
    const param = new URLSearchParams(window.location.search).get(
      "interventionsMock"
    );
    if (param === "empty" || param === "error") return param;
  } catch {
    // Query parsing may be unavailable.
  }
  return "default";
}

export function computeInterventionRecords({
  subscribers,
  decisions,
  startedAt,
  now = Date.now(),
}) {
  return subscribers.map((subscriber, fallbackIndex) => {
    const numericIndex = Number(subscriber.id) - 1;
    const seriesIndex =
      Number.isInteger(numericIndex) && numericIndex >= 0
        ? numericIndex
        : fallbackIndex;

    const decision = decisions[subscriber.id] ?? null;
    const start = decision === "approved" ? startedAt[subscriber.id] : undefined;

    if (start === undefined) {
      const sessions =
        SIMULATED_SESSIONS_WITHOUT_INTERVENTION[seriesIndex] ?? 0;
      return {
        id: subscriber.id,
        subscriber,
        decision,
        intervened: false,
        status: sessions > 0 ? "returned" : "notReturned",
        sessions,
        dueAt: null,
      };
    }

    const dueAt = start + OBSERVATION_DELAY_MS;
    const pending = now < dueAt;
    const sessions = pending
      ? null
      : (SIMULATED_SESSIONS_WITH_INTERVENTION[seriesIndex] ?? 0);
    const status = pending
      ? "pending"
      : sessions > 0
        ? "returned"
        : "notReturned";

    return {
      id: subscriber.id,
      subscriber,
      decision,
      intervened: true,
      status,
      sessions,
      dueAt: pending ? dueAt : null,
    };
  });
}

export async function fetchInterventionRecords({
  subscribers,
  decisions,
  startedAt,
  now = Date.now(),
  mode = "default",
  delayMs = 0,
}) {
  if (delayMs > 0) {
    await new Promise((resolve) => window.setTimeout(resolve, delayMs));
  }

  if (mode === "error") {
    return {
      ok: false,
      status: 500,
      isMock: true,
      records: [],
      message: "Müdahale kayıtları yüklenemedi. Lütfen tekrar deneyin.",
    };
  }

  if (mode === "empty") {
    return {
      ok: true,
      status: 200,
      isMock: true,
      records: [],
      message: "",
    };
  }

  return {
    ok: true,
    status: 200,
    isMock: true,
    records: computeInterventionRecords({
      subscribers,
      decisions,
      startedAt,
      now,
    }),
    message: "",
  };
}
