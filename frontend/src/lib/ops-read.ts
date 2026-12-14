import { createOpsLiveReaders, createOpsSessionEvents, type OpsGet, type OpsEnvelope } from "@kor-travel/ui/ops";

export async function readOps<T>(path: string, signal: AbortSignal): Promise<OpsEnvelope<T>> {
  const response = await fetch("/api/v1/admin/ops" + path, { cache: "no-store", signal });
  // 이전 화면의 지연된 거부 응답으로 복구된 세션까지 무효화하지 않는다.
  signal.throwIfAborted();
  if (response.status === 401 || response.status === 403) {
    session.invalidate();
  }
  if (response.status === 422 && path.startsWith("/logs?")) {
    const error = await response.json().catch(() => null);
    if (error?.detail?.code === "LOG_SEARCH_LIMIT") {
      throw Object.assign(new Error("로그 검색 범위를 좁혀 주세요."), { code: "LOG_SEARCH_LIMIT" });
    }
  }
  if (!response.ok) throw responseError(response);
  return response.json();
}

export async function verifyAdmin(signal: AbortSignal) {
  const response = await fetch("/api/auth/session", { cache: "no-store", signal, redirect: "error" });
  if (!response.ok) return null;
  const { revision } = await response.json();
  return typeof revision === "string" ? revision : null;
}

export const session = createOpsSessionEvents("concierge:logout");

export function responseError(response: Response) {
  return Object.assign(new Error("운영 정보를 읽지 못했습니다 (HTTP " + response.status + ")"), { status: response.status });
}

export const getOps: OpsGet = <T>(path: string, params?: Parameters<OpsGet>[1], signal?: AbortSignal) => {
  const query = new URLSearchParams();
  for (const [name, value] of Object.entries(params ?? {})) {
    if (value != null) query.set(name, String(value));
  }
  return readOps<T>(path + (query.size ? "?" + query : ""), signal ?? AbortSignal.timeout(15000));
};

export const liveReaders = createOpsLiveReaders(getOps,
  (_, init) => fetch("/api/ops/live-ticket", init), async response => responseError(response));
