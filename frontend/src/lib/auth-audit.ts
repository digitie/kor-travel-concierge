// 로그인·로그아웃 감사 기록(서버 전용). 대기 상한, 건수 제한, 무예외는 `@kor-travel/ui/admin-auth-audit`이
// 맡고, 여기에는 Concierge 내부 API 경로와 행위자·프록시 비밀 헤더만 둔다.
import { createAuthAuditRecorder, createHttpAuthAuditSink } from "@kor-travel/ui/admin-auth-audit";

const AUTH_AUDIT_ACTOR = "ui-auth";

function backendOrigin(): string {
  return (process.env.BACKEND_ORIGIN ?? "http://localhost:12601").replace(/\/$/, "");
}

/** 로그인 UX를 감사 저장소 가용성에 종속시키지 않는다. 실패해도 예외 없이 2초 안에 돌아온다. */
export const recordAuthEvent = createAuthAuditRecorder({
  send: createHttpAuthAuditSink({
    url: () => `${backendOrigin()}/api/v1/admin/auth-events`,
    headers: () => {
      const headers: Record<string, string> = { "x-ktc-actor": AUTH_AUDIT_ACTOR };
      const proxySecret = process.env.KTC_ADMIN_PROXY_SECRET?.trim();
      if (proxySecret) headers["x-ktc-admin-proxy-secret"] = proxySecret;
      return headers;
    },
    // 기록 API에 요청 ID 칸이 없다.
    requestIdIn: "omit",
  }),
  onFailure: (event, cause) => console.warn(`[auth-audit] ${event.eventType}/${event.outcome}: ${cause}`),
});
