// 운영 콘솔 실시간 채널 1회용 ticket 발급(T-221, common 설계 §5.2). 세션이 이 BFF에 있으므로 API가 아니라
// 여기서 발급한다(API는 `issue_tickets=False`라 아래 검사를 대신하지 않는다 — 여기가 유일한 발급 경계다).
//
// 순서: 세션 → same-origin(CSRF) → `Origin` ∈ 허용 목록(ticket의 origin 결박) → `Sec-Fetch-Site` → 주체별 분당 10회.
// 응답·로그에 비밀을 싣지 않는다. ticket은 30초 뒤 만료되고 API가 nonce로 한 번만 받는다.
import { issueOpsTicket } from "@kor-travel/ui/ops-ticket";
import { type NextRequest } from "next/server";

import { ADMIN_ROLES_HEADER, sessionRolesHeader } from "@/lib/admin-roles";
import { adminUsernameFromEnv, requestHasSameOrigin, requestSessionStatus } from "@/lib/auth";
import {
  OPS_LIVE_AUDIENCE,
  OPS_LIVE_PATH,
  OPS_LIVE_SCOPES,
  TicketRateLimiter,
  normalizeOrigin,
  isLocalEnv,
  opaqueSubject,
  readAllowedOrigins,
  readTicketSecret,
} from "@/lib/ops-live";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const limiter = new TicketRateLimiter();
const NO_STORE = { "Cache-Control": "no-store" };

function problem(status: number, code: string) {
  return Response.json({ error: code }, { status, headers: NO_STORE });
}

export async function POST(request: NextRequest): Promise<Response> {
  const session = await requestSessionStatus(request);
  if (session === "unavailable") return problem(503, "AUTH_UNAVAILABLE");
  if (session !== "valid") return problem(401, "AUTH_REQUIRED");
  if (!requestHasSameOrigin(request)) return problem(403, "INVALID_ORIGIN");

  const secret = readTicketSecret();
  const allowed = readAllowedOrigins();
  if (!secret || allowed.size === 0) return problem(404, "LIVE_DISABLED");

  const origin = normalizeOrigin(request.headers.get("origin") ?? "", isLocalEnv());
  if (!origin || !allowed.has(origin)) return problem(403, "ORIGIN_DENIED");
  // 관리자 화면의 fetch는 늘 보낸다(설계 §5.2-1). 없으면(비 브라우저) 거절한다.
  if (request.headers.get("sec-fetch-site") !== "same-origin") return problem(403, "ORIGIN_DENIED");

  const actor = adminUsernameFromEnv();
  const subject = await opaqueSubject(actor);
  if (!limiter.allow(subject)) return problem(429, "RATE_LIMITED");

  // 세션에서 확인한 주체로 API에 조회한다. 클라이언트가 지정한 역할은 전달하지 않는다.
  const proxySecret = process.env.KTC_ADMIN_PROXY_SECRET?.trim();
  if (!proxySecret) return problem(503, "LIVE_UNAVAILABLE");
  const headers = new Headers({
    "X-KTC-Actor": actor, "X-KTC-Admin-Proxy-Secret": proxySecret, [ADMIN_ROLES_HEADER]: sessionRolesHeader(),
  });
  if (process.env.BACKEND_API_KEY) headers.set("X-API-Key", process.env.BACKEND_API_KEY);
  let scopes: string[];
  try {
    const backend = (process.env.BACKEND_ORIGIN ?? "http://localhost:12601").replace(/\/$/, "");
    const response = await fetch(backend + OPS_LIVE_PATH + "/session", {
      headers, cache: "no-store", redirect: "error", signal: AbortSignal.timeout(5000),
    });
    if (response.status === 403) return problem(403, "SCOPE_DENIED");
    if (!response.ok) return problem(503, "LIVE_UNAVAILABLE");
    const granted: unknown = (await response.json()).scopes;
    if (!Array.isArray(granted) || !granted.includes("ops:read")) return problem(403, "SCOPE_DENIED");
    scopes = OPS_LIVE_SCOPES.filter(scope => granted.includes(scope));
  } catch {
    return problem(503, "LIVE_UNAVAILABLE");
  }

  const ticket = await issueOpsTicket({
    key: secret,
    aud: OPS_LIVE_AUDIENCE,
    sub: subject,
    scopes,
    origin,
  });
  return Response.json({ data: { ticket } }, { headers: NO_STORE });
}
