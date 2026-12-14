import type { OpsEnvelope } from "@kor-travel/ui/ops";

export async function readOps<T>(path: string, signal: AbortSignal): Promise<OpsEnvelope<T>> {
  const response = await fetch("/api/v1/admin/ops" + path, { cache: "no-store", signal });
  if (response.status === 401 || response.status === 403) {
    window.dispatchEvent(new Event("concierge:ops-denied"));
  }
  if (response.status === 422 && path.startsWith("/logs?")) {
    const error = await response.json().catch(() => null);
    if (error?.detail?.code === "LOG_SEARCH_LIMIT") {
      throw Object.assign(new Error("로그 검색 범위를 좁혀 주세요."), { code: "LOG_SEARCH_LIMIT" });
    }
  }
  if (!response.ok) throw new Error("운영 정보를 읽지 못했습니다 (HTTP " + response.status + ")");
  return response.json();
}
