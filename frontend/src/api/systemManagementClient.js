export const SYSTEM_SETTINGS_STORAGE_KEY = "churn-prototype-system-settings";
export const USER_ACCOUNTS_STORAGE_KEY = "churn-prototype-user-accounts";

export const DEFAULT_SYSTEM_SETTINGS = {
  sessionTimeout: 30,
  notificationsEnabled: true,
};

export const DEFAULT_USER_ACCOUNTS = [
  {
    id: "admin-1",
    name: "Ahmet Çolak",
    role: "Sistem Yöneticisi",
    status: "active",
    editable: false,
  },
  {
    id: "rep-1",
    name: "Selin Yılmaz",
    role: "Müşteri İlişkileri Yetkilisi",
    status: "active",
    editable: true,
  },
];

export const MOCK_SYSTEM_SAVE_OUTCOMES = [
  { id: "success", label: "Başarılı (200)" },
  { id: "error", label: "Kayıt hatası (500)" },
];

export function getInitialSystemMockOutcome() {
  try {
    const param = new URLSearchParams(window.location.search).get("systemMock");
    if (param === "error") return "error";
  } catch {
    // Query parsing may be unavailable.
  }
  return "success";
}

export function readStoredSystemSettings() {
  try {
    const parsed = JSON.parse(
      localStorage.getItem(SYSTEM_SETTINGS_STORAGE_KEY)
    );
    const sessionTimeout =
      Number.isInteger(parsed?.sessionTimeout) &&
      parsed.sessionTimeout >= 5 &&
      parsed.sessionTimeout <= 120
        ? parsed.sessionTimeout
        : DEFAULT_SYSTEM_SETTINGS.sessionTimeout;
    const notificationsEnabled =
      typeof parsed?.notificationsEnabled === "boolean"
        ? parsed.notificationsEnabled
        : DEFAULT_SYSTEM_SETTINGS.notificationsEnabled;
    return { sessionTimeout, notificationsEnabled };
  } catch {
    return { ...DEFAULT_SYSTEM_SETTINGS };
  }
}

export function readStoredUserAccounts() {
  try {
    const parsed = JSON.parse(localStorage.getItem(USER_ACCOUNTS_STORAGE_KEY));
    if (!parsed || typeof parsed !== "object") {
      return DEFAULT_USER_ACCOUNTS.map((acc) => ({ ...acc }));
    }
    return DEFAULT_USER_ACCOUNTS.map((acc) => {
      if (!acc.editable) return { ...acc };
      const savedStatus = parsed[acc.id];
      const validStatus =
        savedStatus === "active" || savedStatus === "inactive"
          ? savedStatus
          : acc.status;
      return { ...acc, status: validStatus };
    });
  } catch {
    return DEFAULT_USER_ACCOUNTS.map((acc) => ({ ...acc }));
  }
}

export function validateSessionTimeout(rawValue) {
  const trimmed = String(rawValue ?? "").trim();
  if (!trimmed) {
    return {
      valid: false,
      value: null,
      message:
        "Oturum zaman aşımı boş bırakılamaz. 5 ile 120 dakika arasında bir tam sayı girin.",
    };
  }

  // Reject decimals (e.g. 30.5, 30,5), scientific notation, or non-integer text
  if (!/^-?\d+$/.test(trimmed)) {
    return {
      valid: false,
      value: null,
      message:
        "Oturum zaman aşımı tam sayı olmalıdır. 5 ile 120 dakika arasında bir değer girin.",
    };
  }

  const numeric = Number(trimmed);
  if (!Number.isInteger(numeric) || numeric < 5 || numeric > 120) {
    return {
      valid: false,
      value: null,
      message: "Oturum zaman aşımı 5 ile 120 dakika arasında olmalıdır.",
    };
  }

  return { valid: true, value: numeric, message: "" };
}

export async function saveAccountStatus({
  accountId,
  status,
  outcome = "success",
  delayMs = 200,
}) {
  await new Promise((resolve) => window.setTimeout(resolve, delayMs));

  if (outcome === "error") {
    return {
      ok: false,
      status: 500,
      isMock: true,
      message:
        "Hesap durumu kaydedilemedi. Önceki durum korundu; lütfen tekrar deneyin.",
    };
  }

  try {
    const current =
      JSON.parse(localStorage.getItem(USER_ACCOUNTS_STORAGE_KEY)) || {};
    current[accountId] = status;
    localStorage.setItem(USER_ACCOUNTS_STORAGE_KEY, JSON.stringify(current));
  } catch {
    return {
      ok: false,
      status: 500,
      isMock: true,
      message: "Hesap durumu bu tarayıcıda kaydedilemedi.",
    };
  }

  return {
    ok: true,
    status: 200,
    isMock: true,
    accountId,
    accountStatus: status,
  };
}

export async function saveSystemSettings({
  sessionTimeout,
  notificationsEnabled,
  outcome = "success",
  delayMs = 200,
}) {
  await new Promise((resolve) => window.setTimeout(resolve, delayMs));

  if (outcome === "error") {
    return {
      ok: false,
      status: 500,
      isMock: true,
      message:
        "Sistem ayarları kaydedilemedi. Son kaydedilen değerler geri yüklendi.",
    };
  }

  try {
    localStorage.setItem(
      SYSTEM_SETTINGS_STORAGE_KEY,
      JSON.stringify({ sessionTimeout, notificationsEnabled })
    );
  } catch {
    return {
      ok: false,
      status: 500,
      isMock: true,
      message: "Ayarlar bu tarayıcıda kaydedilemedi.",
    };
  }

  return {
    ok: true,
    status: 200,
    isMock: true,
    settings: { sessionTimeout, notificationsEnabled },
  };
}
