import { statusText } from "./client.js";

export async function getAnalysis(request, id, signal) {
  const job = await request("/analyses/" + id, { signal });
  if (job.analysis_id !== id || !Object.hasOwn(statusText, job.status))
    throw Error("Analiz yanıtı eşleşmedi.");
  return job;
}

// Resolve the actual initial screen before rendering it, including its analysis status.
export async function loadWorkspace(request, signal) {
  const { analysis_id: id } = await request("/analyses/latest", { signal });
  if (id === null) return { id, job: null, problem: "" };
  try {
    const job = await getAnalysis(request, id, signal);
    return { id, job, problem: "" };
  } catch (e) {
    if (signal.aborted || e.status === 401) throw e;
    // Keep the existing inline analysis error/retry behavior.
    return { id, job: null, problem: e.message };
  }
}
