import { useRef, useState } from "react";
import {
  MOCK_IMPORT_SCENARIOS,
  uploadCsvFile,
  validateCsvFile,
} from "../api/importsClient";

const sizeFormat = new Intl.NumberFormat("tr-TR", { maximumFractionDigits: 1 });
const sizeUnits = ["bayt", "KB", "MB", "GB", "TB", "PB"];

function formatSize(bytes) {
  let value = bytes;
  let unit = 0;
  while (value >= 1000 && unit < sizeUnits.length - 1) {
    value /= 1000;
    unit += 1;
  }
  return `${sizeFormat.format(value)} ${sizeUnits[unit]}`;
}

function isDemoModeEnabled() {
  try {
    return new URLSearchParams(window.location.search).get("demo") === "1";
  } catch {
    return false;
  }
}

export default function DataUploadView() {
  const isDemoMode = isDemoModeEnabled();
  const [selectedFile, setSelectedFile] = useState(null);
  const [isDragging, setIsDragging] = useState(false);
  const [scenarioId, setScenarioId] = useState(MOCK_IMPORT_SCENARIOS[0].id);
  const [isUploading, setIsUploading] = useState(false);
  const [statusMessage, setStatusMessage] = useState("");
  const [statusVisible, setStatusVisible] = useState(false);
  const [statusTone, setStatusTone] = useState("error");
  const [uploadResponse, setUploadResponse] = useState(null);

  const fileInputRef = useRef(null);
  const chooseButtonRef = useRef(null);
  const dragDepthRef = useRef(0);

  function announce(message, { visible = false, tone = "error" } = {}) {
    setStatusMessage(message);
    setStatusVisible(visible);
    setStatusTone(tone);
  }

  function resetDrag() {
    dragDepthRef.current = 0;
    setIsDragging(false);
  }

  function handleSelectFiles(files) {
    if (isUploading || !files || !files.length) return;

    if (files.length > 1) {
      announce("Lütfen tek bir dosya bırakın.", { visible: true, tone: "error" });
      return;
    }

    const file = files[0];
    const validation = validateCsvFile(file);

    if (!validation.valid) {
      setSelectedFile(null);
      setUploadResponse(null);
      announce(validation.message, { visible: true, tone: "error" });
      return;
    }

    setSelectedFile(file);
    setUploadResponse(null);
    announce(`Dosya seçildi. ${file.name}, ${formatSize(file.size)}.`, {
      visible: false,
      tone: "info",
    });
  }

  function handleInputChange(event) {
    handleSelectFiles(event.target.files);
    // The next selection can be the same file.
    event.target.value = "";
  }

  function handleRemoveFile() {
    if (isUploading) return;
    setSelectedFile(null);
    setUploadResponse(null);
    chooseButtonRef.current?.focus();
    announce("Dosya kaldırıldı.", { visible: false, tone: "info" });
  }

  function handleDragEnter(event) {
    if (isUploading) return;
    if (!event.dataTransfer?.types?.includes("Files")) return;
    event.preventDefault();
    dragDepthRef.current += 1;
    setIsDragging(true);
  }

  function handleDragOver(event) {
    if (isUploading) return;
    if (!event.dataTransfer?.types?.includes("Files")) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = "copy";
  }

  function handleDragLeave() {
    if (dragDepthRef.current > 0) dragDepthRef.current -= 1;
    if (dragDepthRef.current === 0) resetDrag();
  }

  function handleDrop(event) {
    resetDrag();
    if (isUploading) return;
    const { files, types } = event.dataTransfer || {};
    if ((!files || !files.length) && !types?.includes("Files")) return;
    event.preventDefault();
    handleSelectFiles(files);
  }

  async function handleUpload() {
    if (!selectedFile || isUploading) return;

    const validation = validateCsvFile(selectedFile);
    if (!validation.valid) {
      setUploadResponse(null);
      announce(validation.message, { visible: true, tone: "error" });
      return;
    }

    setIsUploading(true);
    setUploadResponse(null);
    announce("Dosya yükleniyor ve doğrulanıyor...", {
      visible: true,
      tone: "info",
    });

    try {
      const response = await uploadCsvFile(selectedFile, { scenarioId });
      setUploadResponse(response);

      if (!response.ok) {
        announce(
          response.body?.message || "CSV dosyası doğrulamadan geçemedi.",
          { visible: false, tone: "error" }
        );
      } else {
        const { imported_count: importedCount, rejected_count: rejectedCount } =
          response.body;
        if (importedCount === 0) {
          announce(
            "0 abone kaydedildi. Dosyada içe aktarılabilecek geçerli kayıt bulunamadı.",
            { visible: false, tone: "error" }
          );
        } else if (rejectedCount > 0) {
          announce(
            `${importedCount} abone kaydedildi, ${rejectedCount} satır aktarılmadı.`,
            { visible: false, tone: "info" }
          );
        } else {
          announce(`${importedCount} abone kaydedildi.`, {
            visible: false,
            tone: "info",
          });
        }
      }
    } catch (error) {
      announce(error.message || "Dosya yükleme sırasında bir hata oluştu.", {
        visible: true,
        tone: "error",
      });
    } finally {
      setIsUploading(false);
    }
  }

  return (
    <section
      className="pb-6 text-slate-900"
      id="dataUploadView"
      role="tabpanel"
      aria-labelledby="dataUploadTab"
      tabIndex={0}
    >
      <h1 className="text-2xl font-bold tracking-tight">Veri Yükle</h1>

      <div
        className="mt-4 rounded-xl border-2 border-dashed border-slate-300 bg-white px-4 py-8 text-center sm:px-6"
        id="dataUploadDropZone"
        data-dragging={isDragging ? "" : undefined}
        onDragEnter={handleDragEnter}
        onDragOver={handleDragOver}
        onDragLeave={handleDragLeave}
        onDrop={handleDrop}
      >
        <p className="mb-4 text-sm text-slate-600" id="dataUploadInstructions">
          Bir dosyayı buraya sürükleyip bırakın veya dosya seçin.
        </p>
        <input
          ref={fileInputRef}
          type="file"
          accept=".csv,text/csv"
          id="dataUploadInput"
          hidden
          disabled={isUploading}
          onChange={handleInputChange}
        />
        <button
          ref={chooseButtonRef}
          type="button"
          className="min-h-10 rounded-md bg-brand-600 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-700 disabled:cursor-not-allowed disabled:opacity-60 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-600"
          id="dataUploadChoose"
          aria-describedby="dataUploadInstructions"
          disabled={isUploading}
          onClick={() => fileInputRef.current?.click()}
        >
          Dosya seç
        </button>
      </div>

      <p
        className={`${statusVisible ? "" : "sr-only "}mt-3 text-sm ${
          statusTone === "info" ? "text-slate-700" : "text-rose-700"
        }`}
        id="dataUploadStatus"
        role="status"
        aria-atomic="true"
      >
        {statusMessage}
      </p>

      <div
        className="mt-3 rounded-lg border border-slate-200 bg-white px-4 py-3"
        id="dataUploadSelection"
        hidden={!selectedFile}
      >
        {selectedFile && (
          <>
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="min-w-[11rem] flex-1">
                <p
                  className="select-text break-words text-sm font-semibold"
                  id="dataUploadName"
                  dir="auto"
                >
                  {selectedFile.name}
                </p>
                <p
                  className="mt-1 text-xs tabular-nums text-slate-600"
                  id="dataUploadSize"
                >
                  {formatSize(selectedFile.size)}
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  id="dataUploadSubmit"
                  className="min-h-10 rounded-md bg-brand-600 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-700 disabled:cursor-not-allowed disabled:opacity-60 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-600"
                  disabled={isUploading}
                  aria-busy={isUploading ? "true" : "false"}
                  onClick={handleUpload}
                >
                  {isUploading ? "Yükleniyor..." : "İçe Aktar"}
                </button>
                <button
                  type="button"
                  className="min-h-10 rounded-md border border-slate-200 px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-60 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-600"
                  id="dataUploadRemove"
                  disabled={isUploading}
                  onClick={handleRemoveFile}
                >
                  Kaldır
                </button>
              </div>
            </div>

            {isDemoMode && (
              <div
                id="dataUploadDemoControls"
                className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 pt-3 text-xs text-slate-600"
              >
                <label
                  htmlFor="mockScenarioSelect"
                  className="font-medium text-slate-700"
                >
                  Örnek API yanıtı
                </label>
                <select
                  id="mockScenarioSelect"
                  value={scenarioId}
                  disabled={isUploading}
                  onChange={(event) => {
                    setScenarioId(event.target.value);
                    setUploadResponse(null);
                  }}
                  className="min-h-9 rounded-md border border-slate-200 bg-white py-1.5 pl-2.5 pr-8 text-xs text-slate-700 focus:border-brand-600 focus:outline-none focus:ring-1 focus:ring-brand-600 disabled:cursor-not-allowed disabled:opacity-60"
                >
                  {MOCK_IMPORT_SCENARIOS.map((scenario) => (
                    <option key={scenario.id} value={scenario.id}>
                      {scenario.label}
                    </option>
                  ))}
                </select>
              </div>
            )}
          </>
        )}
      </div>

      {uploadResponse && <UploadResultPanel response={uploadResponse} />}
    </section>
  );
}

function UploadResultPanel({ response }) {
  const { ok, status, isMock, body } = response;

  if (!ok) {
    const missingColumns = Array.isArray(body?.missing_columns)
      ? body.missing_columns
      : [];

    return (
      <div
        id="dataUploadResult"
        className="mt-4 space-y-3"
        aria-live="polite"
      >
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-900">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="font-semibold">
              Dosya reddedildi (HTTP {status})
            </p>
            {isMock && (
              <span
                data-mock-result-badge=""
                className="rounded border border-rose-200 bg-white px-2 py-0.5 text-xs font-semibold text-rose-800"
              >
                Örnek sonuç
              </span>
            )}
          </div>
          <p className="mt-1">
            {body?.message || "CSV dosyası doğrulamadan geçemedi."}
          </p>
          {missingColumns.length > 0 && (
            <div className="mt-2.5">
              <p className="text-xs font-semibold uppercase tracking-wider text-rose-800">
                Eksik zorunlu sütunlar
              </p>
              <ul className="mt-1.5 flex flex-wrap gap-1.5">
                {missingColumns.map((column) => (
                  <li
                    key={column}
                    className="rounded border border-rose-200 bg-white px-2 py-0.5 font-mono text-xs font-semibold text-rose-800 select-text"
                  >
                    {column}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>

        <div
          id="dataUploadAnalysisStatus"
          className="rounded-lg border border-slate-200 bg-white px-4 py-3 text-sm text-slate-700"
        >
          <p className="font-semibold text-slate-900">Analiz durumu</p>
          <p className="mt-1 text-slate-600">
            Dosya reddedildiği için kayıt oluşturulmadı ve analiz başlatılmadı.
          </p>
        </div>
      </div>
    );
  }

  const importedCount = body.imported_count ?? 0;
  const rejectedCount = body.rejected_count ?? 0;
  const rowErrors = Array.isArray(body.errors) ? body.errors : [];

  const isZeroValid = importedCount === 0;
  const isPartial = importedCount > 0 && rejectedCount > 0;

  const summaryToneClass = isZeroValid
    ? "border-rose-200 bg-rose-50 text-rose-900"
    : isPartial
      ? "border-amber-200 bg-amber-50 text-amber-900"
      : "border-emerald-200 bg-emerald-50 text-emerald-900";

  let summaryHeading = `${importedCount} abone kaydedildi.`;
  let summaryDetail = "Tüm veri satırları doğrulamadan geçti.";

  if (isPartial) {
    summaryHeading = `${importedCount} abone kaydedildi, ${rejectedCount} satır aktarılmadı.`;
    summaryDetail =
      "Doğrulamadan geçen kayıtlar kaydedildi. Hatalı satırlar aşağıda listelenmiştir.";
  } else if (isZeroValid) {
    summaryHeading =
      rejectedCount > 0
        ? `0 abone kaydedildi, ${rejectedCount} satır aktarılmadı.`
        : "0 abone kaydedildi.";
    summaryDetail =
      "Dosyada içe aktarılabilecek geçerli kayıt bulunmadı.";
  }

  const summaryBadgeClass = isZeroValid
    ? "border-rose-200 bg-white text-rose-800"
    : isPartial
      ? "border-amber-200 bg-white text-amber-900"
      : "border-emerald-200 bg-white text-emerald-800";

  return (
    <div id="dataUploadResult" className="mt-4 space-y-3" aria-live="polite">
      <div className={`rounded-lg border px-4 py-3 text-sm ${summaryToneClass}`}>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="font-semibold">{summaryHeading}</p>
          {isMock && (
            <span
              data-mock-result-badge=""
              className={`rounded border px-2 py-0.5 text-xs font-semibold ${summaryBadgeClass}`}
            >
              Örnek sonuç
            </span>
          )}
        </div>
        <p className="mt-1">{summaryDetail}</p>
      </div>

      {rowErrors.length > 0 && (
        <div
          id="dataUploadRowErrors"
          className="rounded-lg border border-slate-200 bg-white overflow-hidden"
        >
          <div className="border-b border-slate-200 bg-slate-50 px-4 py-2.5 text-xs font-semibold uppercase tracking-wider text-slate-600">
            Aktarılmayan satırlar ({rowErrors.length})
          </div>
          <ul className="divide-y divide-slate-200 text-sm">
            {rowErrors.map((err, index) => (
              <li
                key={`${err.row}-${index}`}
                className="flex flex-wrap items-baseline gap-x-3 gap-y-1 px-4 py-2.5"
              >
                <span className="shrink-0 font-semibold tabular-nums text-rose-700">
                  Satır {err.row}
                </span>
                <span className="min-w-0 flex-1 text-slate-700 select-text">
                  {err.message}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}

      <div
        id="dataUploadAnalysisStatus"
        className="rounded-lg border border-slate-200 bg-white px-4 py-3 text-sm text-slate-700"
      >
        <p className="font-semibold text-slate-900">Analiz durumu</p>
        {isZeroValid ? (
          <p className="mt-1 text-slate-600">
            Geçerli kayıt bulunmadığı için analiz başlatılmadı.
          </p>
        ) : (
          <p className="mt-1 text-slate-600">
            Bu örnek yanıtta analiz durumu bilgisi yok.
          </p>
        )}
      </div>
    </div>
  );
}
