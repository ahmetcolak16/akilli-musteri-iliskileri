import { useEffect, useMemo, useRef, useState } from "react";
import { computeInterventionRecords } from "../api/interventionsClient";
import FilterDropdown from "./FilterDropdown";

const previewPercent = new Intl.NumberFormat("tr-TR", {
  style: "percent",
  maximumFractionDigits: 1,
});
const previewSignedPercent = new Intl.NumberFormat("tr-TR", {
  style: "percent",
  maximumFractionDigits: 1,
  signDisplay: "exceptZero",
});
const previewPoints = new Intl.NumberFormat("tr-TR", {
  maximumFractionDigits: 1,
  signDisplay: "exceptZero",
});

const formatRate = (rate) => (rate === null ? "—" : previewPercent.format(rate));

const DATE_OPTIONS = ["Tüm tarihler", "Bugün", "Son 7 gün", "Son 30 gün"];
const DATE_LABEL_TO_DAYS = {
  "Tüm tarihler": null,
  Bugün: 0,
  "Son 7 gün": 7,
  "Son 30 gün": 30,
};

const RISK_LEVEL_ORDER = ["Yüksek", "Orta", "Düşük"];

function summarizeOutcomes(records) {
  const groups = {
    intervened: { returned: 0, notReturned: 0, pending: 0 },
    untreated: { returned: 0, notReturned: 0, pending: 0 },
  };
  for (const record of records) {
    groups[record.intervened ? "intervened" : "untreated"][record.status] += 1;
  }
  for (const group of Object.values(groups)) {
    group.completed = group.returned + group.notReturned;
    group.total = group.completed + group.pending;
    group.rate = group.completed ? group.returned / group.completed : null;
  }
  return groups;
}

export default function OutcomePreviewView({
  subscribers,
  decisions,
  startedAt,
}) {
  const [dateFilterLabel, setDateFilterLabel] = useState("Tüm tarihler");
  const [riskFilterLabel, setRiskFilterLabel] = useState("Tüm riskler");
  const [openDropdown, setOpenDropdown] = useState(null);
  const [nowTick, setNowTick] = useState(() => Date.now());
  const [dismissedTooltips, setDismissedTooltips] = useState({});

  const filtersGroupRef = useRef(null);

  const availableRiskLevels = useMemo(
    () =>
      RISK_LEVEL_ORDER.filter((level) =>
        subscribers.some((subscriber) => subscriber.riskLevel === level)
      ),
    [subscribers]
  );

  const riskOptions = useMemo(
    () => ["Tüm riskler", ...availableRiskLevels],
    [availableRiskLevels]
  );

  const records = useMemo(
    () =>
      computeInterventionRecords({
        subscribers,
        decisions,
        startedAt,
        now: nowTick,
      }),
    [subscribers, decisions, startedAt, nowTick]
  );

  // Update automatically when any pending simulation reaches its 2.5s observation window
  useEffect(() => {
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
  }, [records]);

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

  const maxDays = DATE_LABEL_TO_DAYS[dateFilterLabel] ?? null;
  const selectedRisk =
    riskFilterLabel === "Tüm riskler" ? "" : riskFilterLabel;

  const filteredRecords = useMemo(
    () =>
      records.filter(({ subscriber }) => {
        if (selectedRisk && subscriber.riskLevel !== selectedRisk) return false;
        if (
          maxDays !== null &&
          (!Number.isFinite(subscriber.lastLoginDays) ||
            subscriber.lastLoginDays > maxDays)
        ) {
          return false;
        }
        return true;
      }),
    [records, selectedRisk, maxDays]
  );

  const groups = useMemo(
    () => summarizeOutcomes(filteredRecords),
    [filteredRecords]
  );

  const { intervened, untreated } = groups;
  const difference =
    intervened.rate === null || untreated.rate === null
      ? null
      : intervened.rate - untreated.rate;
  const pointsText =
    difference === null ? "—" : previewPoints.format(difference * 100);
  const direction =
    difference > 0 ? "positive" : difference < 0 ? "negative" : "neutral";
  const intensity = `${Math.abs(difference ?? 0) * 100}%`;

  const intervenedRateText = formatRate(intervened.rate);
  const untreatedRateText = formatRate(untreated.rate);

  let impactSummaryText;
  if (difference === null) {
    if (intervened.rate === null && untreated.rate === null) {
      impactSummaryText =
        "Karşılaştırma için her iki grupta da kesinleşmiş sonuç gerekiyor.";
    } else {
      const missingGroup =
        intervened.rate === null
          ? "Müdahale edilenler"
          : "Müdahale edilmeyenler";
      impactSummaryText = `${missingGroup} grubunda kesinleşmiş sonuç oluştuğunda fark hesaplanacak.`;
    }
  } else {
    impactSummaryText = `Geri dönüş oranı müdahale edilen grupta ${intervenedRateText}, müdahale edilmeyen grupta ${untreatedRateText}.`;
  }

  const relativeChangeText =
    difference === null || !untreated.rate
      ? "Hesaplanamıyor"
      : previewSignedPercent.format(difference / untreated.rate);

  const segments = useMemo(() => {
    return availableRiskLevels
      .map((risk) => {
        const segmentRecords = filteredRecords.filter(
          ({ subscriber }) => subscriber.riskLevel === risk
        );
        if (!segmentRecords.length) return null;
        const breakdown = summarizeOutcomes(segmentRecords);
        const riskTextColor = segmentRecords[0].subscriber.badgeClass
          ?.split(" ")
          .find((name) => name.startsWith("text-"));
        return {
          risk,
          count: segmentRecords.length,
          riskTextColor,
          breakdown,
        };
      })
      .filter(Boolean);
  }, [availableRiskLevels, filteredRecords]);

  const cohorts = [
    {
      key: "intervened",
      title: "Müdahale edilenler",
      titleId: "preview-intervened-title",
      detailsId: "preview-intervened-details",
      data: intervened,
    },
    {
      key: "untreated",
      title: "Müdahale edilmeyenler",
      titleId: "preview-untreated-title",
      detailsId: "preview-untreated-details",
      data: untreated,
    },
  ];

  const isEmpty = filteredRecords.length === 0;

  return (
    <section
      className="pb-6 text-slate-900"
      id="outcomePreviewView"
      role="tabpanel"
      aria-labelledby="outcomePreviewTab"
      tabIndex={0}
    >
      <div className="preview-heading">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">
            Geri Dönüş Analizi
          </h1>
        </div>
        <div
          ref={filtersGroupRef}
          className="filter-control-group"
          id="previewFilters"
          role="group"
          aria-label="Analiz filtreleri"
        >
          <div className="relative z-20">
            <FilterDropdown
              idPrefix="PreviewDate"
              prefix="Son giriş aralığı"
              value={dateFilterLabel}
              options={DATE_OPTIONS}
              isOpen={openDropdown === "PreviewDate"}
              onToggle={() =>
                setOpenDropdown((prev) =>
                  prev === "PreviewDate" ? null : "PreviewDate"
                )
              }
              onClose={() => setOpenDropdown(null)}
              onSelect={setDateFilterLabel}
            />
          </div>
          <div className="relative z-20">
            <FilterDropdown
              idPrefix="PreviewRisk"
              prefix="Risk düzeyi"
              value={riskFilterLabel}
              options={riskOptions}
              isOpen={openDropdown === "PreviewRisk"}
              onToggle={() =>
                setOpenDropdown((prev) =>
                  prev === "PreviewRisk" ? null : "PreviewRisk"
                )
              }
              onClose={() => setOpenDropdown(null)}
              onSelect={setRiskFilterLabel}
            />
          </div>
        </div>
      </div>

      <dl className="preview-kpis tabular-nums">
        <div>
          <dt className="font-semibold text-slate-700">Analiz edilen abone</dt>
          <dd>
            <span data-kpi="total">{filteredRecords.length}</span>
          </dd>
        </div>
        <div>
          <dt className="font-semibold text-slate-700">
            Müdahaleli geri dönüş
          </dt>
          <dd>
            <span data-kpi="intervened">{intervenedRateText}</span>
          </dd>
        </div>
        <div>
          <dt className="font-semibold text-slate-700">
            Müdahalesiz geri dönüş
          </dt>
          <dd>
            <span data-kpi="untreated">{untreatedRateText}</span>
          </dd>
        </div>
        <div>
          <dt className="font-semibold text-slate-700">Geri dönüş farkı</dt>
          <dd className="preview-kpi-with-unit">
            <span
              data-kpi="difference"
              data-impact-difference=""
              data-direction={direction}
              style={{ "--impact-intensity": intensity }}
            >
              {pointsText}
            </span>
            <abbr
              className="text-xs text-slate-600 no-underline"
              title="Yüzde puan"
            >
              yp
            </abbr>
          </dd>
        </div>
      </dl>

      <p
        id="previewEmpty"
        className="preview-empty text-sm text-slate-600"
        role="status"
        hidden={!isEmpty}
      >
        Bu filtrelere uyan abone yok. Son giriş aralığını veya risk düzeyini
        değiştirin.
      </p>

      <div className="preview-grid" id="previewComparison" hidden={isEmpty}>
        <section
          className="preview-chart space-y-5"
          aria-labelledby="previewChartTitle"
        >
          <div className="preview-chart-head">
            <h2 id="previewChartTitle" className="text-lg font-semibold">
              Geri dönüş karşılaştırması
            </h2>
            <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-600">
              <span>
                <span
                  className="outcome-key"
                  data-outcome="returned"
                  aria-hidden="true"
                />
                Geri döndü
              </span>
              <span>
                <span
                  className="outcome-key"
                  data-outcome="not-returned"
                  aria-hidden="true"
                />
                Geri dönmedi
              </span>
            </div>
          </div>

          {cohorts.map(({ key, title, titleId, detailsId, data }) => {
            const { completed, total, pending, returned, notReturned, rate } =
              data;
            const notReturnedRate = completed ? notReturned / completed : null;
            const summaryText = `${
              completed
                ? `${formatRate(rate)} geri dönüş`
                : total
                  ? "Kesinleşen sonuç yok"
                  : "Bu grupta abone yok"
            } · ${total} abone${pending ? ` · ${pending} bekliyor` : ""}`;
            const detailsText = `Geri döndü ${returned} (${formatRate(rate)}) · Geri dönmedi ${notReturned} (${formatRate(notReturnedRate)}) · Toplam ${total} · Bekleyen ${pending}`;

            return (
              <div
                key={key}
                className="preview-bar-row space-y-2"
                data-preview-cohort={key}
                onPointerLeave={() =>
                  setDismissedTooltips((prev) => ({ ...prev, [key]: false }))
                }
              >
                <div className="flex flex-wrap items-baseline justify-between gap-x-3 text-sm">
                  <h3 className="font-semibold" id={titleId}>
                    {title}
                  </h3>
                  <p className="tabular-nums text-slate-600" data-preview-summary="">
                    {summaryText}
                  </p>
                </div>

                <div
                  className="preview-bar"
                  data-empty={!completed ? "" : undefined}
                  data-single-segment={
                    rate === 0 || rate === 1 ? "" : undefined
                  }
                  data-dismissed={dismissedTooltips[key] ? "" : undefined}
                  style={{ "--returned-share": `${(rate ?? 0) * 100}%` }}
                  tabIndex={0}
                  role="img"
                  aria-labelledby={titleId}
                  aria-describedby={detailsId}
                  onKeyDown={(event) => {
                    if (event.key === "Escape") {
                      setDismissedTooltips((prev) => ({
                        ...prev,
                        [key]: true,
                      }));
                    }
                  }}
                  onBlur={() =>
                    setDismissedTooltips((prev) => ({ ...prev, [key]: false }))
                  }
                >
                  <span
                    aria-hidden="true"
                    data-subscriber-count={`${returned} abone`}
                  >
                    {rate !== null && rate >= 0.18 ? formatRate(rate) : ""}
                  </span>
                  <span
                    aria-hidden="true"
                    data-subscriber-count={`${notReturned} abone`}
                  >
                    {notReturnedRate !== null && notReturnedRate >= 0.18
                      ? formatRate(notReturnedRate)
                      : ""}
                  </span>
                </div>

                <div className="preview-tooltip" id={detailsId} role="tooltip">
                  <p className="font-semibold">{title}</p>
                  <p className="mt-1" data-preview-details="">
                    {detailsText}
                  </p>
                </div>
              </div>
            );
          })}

          <p className="text-xs text-slate-600">
            Oranlar, sonucu kesinleşen aboneler üzerinden hesaplanır.
          </p>
        </section>

        <section
          className="preview-impact"
          aria-labelledby="outcomeImpactTitle"
        >
          <h2 id="outcomeImpactTitle" className="font-semibold">
            Müdahale Etkisi
          </h2>
          <p className="relative mt-3" id="previewDifference" hidden={difference === null}>
            <strong
              className="preview-impact-value tabular-nums"
              id="outcomeRateDifference"
              data-impact-difference=""
              data-direction={direction}
              style={{ "--impact-intensity": intensity }}
            >
              {pointsText}
            </strong>{" "}
            <span
              className="text-xs font-medium text-slate-700"
              aria-label="yüzde puan"
            >
              yp
            </span>{" "}
            <button
              className="preview-impact-info text-slate-600"
              type="button"
              aria-label="Yüzde puan açıklaması"
              aria-describedby="previewDifferenceTip"
            >
              i
            </button>
            <span
              className="preview-impact-info-tip"
              id="previewDifferenceTip"
              role="tooltip"
            >
              İki grubun geri dönüş oranları arasındaki fark
            </span>
          </p>
          <p
            className="mt-2 text-sm leading-relaxed text-slate-700"
            id="previewImpactSummary"
            aria-live="polite"
          >
            {impactSummaryText}
          </p>
          <dl className="mt-4 text-sm tabular-nums">
            <div>
              <dt>Kontrole göre göreli fark</dt>
              <dd id="outcomeRelativeChange">{relativeChangeText}</dd>
            </div>
          </dl>
          <p className="mt-2 text-xs leading-relaxed text-slate-600">
            Nedensel etkiyi değerlendirmek için kontrollü bir karşılaştırma
            gerekir.
          </p>
        </section>
      </div>

      <section
        className="mt-6"
        id="previewSegments"
        aria-labelledby="previewSegmentsTitle"
        hidden={isEmpty}
      >
        <h2 className="text-lg font-semibold" id="previewSegmentsTitle">
          Risk düzeyine göre geri dönüş
        </h2>
        <div
          className="preview-segment-columns mt-3 pb-2 text-xs font-semibold text-slate-600"
          aria-hidden="true"
        >
          <span>Müdahaleli</span>
          <span>Müdahalesiz</span>
        </div>
        <div id="previewSegmentRows" className="tabular-nums">
          {segments.map(({ risk, count, riskTextColor, breakdown }) => (
            <section key={risk} className="preview-segment">
              <div>
                <h3
                  className={["text-sm", "font-semibold", riskTextColor]
                    .filter(Boolean)
                    .join(" ")}
                >
                  {risk} risk
                </h3>
                <p className="text-xs text-slate-600">{count} abone</p>
              </div>

              {["intervened", "untreated"].map((cohortKey) => {
                const { rate, completed } = breakdown[cohortKey];
                return (
                  <div key={cohortKey}>
                    <p className="sr-only">
                      {cohortKey === "intervened"
                        ? "Müdahaleli"
                        : "Müdahalesiz"}
                    </p>
                    <p className="text-sm font-semibold">
                      {formatRate(rate)}
                      <span className="ml-1 text-xs font-normal text-slate-600">
                        · {completed} kesinleşen
                      </span>
                    </p>
                    <div className="preview-segment-track" aria-hidden="true">
                      <span
                        style={{ "--segment-share": `${(rate ?? 0) * 100}%` }}
                      />
                    </div>
                  </div>
                );
              })}
            </section>
          ))}
        </div>
      </section>
    </section>
  );
}
