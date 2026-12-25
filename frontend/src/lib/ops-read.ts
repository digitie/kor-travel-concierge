import { createOpsLiveReaders, createOpsSessionEvents, opsCapabilitiesKey, type OpsCapabilities, type OpsGet, type OpsEnvelope } from "@kor-travel/ui/ops";
import { readRequestId, withRequestId } from "@kor-travel/ui/request-id";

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

export async function verifyAdmin(signal: AbortSignal, retryUnavailable = false) {
  const response = await fetch("/api/auth/session", { cache: "no-store", signal, redirect: "error" });
  if (retryUnavailable && response.status >= 500) throw responseError(response);
  if (!response.ok) return null;
  const { revision } = await response.json();
  return typeof revision === "string" ? revision : null;
}

export type Access = OpsCapabilities & { revision: string };

export function accessKey(access: Access) {
  return JSON.stringify([access.revision, opsCapabilitiesKey(access)]);
}

export async function readAccess(signal: AbortSignal, expectedRevision?: string) {
  const revision = await verifyAdmin(signal, expectedRevision !== undefined);
  signal.throwIfAborted();
  if (!revision?.trim() || (expectedRevision !== undefined && revision !== expectedRevision)) return null;
  const { data, meta } = await readOps<OpsCapabilities>("/capabilities", signal);
  signal.throwIfAborted();
  const topics = data?.topics ?? [];
  if (![data?.capabilities, data?.actions, topics].every(values =>
    Array.isArray(values) && values.every(value => typeof value === "string"))) return null;
  const access: Access = { revision, capabilities: data.capabilities, actions: data.actions, topics };
  return { access, meta };
}

const logoutKey = "concierge:logout";
export const session = createOpsSessionEvents(logoutKey);

// session.subscribe는 현재 탭의 권한 거부도 알린다. 셸 전체는 다른 탭의 로그아웃 통지만 받는다.
export function subscribeRemoteLogout(listener: () => void) {
  const onStorage = (event: StorageEvent) => {
    if (event.key === logoutKey) listener();
  };
  window.addEventListener("storage", onStorage);
  let channel: BroadcastChannel | undefined;
  try {
    channel = new BroadcastChannel(logoutKey);
    channel.onmessage = listener;
  } catch { /* 채널을 사용할 수 없으면 저장소 이벤트만 받는다. */ }
  return () => {
    window.removeEventListener("storage", onStorage);
    channel?.close();
  };
}

export function responseError(response: Response) {
  return Object.assign(new Error(withRequestId("운영 정보를 읽지 못했습니다 (HTTP " + response.status + ")", readRequestId(null, response.headers))), { status: response.status });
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
