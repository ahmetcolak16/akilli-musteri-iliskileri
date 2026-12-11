export const MAX_CSV_SIZE_BYTES = 10_000_000;
export const IMPORT_ENDPOINT = "/api/imports";
export const IMPORT_FORM_FIELD = "file";

export const MOCK_IMPORT_SCENARIOS = [
  {
    id: "full_success",
    label: "Tam başarı (200 · 10 kayıt)",
    status: 200,
    body: {
      imported_count: 10,
      rejected_count: 0,
      errors: [],
    },
  },
  {
    id: "partial_success",
    label: "Kısmi başarı (200 · 9 kayıt, 1 hata)",
    status: 200,
    body: {
      imported_count: 9,
      rejected_count: 1,
      errors: [
        {
          row: 7,
          message: "Geciken ödeme sayısı toplam ödeme sayısını aşamaz.",
        },
      ],
    },
  },
  {
    id: "missing_columns",
    label: "Eksik zorunlu sütun (422 · subscriber_id)",
    status: 422,
    body: {
      code: "missing_required_columns",
      message: "CSV dosyasında zorunlu sütun eksik.",
      missing_columns: ["subscriber_id"],
    },
  },
  {
    id: "zero_valid",
    label: "Sıfır geçerli kayıt (200 · 0 kayıt, 1 hata)",
    status: 200,
    body: {
      imported_count: 0,
      rejected_count: 1,
      errors: [
        {
          row: 2,
          message: "Abone kimliği boş olamaz.",
        },
      ],
    },
  },
];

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

export async function uploadCsvFile(file, { scenarioId = "full_success", delayMs = 600 } = {}) {
  const validation = validateCsvFile(file);
  if (!validation.valid) {
    throw new Error(validation.message);
  }

  // POST /api/imports sözleşmesine uygun FormData hazırlanır.
  const formData = createImportFormData(file);
  const attachedFile = formData.get(IMPORT_FORM_FIELD);

  await new Promise((resolve) => {
    window.setTimeout(resolve, delayMs);
  });

  const scenario =
    MOCK_IMPORT_SCENARIOS.find((item) => item.id === scenarioId) ??
    MOCK_IMPORT_SCENARIOS[0];

  return {
    ok: scenario.status >= 200 && scenario.status < 300,
    status: scenario.status,
    isMock: true,
    endpoint: IMPORT_ENDPOINT,
    method: "POST",
    fieldName: IMPORT_FORM_FIELD,
    uploadedFileName: attachedFile ? attachedFile.name : file.name,
    body: structuredClone(scenario.body),
  };
}
