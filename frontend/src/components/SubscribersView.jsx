import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { SUBSCRIBERS } from "../data/subscribers";
import {
  getInitialDecisionMockOutcome,
  getMockDecisionRequestCount,
  saveInterventionDecision,
} from "../api/decisionsClient";
import FilterDropdown from "./FilterDropdown";
import SubscriberDetailPanel from "./SubscriberDetailPanel";

const PAGE_SIZE = 6;

const REVIEW_OPTIONS = ["Tümü", "İncelenmedi", "İncelendi"];
const RISK_OPTIONS = ["Tümü", "Yüksek Risk", "Orta Risk", "Düşük Risk"];
const PROB_OPTIONS = ["Azalan", "Artan"];
const DATE_OPTIONS = ["Herhangi bir gün", "Bugün", "Son 7 gün", "Son 30 gün"];

const RISK_STYLES = {
  Yüksek: {
    barBg: "bg-[#b91c1c]",
    text: "text-[#dc2626]",
    dotBg: "bg-[#dc2626]",
  },
  Orta: {
    barBg: "bg-[#d97706]",
    text: "text-[#d97706]",
    dotBg: "bg-[#d97706]",
  },
  Düşük: {
    barBg: "bg-[#047857]",
    text: "text-[#047857]",
    dotBg: "bg-[#047857]",
  },
};

function readStoredDecisions(subscribers) {
  const decisions = {};
  const validIds = new Set(subscribers.map((s) => s.id));
  try {
    const approvedRaw = JSON.parse(
      localStorage.getItem("churn-prototype-approved-subscribers")
    );
    if (Array.isArray(approvedRaw)) {
      approvedRaw
        .map(String)
        .filter((id) => validIds.has(id))
        .forEach((id) => {
          decisions[id] = "approved";
        });
    }
    const rejectedRaw = JSON.parse(
      localStorage.getItem("churn-prototype-rejected-subscribers")
    );
    if (Array.isArray(rejectedRaw)) {
      rejectedRaw
        .map(String)
        .filter((id) => validIds.has(id))
        .forEach((id) => {
          decisions[id] = "rejected";
        });
    }
  } catch {
    // Local storage may be unavailable.
  }
  return decisions;
}

function persistDecisions(decisions) {
  try {
    const approvedIds = Object.entries(decisions)
      .filter(([, state]) => state === "approved")
      .map(([id]) => id);
    const rejectedIds = Object.entries(decisions)
      .filter(([, state]) => state === "rejected")
      .map(([id]) => id);
    localStorage.setItem(
      "churn-prototype-approved-subscribers",
      JSON.stringify(approvedIds)
    );
    localStorage.setItem(
      "churn-prototype-rejected-subscribers",
      JSON.stringify(rejectedIds)
    );
  } catch {
    // Keep decisions in memory if local storage is unavailable.
  }
}

function isDemoModeEnabled() {
  try {
    return new URLSearchParams(window.location.search).get("demo") === "1";
  } catch {
    return false;
  }
}

function buildPageList(currentPage, pageCount) {
  if (pageCount <= 7) {
    return Array.from({ length: pageCount }, (_, index) => index + 1);
  }
  if (currentPage <= 4) {
    return [1, 2, 3, 4, 5, null, pageCount];
  }
  if (currentPage >= pageCount - 3) {
    return [
      1,
      null,
      pageCount - 4,
      pageCount - 3,
      pageCount - 2,
      pageCount - 1,
      pageCount,
    ];
  }
  return [1, null, currentPage - 1, currentPage, currentPage + 1, null, pageCount];
}

export default function SubscribersView({
  subscribers = SUBSCRIBERS,
  canDecide = false,
}) {
  const showDemoControls = isDemoModeEnabled();
  const [searchQuery, setSearchQuery] = useState("");
  const [reviewFilter, setReviewFilter] = useState("Tümü");
  const [riskFilter, setRiskFilter] = useState("Tümü");
  const [probSort, setProbSort] = useState("Azalan");
  const [dateFilter, setDateFilter] = useState("Herhangi bir gün");
  const [currentPage, setCurrentPage] = useState(1);
  const [selectedId, setSelectedId] = useState(() => subscribers[0]?.id ?? "1");
  const [isDetailOpen, setIsDetailOpen] = useState(true);
  const [openDropdown, setOpenDropdown] = useState(null);
  const [viewportHeight, setViewportHeight] = useState(null);
  const [emptyTopOffset, setEmptyTopOffset] = useState(40);

  const [decisions, setDecisions] = useState(() =>
    readStoredDecisions(subscribers)
  );
  const [inFlightBySubscriber, setInFlightBySubscriber] = useState({});
  const [decisionErrors, setDecisionErrors] = useState({});
  const [animatedDecisionBySubscriber, setAnimatedDecisionBySubscriber] =
    useState({});
  const [decisionMockOutcome, setDecisionMockOutcome] = useState(() =>
    getInitialDecisionMockOutcome()
  );
  const [decisionRequestCount, setDecisionRequestCount] = useState(() =>
    getMockDecisionRequestCount()
  );

  const inFlightRef = useRef(new Set());
  const filtersGroupRef = useRef(null);
  const tableRef = useRef(null);
  const tableHeadRef = useRef(null);
  const tableBodyRef = useRef(null);
  const paginationRef = useRef(null);
  const shouldFocusCurrentPageRef = useRef(false);

  // Close open filter dropdown on click outside or Escape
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

    function handleDocumentKeyDown(event) {
      if (event.key === "Escape") {
        setOpenDropdown(null);
      }
    }

    document.addEventListener("click", handleDocumentClick);
    document.addEventListener("keydown", handleDocumentKeyDown);
    return () => {
      document.removeEventListener("click", handleDocumentClick);
      document.removeEventListener("keydown", handleDocumentKeyDown);
    };
  }, [openDropdown]);

  // Measure initial six-row table height to preserve height across pagination and filtering
  useLayoutEffect(() => {
    if (viewportHeight === null && tableRef.current) {
      const measured = tableRef.current.offsetHeight;
      if (measured > 0) setViewportHeight(measured);
    }
  }, [viewportHeight]);

  // Keep empty-state overlay aligned below thead
  useEffect(() => {
    const thead = tableHeadRef.current;
    if (!thead) return;
    const syncOffset = () => setEmptyTopOffset(thead.offsetHeight);
    syncOffset();
    const observer = new ResizeObserver(syncOffset);
    observer.observe(thead);
    return () => observer.disconnect();
  }, []);

  const matchingSubscribers = useMemo(() => {
    const normalizedQuery = searchQuery.toLocaleLowerCase("tr").trim();

    const filtered = subscribers.filter((subscriber) => {
      if (normalizedQuery) {
        const nameLower = subscriber.name.toLocaleLowerCase("tr");
        const signalLower = subscriber.signal.toLocaleLowerCase("tr");
        if (
          !nameLower.includes(normalizedQuery) &&
          !signalLower.includes(normalizedQuery)
        ) {
          return false;
        }
      }

      if (reviewFilter !== "Tümü") {
        const isReviewed = Boolean(decisions[subscriber.id]);
        if (reviewFilter === "İncelendi" ? !isReviewed : isReviewed) {
          return false;
        }
      }

      if (riskFilter !== "Tümü") {
        if (riskFilter !== `${subscriber.riskLevel} Risk`) {
          return false;
        }
      }

      if (dateFilter !== "Herhangi bir gün") {
        if (dateFilter === "Bugün" && subscriber.lastLoginDays > 0) return false;
        if (dateFilter === "Son 7 gün" && subscriber.lastLoginDays > 7)
          return false;
        if (dateFilter === "Son 30 gün" && subscriber.lastLoginDays > 30)
          return false;
      }

      return true;
    });

    return filtered.sort((a, b) =>
      probSort === "Azalan"
        ? b.probabilityVal - a.probabilityVal
        : a.probabilityVal - b.probabilityVal
    );
  }, [
    subscribers,
    searchQuery,
    reviewFilter,
    riskFilter,
    dateFilter,
    probSort,
    decisions,
  ]);

  const pageCount = Math.max(1, Math.ceil(matchingSubscribers.length / PAGE_SIZE));
  const safePage = Math.min(currentPage, pageCount);
  const startIndex = (safePage - 1) * PAGE_SIZE;
  const pageSubscribers =
    viewportHeight === null
      ? subscribers.slice(0, PAGE_SIZE)
      : matchingSubscribers.slice(startIndex, startIndex + PAGE_SIZE);
  const hasSubscribers = matchingSubscribers.length > 0;

  const activeSelectedId =
    hasSubscribers && pageSubscribers.some((s) => s.id === selectedId)
      ? selectedId
      : hasSubscribers
        ? pageSubscribers[0].id
        : null;

  const selectedSubscriber = useMemo(
    () =>
      subscribers.find((item) => item.id === activeSelectedId) ??
      subscribers[0] ??
      null,
    [subscribers, activeSelectedId]
  );

  function handleSelectRow(id) {
    setSelectedId(id);
    setIsDetailOpen(true);
  }

  function handleCloseDetail() {
    setIsDetailOpen(false);
    if (!activeSelectedId || !tableBodyRef.current) return;
    const row = tableBodyRef.current.querySelector(
      `tr[data-id="${CSS.escape(activeSelectedId)}"]`
    );
    row?.focus();
  }

  async function handleCommitDecision(targetSubscriberId, decision) {
    if (!canDecide) return;
    if (inFlightRef.current.has(targetSubscriberId)) return;

    inFlightRef.current.add(targetSubscriberId);
    setInFlightBySubscriber((prev) => ({
      ...prev,
      [targetSubscriberId]: decision,
    }));
    setDecisionErrors((prev) => {
      if (!prev[targetSubscriberId]) return prev;
      const next = { ...prev };
      delete next[targetSubscriberId];
      return next;
    });

    try {
      const result = await saveInterventionDecision({
        subscriberId: targetSubscriberId,
        decision,
        outcome: decisionMockOutcome,
      });
      setDecisionRequestCount(getMockDecisionRequestCount());

      if (result.ok) {
        setDecisions((prev) => {
          const next = { ...prev, [targetSubscriberId]: decision };
          persistDecisions(next);
          return next;
        });
        setAnimatedDecisionBySubscriber((prev) => ({
          ...prev,
          [targetSubscriberId]: decision,
        }));
      } else {
        setDecisionErrors((prev) => ({
          ...prev,
          [targetSubscriberId]:
            result.message ||
            "Karar kaydedilemedi. Son kaydedilen durum korundu.",
        }));
      }
    } finally {
      inFlightRef.current.delete(targetSubscriberId);
      setInFlightBySubscriber((prev) => {
        const next = { ...prev };
        delete next[targetSubscriberId];
        return next;
      });
    }
  }

  useEffect(() => {
    if (shouldFocusCurrentPageRef.current) {
      shouldFocusCurrentPageRef.current = false;
      paginationRef.current?.querySelector('[aria-current="page"]')?.focus();
    }
  }, [safePage]);

  function handlePageChange(nextPage) {
    if (nextPage < 1 || nextPage > pageCount || nextPage === safePage) return;
    shouldFocusCurrentPageRef.current = true;
    setCurrentPage(nextPage);
  }

  const pageItems = buildPageList(safePage, pageCount);
  const buttonStyle =
    "h-8 shrink-0 rounded-md border text-xs font-medium focus-visible:outline focus-visible:outline-2 focus-visible:outline-brand-600";

  return (
    <section
      className="space-y-4"
      id="subscribersView"
      role="tabpanel"
      aria-labelledby="subscribersTab"
      data-decision-requests={decisionRequestCount}
    >
      <div className="flex flex-col xl:flex-row xl:items-center xl:justify-between gap-4 overflow-visible relative z-20">
        <div className="flex items-center gap-6">
          <h1 className="text-2xl font-bold text-slate-900 tracking-tight whitespace-nowrap">
            Abone Kayıp Analizi
          </h1>
          <div className="relative w-80">
            <span className="absolute inset-y-0 left-0 pl-3 flex items-center pointer-events-none text-slate-400">
              <svg
                className="w-4 h-4"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                viewBox="0 0 24 24"
                aria-hidden="true"
              >
                <path
                  d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
              </svg>
            </span>
            <input
              className="w-full text-xs sm:text-[13px] pl-9 pr-3 py-1.5 border border-slate-200 rounded-md bg-white text-slate-700 placeholder-slate-400 focus:outline-none focus:ring-1 focus:ring-blue-600 focus:border-blue-600 transition"
              id="searchInput"
              placeholder="Abone adı veya sinyal ara..."
              type="text"
              value={searchQuery}
              onChange={(event) => {
                setSearchQuery(event.target.value);
                setCurrentPage(1);
              }}
            />
          </div>
        </div>

        <div
          ref={filtersGroupRef}
          className="flex flex-wrap items-center gap-2.5 overflow-visible"
        >
          <FilterDropdown
            idPrefix="Review"
            prefix="İnceleme durumu"
            value={reviewFilter}
            options={REVIEW_OPTIONS}
            isOpen={openDropdown === "Review"}
            onToggle={() =>
              setOpenDropdown((prev) => (prev === "Review" ? null : "Review"))
            }
            onClose={() => setOpenDropdown(null)}
            onSelect={(val) => {
              setReviewFilter(val);
              setCurrentPage(1);
            }}
          />

          <FilterDropdown
            idPrefix="Risk"
            prefix="Risk düzeyi"
            value={riskFilter}
            options={RISK_OPTIONS}
            isOpen={openDropdown === "Risk"}
            onToggle={() =>
              setOpenDropdown((prev) => (prev === "Risk" ? null : "Risk"))
            }
            onClose={() => setOpenDropdown(null)}
            onSelect={(val) => {
              setRiskFilter(val);
              setCurrentPage(1);
            }}
          />

          <FilterDropdown
            idPrefix="Prob"
            prefix="Ayrılma Olasılığı"
            value={probSort}
            options={PROB_OPTIONS}
            isOpen={openDropdown === "Prob"}
            onToggle={() =>
              setOpenDropdown((prev) => (prev === "Prob" ? null : "Prob"))
            }
            onClose={() => setOpenDropdown(null)}
            onSelect={(val) => {
              setProbSort(val);
              setCurrentPage(1);
            }}
          />

          <FilterDropdown
            idPrefix="Date"
            prefix="Son Giriş"
            value={dateFilter}
            options={DATE_OPTIONS}
            isOpen={openDropdown === "Date"}
            onToggle={() =>
              setOpenDropdown((prev) => (prev === "Date" ? null : "Date"))
            }
            onClose={() => setOpenDropdown(null)}
            onSelect={(val) => {
              setDateFilter(val);
              setCurrentPage(1);
            }}
          />
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
        <section
          className="lg:col-span-8 bg-white border border-slate-200 rounded-lg shadow-sm overflow-hidden flex flex-col"
          data-purpose="subscribers-table-card"
        >
          <div className="relative">
            <div
              className="overflow-auto"
              id="subscriberTableViewport"
              style={
                viewportHeight ? { height: `${viewportHeight}px` } : undefined
              }
            >
              <table
                ref={tableRef}
                className="w-full text-left border-collapse"
                id="churnTable"
              >
                <thead ref={tableHeadRef}>
                  <tr className="border-b border-slate-200 text-[11px] font-semibold text-slate-500 uppercase tracking-wider bg-slate-50/75">
                    <th className="py-3 px-5 font-semibold" scope="col">
                      ABONE
                    </th>
                    <th
                      className="py-3 px-4 font-semibold whitespace-nowrap"
                      scope="col"
                    >
                      AYRILMA OLASILIĞI
                    </th>
                    <th className="py-3 px-4 font-semibold" scope="col">
                      RİSK DÜZEYİ
                    </th>
                    <th className="py-3 px-4 font-semibold" scope="col">
                      BAŞLICA RİSK SİNYALİ
                    </th>
                    <th
                      className="py-3 px-5 font-semibold text-right whitespace-nowrap"
                      scope="col"
                    >
                      SON GİRİŞ
                    </th>
                  </tr>
                </thead>
                <tbody
                  ref={tableBodyRef}
                  className="divide-y divide-slate-300 text-[13px]"
                  id="subscriberListBody"
                >
                  {pageSubscribers.map((subscriber) => {
                    const isSelected =
                      isDetailOpen && subscriber.id === activeSelectedId;
                    const riskStyle =
                      RISK_STYLES[subscriber.riskLevel] ?? RISK_STYLES.Orta;
                    const savedState = decisions[subscriber.id];
                    const decisionClass =
                      savedState === "approved"
                        ? " is-approved"
                        : savedState === "rejected"
                          ? " is-rejected"
                          : "";

                    return (
                      <tr
                        key={subscriber.id}
                        aria-pressed={isSelected ? "true" : "false"}
                        className={`subscriber-row cursor-pointer transition-colors${decisionClass}`}
                        data-id={subscriber.id}
                        role="button"
                        tabIndex={0}
                        onClick={() => handleSelectRow(subscriber.id)}
                        onKeyDown={(event) => {
                          if (event.key === "Enter" || event.key === " ") {
                            event.preventDefault();
                            handleSelectRow(subscriber.id);
                          }
                        }}
                      >
                        <td className="py-3.5 px-5">
                          <div className="font-semibold text-slate-900 leading-snug">
                            {subscriber.name}
                          </div>
                          <div className="text-[12px] text-slate-400">
                            {subscriber.plan}
                          </div>
                        </td>
                        <td className="py-3.5 px-4">
                          <div className="flex items-center space-x-2.5">
                            <span className="font-bold text-slate-800 w-9">
                              {subscriber.probability}
                            </span>
                            <div className="w-20 bg-slate-100 rounded-full h-1.5 overflow-hidden">
                              <div
                                className={`${riskStyle.barBg} h-1.5 rounded-full`}
                                style={{ width: `${subscriber.probabilityVal}%` }}
                              />
                            </div>
                          </div>
                        </td>
                        <td className="py-3.5 px-4 whitespace-nowrap">
                          <div
                            className={`flex items-center space-x-1.5 ${riskStyle.text} font-medium text-xs`}
                          >
                            <span
                              className={`inline-block w-2 h-2 rounded-full ${riskStyle.dotBg}`}
                            />
                            <span>{subscriber.riskLevel}</span>
                          </div>
                        </td>
                        <td className="py-3.5 px-4 text-slate-600 text-[12.5px] leading-tight max-w-[240px]">
                          {subscriber.signal}
                        </td>
                        <td className="py-3.5 px-5 text-right text-slate-500 text-[12.5px] whitespace-nowrap">
                          {subscriber.lastLoginText}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            <div
              className="pointer-events-none absolute inset-x-0 bottom-0"
              id="subscriberPageEmpty"
              role="status"
              style={{ top: `${emptyTopOffset}px` }}
              hidden={hasSubscribers}
            >
              <p className="grid h-full place-items-center px-5 text-center text-sm text-slate-500">
                Bu sayfada abone yok.
              </p>
            </div>
          </div>

          <div className="px-5 py-3.5 border-t border-slate-200 bg-white flex items-center justify-between text-xs text-slate-500">
            <span id="tableCountText">
              Toplam {matchingSubscribers.length} riskli abone listeleniyor
            </span>
            <span>Son güncelleme: Bugün 17:42</span>
          </div>

          <nav
            className="overflow-x-auto border-t border-slate-200 [scrollbar-width:none]"
            aria-label="Abone listesi sayfaları"
          >
            <div
              ref={paginationRef}
              className="flex w-max min-w-full items-center justify-center gap-1 px-3 py-3"
              id="subscriberPagination"
            >
              <button
                type="button"
                data-page={safePage - 1}
                disabled={safePage === 1}
                className={`${buttonStyle} w-16 border-slate-200 text-slate-600 hover:bg-slate-50 disabled:opacity-40 disabled:cursor-default`}
                onClick={() => handlePageChange(safePage - 1)}
              >
                Önceki
              </button>

              {pageItems.map((page, index) => {
                if (page === null) {
                  return (
                    <span
                      key={`ellipsis-${index}`}
                      className="grid h-8 w-8 shrink-0 place-items-center text-xs text-slate-400"
                      aria-hidden="true"
                    >
                      &hellip;
                    </span>
                  );
                }

                const active = page === safePage;
                const style = active
                  ? "border-blue-200 bg-brand-50 text-brand-600"
                  : "border-transparent text-slate-600 hover:bg-slate-50";

                return (
                  <button
                    key={page}
                    type="button"
                    data-page={page}
                    aria-label={`Sayfa ${page}`}
                    aria-current={active ? "page" : undefined}
                    className={`${buttonStyle} w-8 tabular-nums ${style}`}
                    onClick={() => handlePageChange(page)}
                  >
                    {page}
                  </button>
                );
              })}

              <button
                type="button"
                data-page={safePage + 1}
                disabled={safePage === pageCount}
                className={`${buttonStyle} w-16 border-slate-200 text-slate-600 hover:bg-slate-50 disabled:opacity-40 disabled:cursor-default`}
                onClick={() => handlePageChange(safePage + 1)}
              >
                Sonraki
              </button>
            </div>
          </nav>
        </section>

        <SubscriberDetailPanel
          subscriber={selectedSubscriber}
          isOpen={isDetailOpen}
          isVisible={hasSubscribers}
          onClose={handleCloseDetail}
          canDecide={canDecide}
          savedDecision={
            selectedSubscriber ? decisions[selectedSubscriber.id] ?? null : null
          }
          inFlightDecision={
            selectedSubscriber
              ? inFlightBySubscriber[selectedSubscriber.id] ?? null
              : null
          }
          decisionError={
            selectedSubscriber
              ? decisionErrors[selectedSubscriber.id] ?? ""
              : ""
          }
          lastAnimatedDecision={
            selectedSubscriber
              ? animatedDecisionBySubscriber[selectedSubscriber.id] ?? null
              : null
          }
          onCommitDecision={handleCommitDecision}
          showDemoControls={showDemoControls}
          decisionMockOutcome={decisionMockOutcome}
          onDecisionMockOutcomeChange={setDecisionMockOutcome}
        />
      </div>
    </section>
  );
}
