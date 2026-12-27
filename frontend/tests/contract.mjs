import { readFileSync } from "node:fs";
import assert from "node:assert/strict";
import * as a from "../src/api/adapters.js";
import { isAlreadyImported } from "../src/api/importsClient.js";
import { shouldOpenTour, markTourSeen } from "../src/tourPreference.js";
import { loadWorkspace } from "../src/api/workspace.js";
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
const duplicateMessage = "Yinelenen kayıt: DEMO-001 abonesinin 2026-12-07 tarihli kaydı sistemde zaten var. Önceki kayıt korundu.";
const duplicateImport = { imported_count: 0, rejected_count: 1, errors: [{ row: 2, message: duplicateMessage }] };
eq(isAlreadyImported(duplicateImport), true);
eq(isAlreadyImported({ ...duplicateImport, imported_count: 1 }), false);
eq(isAlreadyImported({ ...duplicateImport, rejected_count: 2 }), false);
eq(isAlreadyImported({ ...duplicateImport, errors: [{row: 2, message: duplicateMessage + " · Geçersiz ödeme"}] }), false);
eq(isAlreadyImported({ ...duplicateImport, errors: [{row: 2, message: "Yinelenen kayıt: aynı dosyada tekrar"}] }), false);
eq(isAlreadyImported(e.Import), false);
const baseReason = "Yüksek risk ve kullanım düşüşü (Hareketsiz) nedeniyle indirim önerildi.";
for (const type of ["Bütçe", "Destek kapasitesi", "Bütçe ve destek kapasitesi"]) {
  const constraint = `${type} kısıtı nedeniyle 'Esnek Ödeme Planı ve Fatura Desteği' yerine 'Özel Tutundurma İndirimi (%20 - 1 Ay)' seçildi.`;
  eq(a.splitRecommendationRationale(`${baseReason} (${constraint})`), { reason: baseReason, constraint });
}
eq(a.splitRecommendationRationale(baseReason), { reason: baseReason, constraint: null });
eq(a.splitRecommendationRationale(null), { reason: "", constraint: null });
eq(a.splitRecommendationRationale("Ek bir açıklama (örnek)."), { reason: "Ek bir açıklama (örnek).", constraint: null });
const tourStorage = new Map();
Object.defineProperty(globalThis, "localStorage", {
  configurable: true,
  value: {
    getItem: (key) => tourStorage.get(key) ?? null,
    setItem: (key, value) => tourStorage.set(key, value),
  },
});
const staff = { user_id: "1", role: "Müşteri İlişkileri Yetkilisi" };
const otherStaff = { ...staff, user_id: "2" };
const admin = { ...staff, role: "Sistem Yöneticisi" };
eq(shouldOpenTour(staff), true);
markTourSeen(staff);
eq(shouldOpenTour(staff), false);
eq(shouldOpenTour(otherStaff), true);
eq(shouldOpenTour(admin), true);
tourStorage.set(`ami-guided-tour-v1:${otherStaff.user_id}:${otherStaff.role}`, "seen");
eq(shouldOpenTour(otherStaff), false);
tourStorage.clear();
eq(shouldOpenTour(staff), true);
Object.defineProperty(globalThis, "localStorage", {
  configurable: true,
  get() { throw Error("Storage blocked"); },
});
eq(shouldOpenTour(admin), true);
markTourSeen(admin);
eq(shouldOpenTour(admin), false);
eq(shouldOpenTour(staff), true);
delete globalThis.localStorage;
const signal = new AbortController().signal;
const job = { analysis_id: "42", status: "completed" };
const calls = [];
eq(await loadWorkspace(async (path, options) => {
  calls.push(path);
  assert.equal(options.signal, signal);
  return path.endsWith("/latest") ? { analysis_id: "42" } : job;
}, signal), { id: "42", job, problem: "" });
eq(calls, ["/analyses/latest", "/analyses/42"]);
eq(await loadWorkspace(async () => ({ analysis_id: null }), signal), { id: null, job: null, problem: "" });
eq((await loadWorkspace(async (path) => {
  if (path.endsWith("/latest")) return { analysis_id: "42" };
  throw Error("detail failed");
}, signal)).problem, "detail failed");
eq((await loadWorkspace(async (path) => path.endsWith("/latest") ? { analysis_id: "42" } : { ...job, analysis_id: "43" }, signal)).job, null);
await assert.rejects(loadWorkspace(async () => { throw Error("latest failed"); }, signal), /latest failed/);
count++;
await assert.rejects(loadWorkspace(async (path) => {
  if (path.endsWith("/latest")) return { analysis_id: "42" };
  throw Object.assign(Error("unauthorized"), { status: 401 });
}, signal), /unauthorized/);
count++;
console.log(count, "OK");
