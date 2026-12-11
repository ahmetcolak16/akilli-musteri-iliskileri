import { useCallback, useEffect, useRef, useState } from "react";
import {
  DECISION_CONFIRMATION_DURATION_MS,
  MOCK_DECISION_OUTCOMES,
} from "../api/decisionsClient";

const RISK_DOT_CLASS = {
  Yüksek: "bg-[#dc2626]",
  Orta: "bg-[#d97706]",
  Düşük: "bg-[#047857]",
};

const DECISION_COPY = {
  approved: {
    defaultLabel: "Öneri Onayla",
    confirmLabel: "Onaylamak için tekrar bas",
    savedLabel: "Öneri Onaylandı",
    savingLabel: "Onay kaydediliyor...",
  },
  rejected: {
    defaultLabel: "Öneri Reddet",
    confirmLabel: "Öneriyi reddetmek için tekrar basın",
    savedLabel: "Öneri Reddedildi",
    savingLabel: "Ret kaydediliyor...",
  },
};

export default function SubscriberDetailPanel({
  subscriber,
  isOpen,
  isVisible = true,
  onClose,
  canDecide = false,
  savedDecision = null,
  inFlightDecision = null,
  decisionError = "",
  lastAnimatedDecision = null,
  onCommitDecision,
  showDemoControls = false,
  decisionMockOutcome = "success",
  onDecisionMockOutcomeChange,
}) {
  const [pendingDecision, setPendingDecision] = useState(null);
  const [announcement, setAnnouncement] = useState("");

  const panelContentRef = useRef(null);
  const approveButtonRef = useRef(null);
  const rejectButtonRef = useRef(null);
  const confirmationTimerRef = useRef(null);

  const cancelPendingConfirmation = useCallback(() => {
    if (confirmationTimerRef.current) {
      window.clearTimeout(confirmationTimerRef.current);
      confirmationTimerRef.current = null;
    }
    setPendingDecision(null);
  }, []);

  // Reset scroll and pending confirmation when subscriber, visibility, or role changes
  useEffect(() => {
    if (panelContentRef.current) {
      panelContentRef.current.scrollTop = 0;
    }
    cancelPendingConfirmation();
    setAnnouncement("");
  }, [subscriber?.id, isOpen, canDecide, cancelPendingConfirmation]);

  // Clear timer on unmount
  useEffect(() => {
    return () => {
      if (confirmationTimerRef.current) {
        window.clearTimeout(confirmationTimerRef.current);
      }
    };
  }, []);

  // Cancel pending confirmation on outside click or Escape
  useEffect(() => {
    if (!pendingDecision) return;

    const activeBtn =
      pendingDecision === "approved"
        ? approveButtonRef.current
        : rejectButtonRef.current;

    function handleDocumentClick(event) {
      if (activeBtn && !activeBtn.contains(event.target)) {
        cancelPendingConfirmation();
        setAnnouncement("");
      }
    }

    function handleDocumentKeyDown(event) {
      if (event.key === "Escape") {
        cancelPendingConfirmation();
        setAnnouncement("");
      }
    }

    document.addEventListener("click", handleDocumentClick);
    document.addEventListener("keydown", handleDocumentKeyDown);
    return () => {
      document.removeEventListener("click", handleDocumentClick);
      document.removeEventListener("keydown", handleDocumentKeyDown);
    };
  }, [pendingDecision, cancelPendingConfirmation]);

  // Announce saved decision or error for screen readers
  useEffect(() => {
    if (decisionError) {
      setAnnouncement(decisionError);
    } else if (lastAnimatedDecision === "approved") {
      setAnnouncement(DECISION_COPY.approved.savedLabel);
    } else if (lastAnimatedDecision === "rejected") {
      setAnnouncement(DECISION_COPY.rejected.savedLabel);
    }
  }, [decisionError, lastAnimatedDecision]);

  if (!subscriber) {
    return null;
  }

  const hasSupportMessage =
    typeof subscriber.quote === "string" && subscriber.quote.trim().length > 0;
  const isClassificationUnavailable =
    hasSupportMessage &&
    (subscriber.classificationFailed || !subscriber.messageClass);

  const messageClassText = !hasSupportMessage
    ? null
    : subscriber.messageClass || "Belirlenemedi";
  const messageClassStyle =
    !hasSupportMessage ||
    isClassificationUnavailable ||
    !subscriber.messageClassColor
      ? "border-slate-200 bg-white text-slate-600"
      : subscriber.messageClassColor;

  let cancellationIntentText = "Belirlenemedi";
  let cancellationIntentStyle = "border-slate-200 bg-white text-slate-600";
  if (
    typeof subscriber.cancellationIntent === "boolean" &&
    !isClassificationUnavailable
  ) {
    cancellationIntentText = subscriber.cancellationIntent ? "Evet" : "Hayır";
    cancellationIntentStyle = subscriber.cancellationIntent
      ? "border-rose-100 bg-rose-50 text-rose-700"
      : "border-slate-200 bg-white text-slate-600";
  }

  const hasRecommendation =
    typeof subscriber.recommendation === "string" &&
    subscriber.recommendation.trim().length > 0;
  const riskSignals = Array.isArray(subscriber.riskSignals)
    ? subscriber.riskSignals.filter(Boolean)
    : subscriber.signal
      ? [subscriber.signal]
      : [];

  const isSaving = Boolean(inFlightDecision);
  const actionsDisabled = !canDecide || !hasRecommendation || isSaving;

  function handleDecisionClick(decisionType) {
    if (actionsDisabled) return;
    // Undo flow is outside this delivery; clicking an already-saved decision is a no-op.
    if (savedDecision === decisionType) return;

    if (pendingDecision !== decisionType) {
      cancelPendingConfirmation();
      setPendingDecision(decisionType);
      setAnnouncement(DECISION_COPY[decisionType].confirmLabel);
      confirmationTimerRef.current = window.setTimeout(() => {
        confirmationTimerRef.current = null;
        setPendingDecision(null);
        setAnnouncement("");
      }, DECISION_CONFIRMATION_DURATION_MS);
      return;
    }

    cancelPendingConfirmation();
    setAnnouncement(DECISION_COPY[decisionType].savingLabel);
    onCommitDecision?.(subscriber.id, decisionType);
  }

  const riskDotClass = RISK_DOT_CLASS[subscriber.riskLevel] ?? "bg-[#dc2626]";

  const approveSelected = savedDecision === "approved";
  const rejectSelected = savedDecision === "rejected";
  const approveConfirming = pendingDecision === "approved";
  const rejectConfirming = pendingDecision === "rejected";

  const approveLabel =
    inFlightDecision === "approved"
      ? DECISION_COPY.approved.savingLabel
      : approveConfirming
        ? DECISION_COPY.approved.confirmLabel
        : approveSelected
          ? DECISION_COPY.approved.savedLabel
          : DECISION_COPY.approved.defaultLabel;

  const rejectLabel =
    inFlightDecision === "rejected"
      ? DECISION_COPY.rejected.savingLabel
      : rejectConfirming
        ? DECISION_COPY.rejected.confirmLabel
        : rejectSelected
          ? DECISION_COPY.rejected.savedLabel
          : DECISION_COPY.rejected.defaultLabel;

  return (
    <aside
      className="relative lg:col-span-4 bg-white border border-slate-200 rounded-lg shadow-sm p-5 flex h-[590px] min-w-0 flex-col gap-4"
      data-purpose="customer-detail-panel"
      id="detailPanel"
      hidden={!isOpen}
      style={isVisible ? undefined : { visibility: "hidden" }}
    >
      <div className="flex shrink-0 items-start justify-between gap-2 pb-1">
        <div className="min-w-0 break-words">
          <h2
            className="text-base font-bold text-slate-900 leading-tight"
            id="panelName"
          >
            {subscriber.name}
          </h2>
          <p className="text-xs text-slate-500 mt-0.5">
            <span id="panelEmail">{subscriber.email}</span>
            <span className="mx-1">•</span>
            <span className="font-medium text-slate-700" id="panelPlan">
              {subscriber.plan}
            </span>
          </p>
        </div>

        <button
          aria-label="Detayı Kapat"
          className="text-slate-400 hover:text-slate-600 transition p-0.5 rounded cursor-pointer focus-visible:outline focus-visible:outline-2 focus-visible:outline-brand-600"
          id="closeDetailBtn"
          type="button"
          onClick={() => {
            cancelPendingConfirmation();
            onClose();
          }}
        >
          <svg
            className="w-4 h-4"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            viewBox="0 0 24 24"
            aria-hidden="true"
          >
            <path
              d="M6 18L18 6M6 6l12 12"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </svg>
        </button>
      </div>

      <div
        ref={panelContentRef}
        className="min-h-0 flex-1 space-y-4 -mr-3 overflow-y-auto pr-3 break-words [scrollbar-gutter:stable]"
        id="panelContent"
      >
        <div className="bg-slate-50 border border-slate-100 rounded-md p-3 flex items-center justify-between">
          <span className="text-xs text-slate-600 font-medium">
            30 Günlük Ayrılma Riski
          </span>
          <div className="flex items-center space-x-2">
            <span
              className="text-sm font-bold text-slate-900"
              id="panelRiskPercentage"
            >
              {subscriber.probability}
            </span>
            <span
              className={`inline-flex items-center text-[11px] font-semibold px-2 py-0.5 rounded-full border ${subscriber.badgeClass}`}
              id="panelRiskBadge"
            >
              <span
                className={`w-1.5 h-1.5 rounded-full ${riskDotClass} mr-1`}
              />
              <span id="panelRiskLevel">{subscriber.badgeText}</span>
            </span>
          </div>
        </div>

        <section className="space-y-1.5" aria-labelledby="panelLoyaltyTitle">
          <h3
            id="panelLoyaltyTitle"
            className="text-[11px] font-bold uppercase tracking-wider text-slate-700"
          >
            Abonelik ve Sadakat
          </h3>
          <dl className="divide-y divide-slate-200 rounded-md border border-slate-200 bg-slate-50/70 px-3 text-xs">
            <div className="flex items-baseline justify-between gap-3 py-2">
              <dt className="text-slate-600">Kullanım sürekliliği</dt>
              <dd
                id="panelActiveWeeks"
                className="text-right font-semibold tabular-nums text-slate-800"
              >
                Son 4 haftada {subscriber.loyalty.activeWeeks} hafta aktif
              </dd>
            </div>
            <div className="flex items-baseline justify-between gap-3 py-2">
              <dt className="text-slate-600">Abonelik süresi</dt>
              <dd
                id="panelSubscriptionMonths"
                className="text-right font-semibold tabular-nums text-slate-800"
              >
                {subscriber.loyalty.subscriptionMonths} aydır abone
              </dd>
            </div>
            <div className="flex items-baseline justify-between gap-3 py-2">
              <dt className="text-slate-600">Ödeme düzeni</dt>
              <dd
                id="panelPaymentRegularity"
                className="text-right font-semibold tabular-nums text-slate-800"
              >
                Son {subscriber.loyalty.recentPayments} ödeme:{" "}
                {subscriber.loyalty.onTimePayments} zamanında
              </dd>
            </div>
          </dl>
        </section>

        <div className="flex flex-col space-y-1.5">
          <span className="text-[11px] font-bold text-slate-700 uppercase tracking-wider">
            KULLANIM DEĞİŞİMİ
          </span>
          <div
            className="bg-slate-50/70 border border-slate-200/80 rounded-md p-3 text-[12.5px] leading-relaxed text-slate-700"
            id="panelUsageChange"
          >
            {subscriber.usageChange}
          </div>
        </div>

        <div className="flex flex-col space-y-1.5">
          <div className="flex items-center justify-between text-[11px]">
            <span className="font-bold text-slate-700 uppercase tracking-wider">
              İLGİLİ DESTEK MESAJI
            </span>
            {hasSupportMessage && subscriber.messageTime && (
              <span
                className="text-slate-400 font-normal"
                id="panelMessageDate"
              >
                {subscriber.messageTime}
              </span>
            )}
          </div>
          <div className="bg-slate-50/70 border border-slate-200/80 rounded-md p-3 flex flex-col space-y-3">
            {!hasSupportMessage ? (
              <p
                className="text-[12.5px] text-slate-600 leading-snug font-normal"
                id="panelMessageQuote"
              >
                Destek mesajı yok
              </p>
            ) : (
              <>
                <p
                  className="text-[12.5px] italic text-slate-700 leading-snug font-normal"
                  id="panelMessageQuote"
                >
                  {subscriber.quote}
                </p>
                {isClassificationUnavailable && (
                  <p
                    className="text-xs font-medium text-amber-800"
                    id="panelMessageClassificationStatus"
                  >
                    Destek mesajı sınıflandırılamadı
                  </p>
                )}
                <div className="flex items-center justify-between text-xs pt-1 border-t border-slate-200/60">
                  <span className="text-slate-500">Mesaj sınıfı:</span>
                  <span
                    className={`text-[11px] font-medium px-2 py-0.5 rounded border ${messageClassStyle}`}
                    id="panelMessageClass"
                  >
                    {messageClassText}
                  </span>
                </div>
                <div className="flex items-center justify-between border-t border-slate-200/60 pt-1 text-xs">
                  <span className="text-slate-500">İptal niyeti:</span>
                  <span
                    className={`rounded border px-2 py-0.5 text-[11px] font-medium ${cancellationIntentStyle}`}
                    id="panelCancellationIntent"
                  >
                    {cancellationIntentText}
                  </span>
                </div>
              </>
            )}
          </div>
        </div>

        <div className="flex flex-col space-y-2">
          <span className="text-[11px] font-bold text-slate-700 uppercase tracking-wider">
            ÖNERİLEN MÜDAHALE
          </span>
          {!hasRecommendation ? (
            <div
              className="bg-slate-50/70 border border-slate-200/80 rounded-md p-3 text-[12px] leading-relaxed text-slate-600"
              id="panelRecommendation"
            >
              Bu abone için müdahale önerisi bulunmuyor.
            </div>
          ) : (
            <div className="bg-[#f0f7ff] border border-blue-100 rounded-md p-3 space-y-2">
              <div className="flex items-start space-x-2.5">
                <div className="text-[#2563eb] flex-shrink-0 mt-0.5">
                  <svg
                    className="w-4 h-4"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="2"
                    viewBox="0 0 24 24"
                    aria-hidden="true"
                  >
                    <path
                      d="M9.663 17h4.673M12 3v1m6.364 1.636l-.707.707M21 12h-1M4 12H3m3.343-5.657l-.707-.707m2.828 9.9a5 5 0 117.072 0l-.548.547A3.374 3.374 0 0014 18.469V19a2 2 0 11-4 0v-.531c0-.895-.356-1.754-.988-2.386l-.548-.547z"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    />
                  </svg>
                </div>
                <p
                  className="text-[12px] leading-relaxed text-slate-800 font-normal"
                  id="panelRecommendation"
                >
                  {subscriber.recommendation}
                </p>
              </div>
              {riskSignals.length > 0 && (
                <div
                  id="panelRiskSignals"
                  className="border-t border-blue-100 pt-2 text-[11.5px] text-slate-600"
                >
                  <span className="font-semibold text-slate-700">
                    Dayandığı risk sinyali:{" "}
                  </span>
                  <span>{riskSignals.join("; ")}</span>
                </div>
              )}
            </div>
          )}
        </div>

        {decisionError && (
          <div
            id="decisionErrorBanner"
            role="alert"
            className="rounded-md border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800"
          >
            {decisionError}
          </div>
        )}

        {showDemoControls && (
          <div
            id="decisionDemoControls"
            className="rounded-md border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-600 flex items-center justify-between gap-2"
          >
            <label
              htmlFor="decisionMockOutcomeSelect"
              className="font-medium text-slate-700"
            >
              Örnek karar yanıtı
            </label>
            <select
              id="decisionMockOutcomeSelect"
              value={decisionMockOutcome}
              disabled={isSaving}
              onChange={(event) =>
                onDecisionMockOutcomeChange?.(event.target.value)
              }
              className="rounded-md border border-slate-200 bg-white py-1 pl-2 pr-7 text-xs text-slate-700 focus:border-brand-600 focus:outline-none focus:ring-1 focus:ring-brand-600 disabled:opacity-60"
            >
              {MOCK_DECISION_OUTCOMES.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.label}
                </option>
              ))}
            </select>
          </div>
        )}
      </div>

      <div className="flex shrink-0 flex-col space-y-2 pt-1">
        {!canDecide && hasRecommendation && (
          <p
            id="decisionRoleNotice"
            className="text-[11px] text-slate-500 text-center"
          >
            Müdahale kararını yalnızca Müşteri İlişkileri Yetkilisi kaydedebilir.
          </p>
        )}

        <button
          ref={approveButtonRef}
          className={`w-full font-medium text-xs py-2 px-3 rounded-md shadow-sm transition cursor-pointer border border-[#86efbd] bg-[#ddfaeb] text-[#065f46] hover:bg-[#d1fae5] active:bg-[#a7f3d0] disabled:opacity-50 disabled:cursor-not-allowed${
            approveSelected ? " is-approved" : ""
          }${approveConfirming ? " is-confirming" : ""}${
            lastAnimatedDecision === "approved" ? " play-approval" : ""
          }`}
          id="btnApprove"
          type="button"
          disabled={actionsDisabled}
          aria-pressed={approveSelected ? "true" : "false"}
          aria-busy={inFlightDecision === "approved" ? "true" : "false"}
          style={
            approveConfirming
              ? {
                  "--decision-confirmation-duration": `${DECISION_CONFIRMATION_DURATION_MS}ms`,
                }
              : undefined
          }
          onClick={() => handleDecisionClick("approved")}
        >
          <svg
            className="approval-symbol"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
            aria-hidden="true"
          >
            <circle
              className="approval-ring"
              cx="12"
              cy="12"
              r="9"
              pathLength="1"
            />
            <path
              className="approval-tick animate__bounceIn"
              d="m8.5 12 2.5 2.5 4.5-5"
            />
            <path
              className="approval-undo"
              d="M11 8l-2.5 2.5L11 13m-2.5-2.5H13a2.75 2.75 0 0 1 0 5.5h-2"
            />
          </svg>
          <span id="approvalButtonLabel">{approveLabel}</span>
        </button>

        <button
          ref={rejectButtonRef}
          className={`w-full font-medium text-xs py-2 px-3 rounded-md transition cursor-pointer border border-[#f8b6ba] bg-[#fee9e9] text-[#b91c1c] hover:bg-[#fee2e2] active:bg-[#fecaca] disabled:opacity-50 disabled:cursor-not-allowed${
            rejectSelected ? " is-rejected" : ""
          }${rejectConfirming ? " is-confirming" : ""}${
            lastAnimatedDecision === "rejected" ? " play-approval" : ""
          }`}
          id="btnReject"
          type="button"
          disabled={actionsDisabled}
          aria-pressed={rejectSelected ? "true" : "false"}
          aria-busy={inFlightDecision === "rejected" ? "true" : "false"}
          style={
            rejectConfirming
              ? {
                  "--decision-confirmation-duration": `${DECISION_CONFIRMATION_DURATION_MS}ms`,
                }
              : undefined
          }
          onClick={() => handleDecisionClick("rejected")}
        >
          <svg
            className="approval-symbol"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
            aria-hidden="true"
          >
            <circle
              className="approval-ring"
              cx="12"
              cy="12"
              r="9"
              pathLength="1"
            />
            <path
              className="approval-tick animate__bounceIn"
              d="m9 9 6 6m0-6-6 6"
            />
            <path
              className="approval-undo"
              d="M11 8l-2.5 2.5L11 13m-2.5-2.5H13a2.75 2.75 0 0 1 0 5.5h-2"
            />
          </svg>
          <span id="rejectButtonLabel">{rejectLabel}</span>
        </button>
      </div>

      <span className="sr-only" id="approvalAnnouncement" role="status">
        {announcement}
      </span>
    </aside>
  );
}
