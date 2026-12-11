import { useEffect, useMemo, useRef, useState } from "react";
import {
  fetchInterventionRecords,
  getInitialInterventionMockMode,
  MOCK_INTERVENTION_MODES,
} from "../api/interventionsClient";
import FilterDropdown from "./FilterDropdown";

const PAGE_SIZE = 6;

const INTERVENTION_FILTER_OPTIONS = [
  "Tümü",
  "Müdahale Edildi",
  "Müdahale Edilmedi",
];

const OUTCOME_FILTER_OPTIONS = [
  "Tümü",
  "Geri döndü",
  "Geri dönmedi",
  "Sonuç bekleniyor",
];

const OUTCOME_VALUE_TO_KEY = {
  Tümü: "all",
  "Geri döndü": "returned",
  "Geri dönmedi": "notReturned",
  "Sonuç bekleniyor": "pending",
};

const INTERVENTION_VALUE_TO_KEY = {
  Tümü: "all",
  "Müdahale Edildi": "intervened",
  "Müdahale Edilmedi": "notIntervened",
};

const STATUS_STYLES = {
  returned: {
    label: "Geri döndü",
    style: "bg-emerald-100 text-emerald-800",
    colorVar: "--returned-color",
  },
  notReturned: {
    label: "Geri dönmedi",
    style: "bg-rose-100 text-rose-800",
    colorVar: "--not-returned-color",
  },
  pending: {
    label: "Sonuç bekleniyor",
    style: "bg-amber-100 text-amber-800",
    colorVar: "--pending-color",
  },
};

const DECISION_BADGE = {
  approved: {
    label: "Onaylandı",
    style: "border-emerald-200 bg-emerald-50 text-emerald-800",
  },
  rejected: {
    label: "Reddedildi",
    style: "border-rose-200 bg-rose-50 text-rose-800",
  },
  none: {
    label: "Karar verilmedi",
    style: "border-slate-200 bg-slate-50 text-slate-700",
  },
};

function isDemoModeEnabled() {
  try {
    return new URLSearchParams(window.location.search).get("demo") === "1";
  } catch {
    return false;
  }
}

function buildDistributionSlices(counts, total) {
  if (!total) return [];
  let start = 0;
  const raw = Object.entries(STATUS_STYLES).map(([status, meta]) => {
    const count = counts[status];
    const ratio = count / total;
    const end = start + ratio;
    const slice = {
      status,
      label: meta.label,
      colorVar: meta.colorVar,
      count,
      ratio,
      start,
      midpoint: start + ratio / 2,
      end,
      percent: Math.floor((count * 100) / total),
      remainder: (count * 100) % total,
    };
    start = end;
    return slice;
  });

  const remaining = 100 - raw.reduce((sum, item) => sum + item.percent, 0);
  [...raw]
    .sort((a, b) => b.remainder - a.remainder)
    .slice(0, remaining)
    .forEach((item) => {
      item.percent += 1;
    });

  return raw;
}

export default function InterventionsView({
  subscribers,
  decisions,
  startedAt,
}) {
  const showDemoControls = isDemoModeEnabled();
  const [mockMode, setMockMode] = useState(() =>
    getInitialInterventionMockMode()
  );
  const [interventionFilterLabel, setInterventionFilterLabel] =
    useState("Tümü");
  const [outcomeFilterLabel, setOutcomeFilterLabel] = useState("Tümü");
  const [openDropdown, setOpenDropdown] = useState(null);
  const [currentPage, setCurrentPage] = useState(1);
  const [selectedRecordId, setSelectedRecordId] = useState(null);
  const [records, setRecords] = useState([]);
  const [loadError, setLoadError] = useState("");
  const [nowTick, setNowTick] = useState(() => Date.now());
  const [hoveredStatus, setHoveredStatus] = useState(null);

  const filtersGroupRef = useRef(null);
  const viewportRef = useRef(null);
  const pagesRef = useRef(null);
  const distributionRef = useRef(null);
  const shouldFocusCurrentPageRef = useRef(false);

  // Fetch / compute intervention records from mock client
  useEffect(() => {
    let cancelled = false;

    async function load() {
      const response = await fetchInterventionRecords({
        subscribers,
        decisions,
        startedAt,
        now: nowTick,
        mode: mockMode,
      });
      if (cancelled) return;

      if (!response.ok) {
        setRecords([]);
        setLoadError(
          response.message ||
            "Müdahale kayıtları yüklenemedi. Lütfen tekrar deneyin."
        );
      } else {
        setLoadError("");
        setRecords(response.records);
      }
    }

    load();
    return () => {
      cancelled = true;
    };
  }, [subscribers, decisions, startedAt, nowTick, mockMode]);

  // Schedule next simulation transition if any approved record is still pending
  useEffect(() => {
    if (mockMode !== "default") return;
    let nextDue = Infinity;
    for (const record of records) {
      if (record.status === "pending" && Number.isFinite(record.dueAt)) {
        nextDue = Math.min(nextDue, record.dueAt);
      }
    }
    if (!Number.isFinite(nextDue)) return;
    const delay = Math.max(0, nextDue - Date.now()) + 20;
    const timer = window.setTimeout(() => {
      setNowTick(Date.now());
    }, delay);
    return () => window.clearTimeout(timer);
  }, [records, mockMode]);

  // Close open filter dropdown on outside click or Escape
  useEffect(() => {
    if (!openDropdown) return;

    function handleDocumentClick(event) {
      if (
        filtersGroupRef.current &&
        !filtersGroupRef.current.contains(event.target)
      ) {
        setOpenDropdown(null);
      }
    }

    function handleKeyDown(event) {
      if (event.key === "Escape") {
        setOpenDropdown(null);
      }
    }

    document.addEventListener("click", handleDocumentClick);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("click", handleDocumentClick);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [openDropdown]);

  const interventionFilterKey =
    INTERVENTION_VALUE_TO_KEY[interventionFilterLabel] ?? "all";
  const outcomeFilterKey = OUTCOME_VALUE_TO_KEY[outcomeFilterLabel] ?? "all";

  const cohort = useMemo(
    () =>
      records.filter(
        (record) =>
          interventionFilterKey === "all" ||
          record.intervened === (interventionFilterKey === "intervened")
      ),
    [records, interventionFilterKey]
  );

  const counts = useMemo(() => {
    const next = { returned: 0, notReturned: 0, pending: 0, offered: 0 };
    for (const record of cohort) {
      next[record.status] += 1;
      if (record.intervened) next.offered += 1;
    }
    return next;
  }, [cohort]);

  const filteredRecords = useMemo(
    () =>
      cohort.filter(
        (record) =>
          outcomeFilterKey === "all" || record.status === outcomeFilterKey
      ),
    [cohort, outcomeFilterKey]
  );

  const pageCount = Math.max(1, Math.ceil(filteredRecords.length / PAGE_SIZE));
  const safePage = Math.min(currentPage, pageCount);
  const startIndex = (safePage - 1) * PAGE_SIZE;
  const pageRecords = filteredRecords.slice(startIndex, startIndex + PAGE_SIZE);

  const selectedRecord = useMemo(() => {
    if (!selectedRecordId) return null;
    return (
      filteredRecords.find((item) => item.id === selectedRecordId) ??
      records.find((item) => item.id === selectedRecordId) ??
      null
    );
  }, [filteredRecords, records, selectedRecordId]);

  useEffect(() => {
    if (shouldFocusCurrentPageRef.current) {
      shouldFocusCurrentPageRef.current = false;
      pagesRef.current?.querySelector('[aria-current="page"]')?.focus();
    }
  }, [safePage]);

  function goToPage(nextPage) {
    if (nextPage < 1 || nextPage > pageCount || nextPage === safePage) return;
    shouldFocusCurrentPageRef.current = true;
    setCurrentPage(nextPage);
    if (viewportRef.current) viewportRef.current.scrollTop = 0;
  }

  const slices = useMemo(
    () => buildDistributionSlices(counts, cohort.length),
    [counts, cohort.length]
  );
  const visibleSlices = slices.filter((slice) => slice.count > 0);

  const chartBackgroundImage = useMemo(() => {
    if (!cohort.length) return undefined;
    const returnedEnd = counts.returned / cohort.length;
    const notReturnedEnd = (counts.returned + counts.notReturned) / cohort.length;
    return `conic-gradient(var(--returned-color) 0turn ${returnedEnd}turn, var(--not-returned-color) ${returnedEnd}turn ${notReturnedEnd}turn, var(--pending-color) ${notReturnedEnd}turn 1turn)`;
  }, [counts, cohort.length]);

  const chartAriaLabel = cohort.length
    ? slices
        .map((slice) => `${slice.label}: ${slice.count} (%${slice.percent})`)
        .join(", ")
    : "Bu grupta abone yok";

  function handleChartPointerMove(event) {
    if (event.pointerType === "touch" || !distributionRef.current) return;
    const bounds = distributionRef.current.getBoundingClientRect();
    const x = (event.clientX - bounds.left) / bounds.width - 0.5;
    const y = (event.clientY - bounds.top) / bounds.height - 0.5;
    if (Math.hypot(x, y) > 0.5) {
      setHoveredStatus(null);
      return;
    }
    const angle = (Math.atan2(x, -y) / (2 * Math.PI) + 1) % 1;
    const match = visibleSlices.find((slice) => angle < slice.end);
    setHoveredStatus(match ? match.status : null);
  }

  let emptyOrErrorMessage = "";
  if (loadError) {
    emptyOrErrorMessage = loadError;
  } else if (records.length === 0) {
    emptyOrErrorMessage = "Görüntülenecek müdahale kaydı bulunamadı.";
  } else if (filteredRecords.length === 0) {
    emptyOrErrorMessage = "Bu filtrelere uygun abone bulunamadı.";
  }

  const pageRangeText = filteredRecords.length
    ? `${startIndex + 1}–${Math.min(startIndex + PAGE_SIZE, filteredRecords.length)} / ${filteredRecords.length} kayıt`
    : "0 kayıt";

  return (
    <section
      className="space-y-5 pb-6"
      id="interventionsView"
      role="tabpanel"
      aria-labelledby="interventionsTab"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">
            Müdahale Sonuçları
          </h1>
        </div>

        <div
          ref={filtersGroupRef}
          className="flex flex-wrap items-center gap-2.5"
        >
          <div className="relative z-20">
            <FilterDropdown
              idPrefix="InterventionStatus"
              prefix="Müdahale Durumu"
              value={interventionFilterLabel}
              options={INTERVENTION_FILTER_OPTIONS}
              isOpen={openDropdown === "InterventionStatus"}
              onToggle={() =>
                setOpenDropdown((prev) =>
                  prev === "InterventionStatus" ? null : "InterventionStatus"
                )
              }
              onClose={() => setOpenDropdown(null)}
              onSelect={(val) => {
                setInterventionFilterLabel(val);
                setCurrentPage(1);
                if (viewportRef.current) viewportRef.current.scrollTop = 0;
              }}
            />
          </div>

          <div className="relative z-20">
            <FilterDropdown
              idPrefix="Outcome"
              prefix="Sonuç"
              value={outcomeFilterLabel}
              options={OUTCOME_FILTER_OPTIONS}
              isOpen={openDropdown === "Outcome"}
              onToggle={() =>
                setOpenDropdown((prev) =>
                  prev === "Outcome" ? null : "Outcome"
                )
              }
              onClose={() => setOpenDropdown(null)}
              onSelect={(val) => {
                setOutcomeFilterLabel(val);
                setCurrentPage(1);
                if (viewportRef.current) viewportRef.current.scrollTop = 0;
              }}
            />
          </div>

          <span className="rounded-md border border-blue-200 bg-blue-50 px-2.5 py-1 text-xs font-semibold text-blue-800">
            Simülasyon sonuçları
          </span>

          {showDemoControls && (
            <div
              id="interventionsDemoControls"
              className="flex items-center gap-1.5 text-xs text-slate-600"
            >
              <label
                htmlFor="interventionsMockModeSelect"
                className="font-medium text-slate-700"
              >
                Örnek veri
              </label>
              <select
                id="interventionsMockModeSelect"
                value={mockMode}
                onChange={(event) => {
                  setMockMode(event.target.value);
                  setSelectedRecordId(null);
                  setCurrentPage(1);
                }}
                className="rounded-md border border-slate-200 bg-white py-1 pl-2 pr-7 text-xs text-slate-700 focus:border-brand-600 focus:outline-none focus:ring-1 focus:ring-brand-600"
              >
                {MOCK_INTERVENTION_MODES.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.label}
                  </option>
                ))}
              </select>
            </div>
          )}
        </div>
      </div>

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_16rem] xl:items-start">
        <div className="min-w-0 space-y-4">
          <section
            className="min-w-0 bg-white border border-slate-200 rounded-lg shadow-sm overflow-hidden flex flex-col"
            aria-label="Müdahale takibi"
          >
            <div className="relative">
              <div
                ref={viewportRef}
                className="h-[26.625rem] overflow-auto"
                id="interventionTableViewport"
              >
                <table className="w-full min-w-[840px] table-fixed text-left border-collapse">
                  <thead className="sticky top-0 z-10 bg-slate-50">
                    <tr className="border-b border-slate-200 text-[11px] font-semibold text-slate-500 uppercase tracking-wider bg-slate-50/75">
                      <th
                        scope="col"
                        className="px-5 py-3 font-semibold w-[18%] whitespace-nowrap"
                      >
                        Abone
                      </th>
                      <th
                        scope="col"
                        className="px-4 py-3 font-semibold w-[32%] whitespace-nowrap"
                      >
                        Teklif / müdahale
                      </th>
                      <th
                        scope="col"
                        className="px-4 py-3 font-semibold w-[15%] whitespace-nowrap"
                      >
                        Önceki son giriş
                      </th>
                      <th
                        scope="col"
                        className="px-4 py-3 font-semibold w-[15%] whitespace-nowrap"
                      >
                        7 günlük takip
                      </th>
                      <th
                        scope="col"
                        className="px-5 py-3 font-semibold w-[20%] text-right"
                      >
                        Sonuç
                      </th>
                    </tr>
                  </thead>
                  <tbody
                    id="interventionRows"
                    className="divide-y divide-slate-300 text-[13px]"
                  >
                    {pageRecords.map((record) => {
                      const statusMeta = STATUS_STYLES[record.status];
                      const isSelected = record.id === selectedRecord?.id;
                      const offerText = record.intervened
                        ? record.subscriber.recommendation || "Müdahale edildi"
                        : "Müdahale edilmedi";
                      const followUpText =
                        record.sessions === null
                          ? "Takip simüle ediliyor"
                          : `${record.sessions} giriş / 7 gün`;

                      return (
                        <tr
                          key={record.id}
                          data-id={record.id}
                          role="button"
                          tabIndex={0}
                          aria-pressed={isSelected ? "true" : "false"}
                          className={`subscriber-row cursor-pointer transition-colors`}
                          onClick={() => setSelectedRecordId(record.id)}
                          onKeyDown={(event) => {
                            if (event.key === "Enter" || event.key === " ") {
                              event.preventDefault();
                              setSelectedRecordId(record.id);
                            }
                          }}
                        >
                          <th
                            scope="row"
                            className="px-5 py-3.5 text-left font-normal"
                          >
                            <div
                              className="truncate font-semibold leading-snug text-slate-900"
                              title={record.subscriber.name}
                            >
                              {record.subscriber.name}
                            </div>
                            <div
                              className="truncate text-[12px] text-slate-400"
                              title={record.subscriber.plan}
                            >
                              {record.subscriber.plan}
                            </div>
                          </th>
                          <td className="px-4 py-3.5 text-[12.5px] leading-tight text-slate-600">
                            <div
                              className="line-clamp-2 break-words"
                              title={offerText}
                            >
                              {offerText}
                            </div>
                          </td>
                          <td className="px-4 py-3.5 text-[12.5px] leading-tight text-slate-600">
                            <div className="whitespace-nowrap">
                              {record.subscriber.lastLoginText}
                            </div>
                          </td>
                          <td className="px-4 py-3.5 text-[12.5px] leading-tight text-slate-600">
                            <div className="whitespace-nowrap">
                              {followUpText}
                            </div>
                          </td>
                          <td className="whitespace-nowrap px-5 py-3.5 text-right">
                            <span
                              className={`rounded-full px-2.5 py-1 text-xs font-semibold ${statusMeta.style}`}
                            >
                              {statusMeta.label}
                            </span>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>

              <div
                className="pointer-events-none absolute inset-x-0 bottom-0 top-[42px]"
                id="interventionEmpty"
                role={loadError ? "alert" : "status"}
                hidden={!emptyOrErrorMessage}
              >
                <p
                  className={`grid h-full place-items-center px-5 text-center text-sm ${
                    loadError ? "font-medium text-rose-700" : "text-slate-500"
                  }`}
                  id="interventionEmptyText"
                >
                  {emptyOrErrorMessage}
                </p>
              </div>
            </div>

            <div className="px-5 py-3.5 border-t border-slate-200 bg-white flex items-center text-xs text-slate-500">
              <span id="interventionPageRange" className="tabular-nums">
                {pageRangeText}
              </span>
            </div>

            <nav
              className="overflow-x-auto border-t border-slate-200 [scrollbar-width:none]"
              aria-label="Müdahale takibi sayfaları"
            >
              <div className="flex w-max min-w-full items-center justify-center gap-1 px-3 py-3">
                <button
                  type="button"
                  id="interventionPrevious"
                  disabled={safePage === 1}
                  className="h-8 w-16 shrink-0 rounded-md border border-slate-200 text-xs font-medium text-slate-600 hover:bg-slate-50 disabled:opacity-40 disabled:cursor-default focus-visible:outline focus-visible:outline-2 focus-visible:outline-brand-600"
                  onClick={() => goToPage(safePage - 1)}
                >
                  Önceki
                </button>
                <div
                  ref={pagesRef}
                  id="interventionPages"
                  className="flex items-center gap-1"
                >
                  {Array.from({ length: pageCount }, (_, index) => {
                    const page = index + 1;
                    const selected = page === safePage;
                    return (
                      <button
                        key={page}
                        type="button"
                        data-page={page}
                        aria-label={`Sayfa ${page}`}
                        aria-current={selected ? "page" : undefined}
                        className={`h-8 w-8 shrink-0 rounded-md border text-xs font-medium tabular-nums focus-visible:outline focus-visible:outline-2 focus-visible:outline-brand-600 ${
                          selected
                            ? "border-blue-200 bg-brand-50 text-brand-600"
                            : "border-transparent text-slate-600 hover:bg-slate-50"
                        }`}
                        onClick={() => goToPage(page)}
                      >
                        {page}
                      </button>
                    );
                  })}
                </div>
                <button
                  type="button"
                  id="interventionNext"
                  disabled={safePage === pageCount}
                  className="h-8 w-16 shrink-0 rounded-md border border-slate-200 text-xs font-medium text-slate-600 hover:bg-slate-50 disabled:opacity-40 disabled:cursor-default focus-visible:outline focus-visible:outline-2 focus-visible:outline-brand-600"
                  onClick={() => goToPage(safePage + 1)}
                >
                  Sonraki
                </button>
              </div>
            </nav>
          </section>

          {selectedRecord && (
            <section
              id="interventionRecordDetail"
              aria-labelledby="interventionRecordDetailTitle"
              className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm"
            >
              <div className="flex items-start justify-between gap-3 border-b border-slate-200 pb-3">
                <div>
                  <h2
                    id="interventionRecordDetailTitle"
                    className="text-sm font-semibold text-slate-900"
                  >
                    Seçilen Müdahale Kaydı
                  </h2>
                  <p
                    id="interventionDetailSubscriber"
                    className="mt-0.5 text-xs text-slate-500"
                  >
                    <span className="font-semibold text-slate-800">
                      {selectedRecord.subscriber.name}
                    </span>
                    <span className="mx-1.5">•</span>
                    <span>{selectedRecord.subscriber.plan}</span>
                  </p>
                </div>
                <button
                  type="button"
                  id="closeInterventionDetailBtn"
                  aria-label="Kayıt ayrıntısını kapat"
                  className="rounded p-1 text-slate-400 hover:text-slate-600 focus-visible:outline focus-visible:outline-2 focus-visible:outline-brand-600"
                  onClick={() => setSelectedRecordId(null)}
                >
                  <svg
                    className="h-4 w-4"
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

              <dl className="mt-3 grid gap-3 text-xs sm:grid-cols-3">
                <div className="sm:col-span-3 rounded-md border border-slate-200 bg-slate-50/70 px-3 py-2.5">
                  <dt className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                    Müdahale önerisi
                  </dt>
                  <dd
                    id="interventionDetailRecommendation"
                    className="mt-1 text-[13px] leading-relaxed text-slate-800"
                  >
                    {selectedRecord.subscriber.recommendation ||
                      "Bu abone için müdahale önerisi bulunmuyor."}
                  </dd>
                </div>

                <div className="rounded-md border border-slate-200 bg-white px-3 py-2.5">
                  <dt className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                    Kayıtlı karar
                  </dt>
                  <dd className="mt-1.5">
                    {(() => {
                      const decisionMeta =
                        DECISION_BADGE[selectedRecord.decision ?? "none"] ??
                        DECISION_BADGE.none;
                      return (
                        <span
                          id="interventionDetailDecision"
                          className={`inline-block rounded-md border px-2 py-0.5 text-xs font-semibold ${decisionMeta.style}`}
                        >
                          {decisionMeta.label}
                        </span>
                      );
                    })()}
                  </dd>
                </div>

                <div className="rounded-md border border-slate-200 bg-white px-3 py-2.5">
                  <dt className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                    Örnek senaryo sonucu
                  </dt>
                  <dd className="mt-1.5">
                    <span
                      id="interventionDetailOutcome"
                      className={`inline-block rounded-full px-2.5 py-0.5 text-xs font-semibold ${STATUS_STYLES[selectedRecord.status].style}`}
                    >
                      {STATUS_STYLES[selectedRecord.status].label}
                    </span>
                  </dd>
                </div>

                <div className="rounded-md border border-slate-200 bg-white px-3 py-2.5">
                  <dt className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                    7 günlük takip
                  </dt>
                  <dd
                    id="interventionDetailFollowUp"
                    className="mt-1.5 text-xs font-semibold text-slate-800"
                  >
                    {selectedRecord.sessions === null
                      ? "Takip simüle ediliyor"
                      : `${selectedRecord.sessions} giriş / 7 gün`}
                  </dd>
                </div>
              </dl>
            </section>
          )}
        </div>

        <aside
          className="order-first rounded-lg border border-slate-200 bg-white shadow-sm xl:order-last"
          aria-labelledby="interventionSummaryTitle"
        >
          <h2
            id="interventionSummaryTitle"
            className="border-b border-slate-200 px-4 py-3 text-sm font-semibold text-slate-900"
          >
            Sonuç özeti
          </h2>
          <dl className="grid grid-cols-2 gap-2.5 p-3 sm:grid-cols-5 xl:grid-cols-1">
            <div className="flex min-w-0 items-center justify-between gap-2 rounded-md border border-slate-200 bg-white px-3 py-2.5">
              <dt className="text-xs font-medium text-slate-600">
                Abone sayısı
              </dt>
              <dd
                id="interventionTotal"
                className="text-xl font-bold tabular-nums text-slate-900"
              >
                {cohort.length}
              </dd>
            </div>
            <div className="flex min-w-0 items-center justify-between gap-2 rounded-md border border-blue-200 bg-blue-50 px-3 py-2.5">
              <dt className="text-xs font-medium text-blue-800">
                Teklif sunulan
              </dt>
              <dd
                id="interventionOffered"
                className="text-xl font-bold tabular-nums text-slate-900"
              >
                {counts.offered}
              </dd>
            </div>
            <div className="flex min-w-0 items-center justify-between gap-2 rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2.5">
              <dt className="text-xs font-medium text-emerald-800">
                <span
                  className="outcome-key"
                  data-outcome="returned"
                  aria-hidden="true"
                />
                Geri döndü
              </dt>
              <dd
                id="interventionReturned"
                className="text-xl font-bold tabular-nums text-emerald-900"
              >
                {counts.returned}
              </dd>
            </div>
            <div className="flex min-w-0 items-center justify-between gap-2 rounded-md border border-rose-200 bg-rose-50 px-3 py-2.5">
              <dt className="text-xs font-medium text-rose-800">
                <span
                  className="outcome-key"
                  data-outcome="not-returned"
                  aria-hidden="true"
                />
                Geri dönmedi
              </dt>
              <dd
                id="interventionNotReturned"
                className="text-xl font-bold tabular-nums text-rose-900"
              >
                {counts.notReturned}
              </dd>
            </div>
            <div className="flex min-w-0 items-center justify-between gap-2 rounded-md border border-amber-200 bg-amber-50 px-3 py-2.5">
              <dt className="text-xs font-medium text-amber-800">
                <span
                  className="outcome-key"
                  data-outcome="pending"
                  aria-hidden="true"
                />
                Sonuç bekleniyor
              </dt>
              <dd
                id="interventionPending"
                className="text-xl font-bold tabular-nums text-amber-900"
              >
                {counts.pending}
              </dd>
            </div>
          </dl>

          <figure className="border-t border-slate-200 px-4 py-4">
            <figcaption className="text-sm font-semibold text-slate-900">
              Sonuç dağılımı
            </figcaption>
            <div
              ref={distributionRef}
              id="interventionDistribution"
              className="relative mx-auto mt-3 aspect-square w-36 max-w-full rounded-full bg-slate-100"
              role="img"
              aria-label={chartAriaLabel}
              style={
                chartBackgroundImage
                  ? { backgroundImage: chartBackgroundImage }
                  : undefined
              }
              onPointerMove={handleChartPointerMove}
              onPointerLeave={() => setHoveredStatus(null)}
            >
              {visibleSlices.map((slice) => (
                <div
                  key={`slice-${slice.status}`}
                  className="distribution-slice"
                  aria-hidden="true"
                  data-hovered={
                    hoveredStatus === slice.status ? "" : undefined
                  }
                  style={{
                    backgroundImage: `conic-gradient(transparent 0turn ${slice.start}turn, var(${slice.colorVar}) ${slice.start}turn ${slice.end}turn, transparent ${slice.end}turn 1turn)`,
                  }}
                />
              ))}

              {visibleSlices.map((slice) => {
                const angle = slice.midpoint * 2 * Math.PI;
                const radius =
                  slice.ratio === 1 ? 0 : slice.ratio < 0.12 ? 37 : 27;
                const isHovered = hoveredStatus === slice.status;
                return (
                  <span
                    key={`label-${slice.status}`}
                    className="pointer-events-none absolute whitespace-nowrap text-[10px] font-bold leading-none tabular-nums text-white"
                    style={{
                      left: `${50 + Math.sin(angle) * radius}%`,
                      top: `${50 - Math.cos(angle) * radius}%`,
                      fontSize: slice.ratio <= 0.06 ? "0.5625rem" : undefined,
                      "--slice-label-scale": isHovered ? "1.0417" : undefined,
                    }}
                  >
                    %{slice.percent}
                  </span>
                );
              })}
            </div>
          </figure>
        </aside>
      </div>
    </section>
  );
}
