// 공용 운영 콘솔 실시간 채널(T-221) 서버 설정. common 설계 docs/architecture/ops-console.md §5.1·§5.2.
//
// 브라우저는 concierge **API origin**의 `WS /api/v1/admin/ops/live`에 직접 붙는다(BFF가 WS를 중계하지 않는다).
// 연결마다 이 BFF가 30초 1회용 ticket을 발급한다(`POST /api/ops/live-ticket`). 서명 비밀
// `KT_OPS_LIVE_TICKET_SECRET`(정본, 비었으면 옛 `KTC_OPS_LIVE_TICKET_SECRET`)은 API와 공유하는 전용 값이다(관리자 proxy 비밀과 따로, 32바이트 이상, 쉼표 목록이면
// 첫째로 서명). 값은 어디에도 출력하지 않는다. 셋 중 하나라도 없으면 실시간 채널은 꺼진 채(화면은 기존 polling)다.
export const OPS_LIVE_URL_ENV = "KTC_OPS_LIVE_URL";
// 플랫폼 정본 이름(Manager가 주입). 옛 이름은 정본이 비었을 때만 읽는다(전환 동안).
export const OPS_LIVE_TICKET_SECRET_ENV = "KT_OPS_LIVE_TICKET_SECRET";
export const LEGACY_OPS_LIVE_TICKET_SECRET_ENV = "KTC_OPS_LIVE_TICKET_SECRET";
export const OPS_LIVE_ORIGINS_ENV = "KT_OPS_LIVE_ALLOWED_ORIGINS";
export const OPS_LIVE_AUDIENCE = "concierge-ops-live";
export const OPS_LIVE_SCOPES = ["ops:logs", "ops:metrics", "ops:read"] as const;
export const OPS_LIVE_PATH = "/api/v1/admin/ops/live";
export const MIN_TICKET_SECRET_BYTES = 32;
export const TICKET_ISSUES_PER_MINUTE = 10;

type Env = Readonly<Record<string, string | undefined>>;

/** 브라우저가 붙을 WS URL. `wss://<API origin>/api/v1/admin/ops/live`만 받는다(local은 ws 허용). */
export function readOpsLiveUrl(env: Env = process.env, local = isLocalEnv(env)): string | null {
  const raw = (env[OPS_LIVE_URL_ENV] ?? "").trim();
  if (!raw) return null;
  let url: URL;
  try {
    url = new URL(raw);
  } catch {
    return null;
  }
  const schemeOk = url.protocol === "wss:" || (local && url.protocol === "ws:");
  if (!schemeOk || url.username || url.password || url.search || url.hash) return null;
  if (url.pathname.replace(/\/$/, "") !== OPS_LIVE_PATH) return null;
  return `${url.protocol}//${url.host}${OPS_LIVE_PATH}`;
}

/** 서명 비밀(첫째 항목). 짧거나 자리표시자(`<…>`)면 없음으로 본다 — API의 판정과 같다. */
export function readTicketSecret(env: Env = process.env): string | null {
  const raw = (env[OPS_LIVE_TICKET_SECRET_ENV] ?? "").trim() || (env[LEGACY_OPS_LIVE_TICKET_SECRET_ENV] ?? "");
  const parts = raw
    .split(",")
    .map((part) => part.trim())
    .filter(Boolean);
  if (!parts.length) return null;
  const encoder = new TextEncoder();
  if (parts.some((part) => encoder.encode(part).length < MIN_TICKET_SECRET_BYTES || part.startsWith("<"))) return null;
  const proxy = (env.KTC_ADMIN_PROXY_SECRET ?? "").trim();
  if (proxy && parts.includes(proxy)) return null;
  return parts[0];
}

/** API `allowed_origins`와 같은 정규화: scheme://host[:비기본 port] 소문자, null·wildcard·경로·userinfo 거부. */
export function normalizeOrigin(raw: string, allowHttp: boolean): string | null {
  const value = raw.trim();
  if (!value || value === "null" || value.includes("*")) return null;
  // API(Python urlsplit)와 해석이 갈리는 값은 받지 않는다: 비 ASCII(punycode 변환)·`//` 없는 형식·역슬래시.
  if (!/^https?:\/\/[!-~]+$/i.test(value) || value.includes("\\")) return null;
  let url: URL;
  try {
    url = new URL(value);
  } catch {
    return null;
  }
  if (url.protocol !== "https:" && !(allowHttp && url.protocol === "http:")) return null;
  if (url.username || url.password || url.search || url.hash) return null;
  if (url.pathname !== "/" && url.pathname !== "") return null;
  return url.origin.toLowerCase();
}

export function readAllowedOrigins(env: Env = process.env, local = isLocalEnv(env)): Set<string> {
  const origins = new Set<string>();
  for (const raw of (env[OPS_LIVE_ORIGINS_ENV] ?? "").split(",")) {
    const origin = normalizeOrigin(raw, local);
    if (origin) origins.add(origin);
  }
  return origins;
}

export function isLocalEnv(env: Env = process.env): boolean {
  return ["local", "test", "e2e"].includes((env.APP_ENV ?? "local").trim().toLowerCase());
}

/** 주체별 분당 발급 상한(설계 §5.2-1). 프로세스 메모리 — UI는 단일 프로세스다. */
export class TicketRateLimiter {
  private readonly issued = new Map<string, number[]>();

  constructor(private readonly perMinute = TICKET_ISSUES_PER_MINUTE) {}

  allow(subject: string, now = Date.now()): boolean {
    const window = (this.issued.get(subject) ?? []).filter((at) => now - at < 60_000);
    if (window.length >= this.perMinute) {
      this.issued.set(subject, window);
      return false;
    }
    window.push(now);
    this.issued.set(subject, window);
    return true;
  }
}

/** ticket `sub` — 관리자 이름 원문(이메일일 수 있다) 대신 짧은 SHA-256 hex(설계: 불투명 id). */
export async function opaqueSubject(username: string): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(`concierge-admin:${username}`));
  return Array.from(new Uint8Array(digest).slice(0, 12), (byte) => byte.toString(16).padStart(2, "0")).join("");
}
