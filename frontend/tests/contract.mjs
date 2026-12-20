import { readFileSync } from "node:fs";
import assert from "node:assert/strict";
import * as a from "../src/api/adapters.js";
const e = JSON.parse(readFileSync(new URL("ornekler.json", import.meta.url)));
const x = e.Detail,
  d = a.detail(x),
  r = x.intervention_recommendation;
let count = 0;
function eq(value, expected) {
  assert.deepEqual(value, expected);
  count++;
}
eq(a.subscriber(e.Subscriber).id, "57");
eq(d.subscriberId, "A001");
eq(d.probabilityVal, 72);
eq(d.lastLoginDays, 4);
eq(a.detail({ ...x, last_login_at: null }).lastLoginDays, null);
eq(
  a.detail({ ...x, last_login_at: "2026-12-07T01:00:00+03:00" }).lastLoginDays,
  1,
);
eq(
  a.detail({
    ...x,
    churn: { ...x.churn, churn_probability: 0, risk_level: "Düşük" },
  }).probabilityVal,
  0,
);
eq(a.detail({ ...x, churn: { status: "failed" } }).riskLevel, null);
eq(a.detail({ ...x, loyalty: { status: "failed" } }).loyalty, null);
eq(d.loyalty.onTimePayments, 2);
eq(d.cancellationIntent, true);
eq(
  a.detail({
    ...x,
    support_message_analysis: { ...e.NLP, cancellation_intent: false },
  }).cancellationIntent,
  false,
);
eq(
  a.detail({
    ...x,
    support_message_analysis: { status: "Destek mesajı yok", category: null },
  }).cancellationIntent,
  null,
);
eq(
  a.detail({
    ...x,
    support_message_analysis: { status: "Destek mesajı sınıflandırılamadı" },
  }).classificationFailed,
  true,
);
eq(a.reviewPath(d, "57"), "/api/results/57/review");
eq(a.reviewPath(d, "58"), null);
eq(a.reviewPath({ ...d, reviewed: true }, "57"), null);
eq(a.decisionRequest(d, "approved").url, "/api/recommendations/82/decision");
for (const decision of ["approved", "rejected"])
  eq(a.detail({ ...x, decision }).canDecide, false);
eq(
  a.detail({
    ...x,
    intervention_recommendation: {
      has_recommendation: false,
      rationale: "Yok",
    },
  }).canDecide,
  false,
);
eq(
  a.detail({ ...x, intervention_recommendation: { ...r, is_current: false } })
    .canDecide,
  false,
);
eq(
  a.detail({
    ...x,
    intervention_recommendation: {
      ...r,
      resource_status: "none",
      offer_code: "guided_reengagement",
    },
  }).canDecide,
  true,
);
eq(a.outcome({ ...e.Outcome, followup_window_logins: 1 }).status, "pending");
eq(a.outcome(e.Outcome).subscriber.name, e.Subscriber.full_name);
eq(a.outcome({ ...e.Outcome, full_name: undefined }).subscriber.name, "A001");
eq(a.saveSettings(a.settings(e.Settings)), e.Settings);
eq(a.account({ ...e.User, is_protected: true }).editable, false);
eq(
  a.importSummary({
    ...e.Import,
    errors: [...e.Import.errors, ...e.Import.errors],
  }).groups.size,
  1,
);
eq(a.importSummary({ ...e.Import, imported_count: 0 }).analysisId, null);
console.log(count, "OK");
