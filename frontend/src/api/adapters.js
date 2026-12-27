const utcDay = (iso) => Date.parse(iso.slice(0, 10) + "T00:00:00Z");
const percent = new Intl.NumberFormat("tr-TR", {
  style: "percent",
  maximumFractionDigits: 2,
});
export function subscriber(x) {
  const c = x.churn,
    n = x.support_message_analysis;
  const ok =
    c.status === "completed" &&
    Number.isFinite(c.churn_probability) &&
    c.churn_probability >= 0 &&
    c.churn_probability <= 1;
  const p = ok ? c.churn_probability : null;
  const days = x.last_login_at
    ? (utcDay(x.snapshot_date) -
        utcDay(new Date(x.last_login_at).toISOString())) /
      86400000
    : null;
  const classified = n.status === "Sınıflandırıldı";
  return {
    id: x.analysis_result_id,
    analysisId: x.analysis_id,
    subscriberId: x.subscriber_id,
    name: x.full_name,
    plan: x.subscription_plan,
    snapshotDate: x.snapshot_date,
    reviewed: x.review_status === "reviewed",
    decision: x.decision,
    probabilityVal: ok ? Number((100 * p).toFixed(2)) : null,
    probability: ok ? percent.format(p) : "Analiz edilemedi",
    riskLevel: ok ? c.risk_level : null,
    badgeText: ok ? c.risk_level + " Risk" : "Analiz edilemedi",
    signal: ok ? (c.primary_risk_signal ?? "") : "",
    riskSignals: ok ? c.risk_signals : [],
    lastLoginDays: days,
    lastLoginText:
      days === null
        ? "Bilinmiyor"
        : days === 0
          ? "Kayıt günü"
          : days + " gün önce",
    messageClass: n.category,
    classificationFailed: n.status === "Destek mesajı sınıflandırılamadı",
    messageStatus: n.status,
    cancellationIntent:
      classified && typeof n.cancellation_intent === "boolean"
        ? n.cancellation_intent
        : null,
  };
}
export function detail(x) {
  const l = x.loyalty,
    r = x.intervention_recommendation,
    has = r.has_recommendation === true;
  return {
    ...subscriber(x),
    quote: x.latest_support_message,
    usageChange: l.usage_continuity?.summary ?? null,
    loyalty:
      l.status === "completed"
        ? {
            usageScore: l.usage_continuity.score,
            trend: l.usage_continuity.trend,
            subscriptionMonths: l.subscription_tenure.months,
            recentPayments: x.payments_due_last_90d,
            onTimePayments: x.payments_due_last_90d - x.late_payments_last_90d,
            paymentStatus: l.payment_regularity.status,
            score: l.combined_loyalty_score,
          }
        : null,
    recommendation: has ? r.offer_title : null,
    rationale: r.rationale,
    recommendationId: has ? r.recommendation_id : null,
    canDecide:
      has &&
      r.is_current === true &&
      !!r.recommendation_id &&
      x.decision === null,
  };
}
// The optimizer appends resource constraints in a final parenthesized sentence.
export function splitRecommendationRationale(value) {
  const text = typeof value === "string" ? value.trim() : "";
  const match = text.match(/\s+\(((?:Bütçe(?: ve destek kapasitesi)?|Destek kapasitesi) kısıtı nedeniyle [\s\S]+)\)$/u);
  return match
    ? { reason: text.slice(0, match.index).trim(), constraint: match[1] }
    : { reason: text, constraint: null };
}
export function reviewPath(row, visibleResultId) {
  return row && row.id === visibleResultId && !row.reviewed
    ? "/api/results/" + row.id + "/review"
    : null;
}
export function decisionRequest(row, decision) {
  if (
    !row.canDecide ||
    row.decision !== null ||
    !["approved", "rejected"].includes(decision)
  )
    throw Error("Karar geçersiz");
  return {
    url: "/api/recommendations/" + row.recommendationId + "/decision",
    method: "POST",
    body: JSON.stringify({ decision }),
  };
}
export function outcome(x) {
  if (x.decision !== "approved") throw Error("Onaysız takip");
  return {
    id: x.outcome_id,
    subscriberId: x.subscriber_id,
    recommendationId: x.recommendation_id,
    decision: x.decision,
    intervened: true,
    status: {
      "Sonuç bekliyor": "pending",
      "Geri döndü": "returned",
      Dönmedi: "notReturned",
    }[x.outcome_status],
    sessions: x.followup_window_logins,
    simulated: x.is_simulated_scenario,
    start: x.followup_started_at,
    end: x.followup_ends_at,
    subscriber: {
      name: x.full_name ?? x.subscriber_id,
      plan: x.subscription_plan ?? null,
      recommendation: x.offer_title,
    },
  };
}
export const account = (x) => ({
  id: x.user_id,
  name: x.display_name,
  role: x.role,
  status: x.status,
  editable: !x.is_protected,
});
export const settings = (x) => ({
  sessionTimeout: x.session_timeout_minutes,
  notificationsEnabled: x.notifications_enabled,
});
export const saveSettings = (x) => ({
  session_timeout_minutes: x.sessionTimeout,
  notifications_enabled: x.notificationsEnabled,
});
export function importSummary(x) {
  const groups = new Map();
  for (const { row, message } of x.errors)
    groups.set(row, [...(groups.get(row) ?? []), message]);
  return {
    groups,
    accepted: x.imported_count,
    rejected: x.rejected_count,
    analysisId: x.imported_count > 0 ? (x.analysis_id ?? null) : null,
  };
}
