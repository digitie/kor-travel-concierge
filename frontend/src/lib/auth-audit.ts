// 로그인·로그아웃 감사 기록(서버 전용). 기록·대기 상한·무예외는 `@kor-travel/ui/admin-auth-audit`이
// 맡고, 여기에는 Concierge 내부 API 경로와 행위자·프록시 비밀 헤더만 둔다.
import {
  auditContextFromRequest,
  createAuthAuditRecorder,
  createHttpAuthAuditSink,
  type AuthAuditEvent,
} from "@kor-travel/ui/admin-auth-audit";
import type { RequestHeadersLike } from "@kor-travel/ui/admin-request";

import { trustedProxyHops } from "@/lib/auth";

const AUTH_AUDIT_ACTOR = "ui-auth";
// 감사 저장소 장애가 인증 UI의 응답 예산을 소진하지 않도록 제한한다.
const AUTH_AUDIT_TIMEOUT_MS = 2_000;

function backendOrigin(): string {
  return (process.env.BACKEND_ORIGIN ?? "http://localhost:12601").replace(/\/$/, "");
}

const record = createAuthAuditRecorder({
  timeoutMs: AUTH_AUDIT_TIMEOUT_MS,
  send: createHttpAuthAuditSink({
    url: () => `${backendOrigin()}/api/v1/admin/auth-events`,
    headers: () => {
      const headers: Record<string, string> = { "x-ktc-actor": AUTH_AUDIT_ACTOR };
      const proxySecret = process.env.KTC_ADMIN_PROXY_SECRET?.trim();
      if (proxySecret) headers["x-ktc-admin-proxy-secret"] = proxySecret;
      return headers;
    },
  }),
});

type AuditEvent = Pick<AuthAuditEvent, "attemptedUsername" | "eventType" | "nextPath" | "outcome" | "reason">;

/** 로그인 UX를 감사 저장소 가용성에 종속시키지 않는다. 실패해도 예외 없이 2초 안에 돌아온다. */
export function recordAuthAuditEvent(request: RequestHeadersLike, event: AuditEvent): Promise<void> {
  return record({ ...event, ...auditContextFromRequest(request, { trustedProxyHops: trustedProxyHops() }) });
}
