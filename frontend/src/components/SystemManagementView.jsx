import { useRef, useState } from "react";
import {
  getInitialSystemMockOutcome,
  MOCK_SYSTEM_SAVE_OUTCOMES,
  readStoredSystemSettings,
  readStoredUserAccounts,
  saveAccountStatus,
  saveSystemSettings,
  validateSessionTimeout,
} from "../api/systemManagementClient";

function isDemoModeEnabled() {
  try {
    return new URLSearchParams(window.location.search).get("demo") === "1";
  } catch {
    return false;
  }
}

export default function SystemManagementView() {
  const showDemoControls = isDemoModeEnabled();
  const [mockOutcome, setMockOutcome] = useState(() =>
    getInitialSystemMockOutcome()
  );

  // User accounts state
  const [accounts, setAccounts] = useState(() => readStoredUserAccounts());
  const [editingAccountId, setEditingAccountId] = useState(null);
  const [draftAccountStatus, setDraftAccountStatus] = useState("active");
  const [isSavingAccount, setIsSavingAccount] = useState(false);
  const [accountStatusMessage, setAccountStatusMessage] = useState("");
  const [accountStatusTone, setAccountStatusTone] = useState("info");

  // System settings state
  const [savedSettings, setSavedSettings] = useState(() =>
    readStoredSystemSettings()
  );
  const [timeoutInput, setTimeoutInput] = useState(() =>
    String(readStoredSystemSettings().sessionTimeout)
  );
  const [notificationsEnabled, setNotificationsEnabled] = useState(
    () => readStoredSystemSettings().notificationsEnabled
  );
  const [timeoutError, setTimeoutError] = useState("");
  const [isSavingSettings, setIsSavingSettings] = useState(false);
  const [settingsMessage, setSettingsMessage] = useState("");
  const [settingsTone, setSettingsTone] = useState("info");

  const editButtonRef = useRef(null);
  const editHeadingRef = useRef(null);

  const editingAccount =
    accounts.find((acc) => acc.id === editingAccountId) ?? null;

  function openAccountEditor(account) {
    setAccountStatusMessage("");
    if (editingAccountId === account.id) {
      closeAccountEditor();
      return;
    }
    setDraftAccountStatus(account.status);
    setEditingAccountId(account.id);
    requestAnimationFrame(() => {
      editHeadingRef.current?.focus();
    });
  }

  function closeAccountEditor() {
    setEditingAccountId(null);
    requestAnimationFrame(() => {
      editButtonRef.current?.focus();
    });
  }

  async function handleAccountSubmit(event) {
    event.preventDefault();
    if (!editingAccount || isSavingAccount) return;

    setIsSavingAccount(true);
    setAccountStatusMessage("");

    try {
      const result = await saveAccountStatus({
        accountId: editingAccount.id,
        status: draftAccountStatus,
        outcome: mockOutcome,
      });

      if (result.ok) {
        setAccounts((prev) =>
          prev.map((acc) =>
            acc.id === editingAccount.id
              ? { ...acc, status: result.accountStatus }
              : acc
          )
        );
        closeAccountEditor();
        setAccountStatusTone("info");
        setAccountStatusMessage(
          `${editingAccount.name} hesabının durumu ${
            result.accountStatus === "active" ? "Etkin" : "Pasif"
          } olarak kaydedildi.`
        );
      } else {
        setDraftAccountStatus(editingAccount.status);
        setAccountStatusTone("error");
        setAccountStatusMessage(
          result.message || "Hesap durumu kaydedilemedi. Önceki durum korundu."
        );
      }
    } finally {
      setIsSavingAccount(false);
    }
  }

  async function handleSettingsSubmit(event) {
    event.preventDefault();
    if (isSavingSettings) return;

    setSettingsMessage("");
    const validation = validateSessionTimeout(timeoutInput);
    if (!validation.valid) {
      setTimeoutError(validation.message);
      return;
    }

    setTimeoutError("");
    setIsSavingSettings(true);

    try {
      const result = await saveSystemSettings({
        sessionTimeout: validation.value,
        notificationsEnabled,
        outcome: mockOutcome,
      });

      if (result.ok) {
        setSavedSettings(result.settings);
        setTimeoutInput(String(result.settings.sessionTimeout));
        setNotificationsEnabled(result.settings.notificationsEnabled);
        setSettingsTone("info");
        setSettingsMessage("Ayarlar kaydedildi.");
      } else {
        // Restore last saved settings on save error (FR-049)
        setTimeoutInput(String(savedSettings.sessionTimeout));
        setNotificationsEnabled(savedSettings.notificationsEnabled);
        setSettingsTone("error");
        setSettingsMessage(
          result.message ||
            "Sistem ayarları kaydedilemedi. Son kaydedilen değerler geri yüklendi."
        );
      }
    } finally {
      setIsSavingSettings(false);
    }
  }

  return (
    <section
      className="pb-6 text-slate-900"
      id="systemManagementView"
      role="tabpanel"
      aria-labelledby="systemManagementTab"
      tabIndex={0}
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-bold tracking-tight">Sistem Yönetimi</h1>
        {showDemoControls && (
          <div
            id="systemDemoControls"
            className="flex items-center gap-2 text-xs text-slate-600"
          >
            <label
              htmlFor="systemMockOutcomeSelect"
              className="font-medium text-slate-700"
            >
              Örnek kayıt yanıtı
            </label>
            <select
              id="systemMockOutcomeSelect"
              value={mockOutcome}
              disabled={isSavingAccount || isSavingSettings}
              onChange={(event) => setMockOutcome(event.target.value)}
              className="rounded-md border border-slate-200 bg-white py-1 pl-2 pr-7 text-xs text-slate-700 focus:border-brand-600 focus:outline-none focus:ring-1 focus:ring-brand-600 disabled:opacity-60"
            >
              {MOCK_SYSTEM_SAVE_OUTCOMES.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.label}
                </option>
              ))}
            </select>
          </div>
        )}
      </div>

      <div className="mt-4 grid items-start gap-6 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <section aria-labelledby="systemAccountsTitle" className="min-w-0">
          <h2 id="systemAccountsTitle" className="text-lg font-semibold">
            Kullanıcı Hesapları
          </h2>
          <div className="mt-3 overflow-x-auto rounded-lg border border-slate-200 bg-white">
            <table
              aria-labelledby="systemAccountsTitle"
              className="w-full text-left text-sm"
            >
              <thead className="bg-slate-50 text-xs text-slate-600">
                <tr>
                  <th scope="col" className="px-3 py-3 font-semibold sm:px-4">
                    Kullanıcı
                  </th>
                  <th scope="col" className="px-3 py-3 font-semibold sm:px-4">
                    Rol
                  </th>
                  <th scope="col" className="px-3 py-3 font-semibold sm:px-4">
                    Durum
                  </th>
                  <th scope="col" className="px-3 py-3 font-semibold sm:px-4">
                    İşlemler
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200 border-t border-slate-200">
                {accounts.map((account) => {
                  const isActive = account.status === "active";
                  const isEditingThis = editingAccountId === account.id;
                  return (
                    <tr key={account.id} data-account-id={account.id}>
                      <th scope="row" className="px-3 py-3 font-medium sm:px-4">
                        {account.name}
                      </th>
                      <td className="px-3 py-3 text-slate-700 sm:px-4">
                        {account.role}
                      </td>
                      <td
                        data-account-status=""
                        className={`px-3 py-3 sm:px-4 ${
                          isActive ? "text-emerald-800" : "text-rose-700"
                        }`}
                      >
                        {isActive ? "Etkin" : "Pasif"}
                      </td>
                      <td className="px-3 py-2 sm:px-4">
                        {account.editable ? (
                          <button
                            ref={editButtonRef}
                            type="button"
                            id="editRepresentativePermissions"
                            aria-label={`Düzenle (${account.name})`}
                            aria-controls="representativeStatusForm"
                            aria-expanded={isEditingThis ? "true" : "false"}
                            className="min-h-10 rounded-md border border-slate-200 px-3 text-xs font-medium text-brand-600 hover:bg-blue-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-600"
                            onClick={() => openAccountEditor(account)}
                          >
                            Düzenle
                          </button>
                        ) : (
                          <button
                            type="button"
                            className="min-h-10 rounded-md border border-slate-200 bg-slate-50 px-3 text-xs font-medium text-slate-500 disabled:cursor-not-allowed"
                            disabled
                          >
                            Düzenle
                          </button>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          {editingAccount && (
            <form
              id="representativeStatusForm"
              aria-labelledby="representativeStatusTitle"
              className="mt-3 space-y-3 rounded-lg border border-slate-200 bg-white p-4"
              onSubmit={handleAccountSubmit}
            >
              <h3
                ref={editHeadingRef}
                id="representativeStatusTitle"
                tabIndex={-1}
                className="text-sm font-semibold"
              >
                {editingAccount.name} hesabının durumu
              </h3>
              <p className="text-sm text-slate-600">
                Hesap durumu taslağı bu tarayıcıda saklanır.
              </p>
              <fieldset className="space-y-1 text-sm text-slate-700">
                <legend className="sr-only">Etkinlik durumu</legend>
                <label className="flex min-h-10 cursor-pointer items-center gap-3">
                  <input
                    type="radio"
                    name="accountStatus"
                    value="active"
                    checked={draftAccountStatus === "active"}
                    disabled={isSavingAccount}
                    onChange={() => setDraftAccountStatus("active")}
                    className="h-4 w-4 shrink-0 border-slate-300 text-brand-600 focus:ring-brand-600"
                  />
                  Etkin
                </label>
                <label className="flex min-h-10 cursor-pointer items-center gap-3">
                  <input
                    type="radio"
                    name="accountStatus"
                    value="inactive"
                    checked={draftAccountStatus === "inactive"}
                    disabled={isSavingAccount}
                    onChange={() => setDraftAccountStatus("inactive")}
                    className="h-4 w-4 shrink-0 border-slate-300 text-brand-600 focus:ring-brand-600"
                  />
                  Pasif
                </label>
              </fieldset>
              <div className="flex flex-wrap gap-2">
                <button
                  type="submit"
                  id="saveAccountStatusBtn"
                  disabled={isSavingAccount}
                  className="min-h-10 rounded-md bg-brand-600 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-700 disabled:cursor-not-allowed disabled:opacity-60 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-600"
                >
                  {isSavingAccount ? "Kaydediliyor..." : "Durumu kaydet"}
                </button>
                <button
                  type="button"
                  id="cancelRepresentativePermissions"
                  disabled={isSavingAccount}
                  className="min-h-10 rounded-md border border-slate-200 px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-60 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-600"
                  onClick={() => {
                    setAccountStatusMessage("");
                    closeAccountEditor();
                  }}
                >
                  Vazgeç
                </button>
              </div>
            </form>
          )}

          <p
            id="representativePermissionsStatus"
            role={accountStatusTone === "error" ? "alert" : "status"}
            className={`text-sm [&:not(:empty)]:mt-3 ${
              accountStatusTone === "error"
                ? "font-medium text-rose-700"
                : "text-slate-700"
            }`}
          >
            {accountStatusMessage}
          </p>
        </section>

        <section aria-labelledby="systemSettingsTitle" className="min-w-0">
          <h2 id="systemSettingsTitle" className="text-lg font-semibold">
            Sistem Ayarları
          </h2>
          <form
            id="systemSettingsForm"
            className="mt-3 space-y-4 rounded-lg border border-slate-200 bg-white p-4"
            noValidate
            onSubmit={handleSettingsSubmit}
          >
            <p className="text-sm text-slate-600">
              Taslak ayarlar bu tarayıcıda saklanır.
            </p>
            <div>
              <label
                htmlFor="systemSessionTimeout"
                className="block text-sm font-medium"
              >
                Oturum zaman aşımı (dakika)
              </label>
              <input
                id="systemSessionTimeout"
                type="number"
                min="5"
                max="120"
                step="1"
                value={timeoutInput}
                disabled={isSavingSettings}
                aria-invalid={timeoutError ? "true" : "false"}
                aria-describedby={
                  timeoutError
                    ? "systemSessionTimeoutError systemSessionTimeoutHelp"
                    : "systemSessionTimeoutHelp"
                }
                onChange={(event) => {
                  setTimeoutInput(event.target.value);
                  setTimeoutError("");
                  setSettingsMessage("");
                }}
                className={`mt-1 block min-h-10 w-28 rounded-md text-sm tabular-nums focus:border-brand-600 focus:ring-brand-600 ${
                  timeoutError ? "border-rose-500" : "border-slate-300"
                }`}
              />
              {timeoutError && (
                <p
                  id="systemSessionTimeoutError"
                  role="alert"
                  className="mt-1.5 text-xs font-medium text-rose-700"
                >
                  {timeoutError}
                </p>
              )}
              <p
                id="systemSessionTimeoutHelp"
                className="mt-1 text-xs text-slate-600"
              >
                5 ile 120 dakika arasında bir tam sayı girin.
              </p>
            </div>
            <label
              htmlFor="systemNotificationsEnabled"
              className="flex min-h-10 w-fit cursor-pointer items-center gap-3 text-sm font-medium"
            >
              <input
                id="systemNotificationsEnabled"
                type="checkbox"
                checked={notificationsEnabled}
                disabled={isSavingSettings}
                onChange={(event) => {
                  setNotificationsEnabled(event.target.checked);
                  setSettingsMessage("");
                }}
                className="h-4 w-4 rounded border-slate-300 text-brand-600 focus:ring-brand-600"
              />
              Sistem bildirimlerini etkinleştir
            </label>
            <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
              <button
                type="submit"
                id="saveSystemSettingsBtn"
                disabled={isSavingSettings}
                className="min-h-10 rounded-md bg-brand-600 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-700 disabled:cursor-not-allowed disabled:opacity-60 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-600"
              >
                {isSavingSettings ? "Kaydediliyor..." : "Ayarları kaydet"}
              </button>
              <p
                id="systemSettingsStatus"
                role={settingsTone === "error" ? "alert" : "status"}
                className={`text-sm ${
                  settingsTone === "error"
                    ? "font-medium text-rose-700"
                    : "text-slate-700"
                }`}
              >
                {settingsMessage}
              </p>
            </div>
          </form>
        </section>
      </div>
    </section>
  );
}
