export const MAX_CSV_SIZE_BYTES = 10_000_000;
export const IMPORT_ENDPOINT = "/api/imports";
export const IMPORT_FORM_FIELD = "file";
export function validateCsvFile(file) {
  if (!file) {
    return { valid: false, message: "Yüklenecek bir CSV dosyası seçin." };
  }

  const lowerName = file.name.toLocaleLowerCase("tr-TR");
  if (!lowerName.endsWith(".csv")) {
    return {
      valid: false,
      message: "Yalnızca .csv uzantılı dosyalar yüklenebilir.",
    };
  }

  if (file.size > MAX_CSV_SIZE_BYTES) {
    return {
      valid: false,
      message:
        "CSV dosyası en fazla 10 MB olabilir. Seçilen dosya 10.000.000 bayt sınırını aşıyor.",
    };
  }

  return { valid: true, message: "" };
}

export function createImportFormData(file) {
  const formData = new FormData();
  formData.append(IMPORT_FORM_FIELD, file);
  return formData;
}

import { request } from "./client.js";
import { importSummary } from "./adapters.js";
export async function uploadCsvFile(file) {
  try {
    const body = await request("/imports", {
      method: "POST",
      body: createImportFormData(file),
    });
    const { groups, analysisId, accepted } = importSummary(body);
    body.errors = Array.from(groups, ([row, m]) => ({
      row,
      message: m.join(" · "),
    }));
    if (accepted > 0 && (typeof analysisId !== "string" || !analysisId))
      throw Error(
        "Kayıt yapıldı ancak analiz kimliği alınamadı. Dosyayı tekrar yüklemeden önce sunucuyu kontrol edin.",
      );
    return {
      ok: true,
      body: { ...body, analysis_id: analysisId },
      status: 200,
    };
  } catch (e) {
    if (!e.data) throw e;
    return { ok: false, body: e.data, status: e.status };
  }
}

// The API returns row-level messages rather than a duplicate error code.
export function isAlreadyImported(body) {
  const errors = body?.errors;
  return body?.imported_count === 0 &&
    body.rejected_count > 0 &&
    Array.isArray(errors) &&
    new Set(errors.map(({ row }) => row)).size === body.rejected_count &&
    errors.every(({ message }) =>
      typeof message === "string" &&
      message.startsWith("Yinelenen kayıt:") &&
      message.includes("tarihli kaydı sistemde zaten var. Önceki kayıt korundu.") &&
      !message.includes(" · ")
    );
}
