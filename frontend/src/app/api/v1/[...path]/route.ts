// REST API BFF 프록시 (ADR-24).
//
// 브라우저는 same-origin `/api/v1/*`로 요청하고, 이 Route Handler가 서버에서 백엔드로 프록시한다.
// 대상 검증·헤더 허용 목록·취소(499)·시간 초과·304·Location 처리는 `@kor-travel/ui/admin-bff`가 맡는다.
// Concierge가 정하는 것은 아래뿐이다.
// - 내부 경로 접두 `/api/v1/`(segment 앞에 `api`·`v1`을 붙인다). 브라우저도 같은 경로를 쓰므로 `publicPathPrefix: ""`.
// - 인증 코드(`X-API-Key`)는 서버 전용 env(`BACKEND_API_KEY`)에서만 붙인다. 브라우저 번들·네트워크에 노출되지 않는다.
// - 행위자·프록시 비밀(`X-KTC-Actor`·`X-KTC-Admin-Proxy-Secret`)은 백엔드 `resolve_admin_proxy_actor`가 확인한다.
//   브라우저가 보낸 같은 이름의 헤더는 허용 목록 밖이라 전달되지 않는다.
// - 브라우저 `X-Request-ID`는 버리고 여기서 새로 발급한다(운영 콘솔 요청 타임라인, T-221).
import {
  DEFAULT_BFF_REQUEST_HEADERS,
  DEFAULT_BFF_RESPONSE_HEADERS,
  createBffHandler,
} from "@kor-travel/ui/admin-bff";
import { isStateChangingMethod } from "@kor-travel/ui/admin-request";
import { type NextRequest } from "next/server";

import { ADMIN_ROLES_HEADER, sessionRolesHeader } from "@/lib/admin-roles";
import { adminUsernameFromEnv, requestHasSameOrigin, requestSessionStatus } from "@/lib/auth";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const NO_STORE = { "Cache-Control": "no-store" };

const proxy = createBffHandler({
  // Compose에서는 컨테이너 간 `http://api:8000`.
  internalBase: () => process.env.BACKEND_ORIGIN ?? "http://localhost:12601",
  allowPrefixes: ["/api/v1/"],
  publicPathPrefix: "",
  // 허용 목록 밖의 브라우저 헤더(`x-api-key`·`x-ktc-actor`·`x-ktc-admin-proxy-secret`·`x-ktc-roles`·`x-request-id`)는 버린다.
  requestHeaders: DEFAULT_BFF_REQUEST_HEADERS,
  // 운영 콘솔 Dagster 화면이 원본 UI 링크(`Link: <…>; rel="alternate"`)를 읽는다.
  responseHeaders: [...DEFAULT_BFF_RESPONSE_HEADERS, "link"],
  authorize: async (request) => {
    const status = await requestSessionStatus(request as NextRequest);
    if (status === "invalid") return Response.json({ error: "AUTH_REQUIRED" }, { status: 401, headers: NO_STORE });
    if (status !== "valid") {
      return Response.json({ error: "AUTH_UNAVAILABLE" }, { status: 503, headers: { ...NO_STORE, "Retry-After": "1" } });
    }
    // 값을 바꾸는 요청은 로그인·비밀번호 route와 같은 출처 규칙을 따른다.
    if (isStateChangingMethod(request.method) && !requestHasSameOrigin(request)) {
      return Response.json({ error: "INVALID_ORIGIN" }, { status: 403, headers: NO_STORE });
    }
    const proxySecret = process.env.KTC_ADMIN_PROXY_SECRET?.trim();
    return {
      headers: {
        // 비어 있으면(로컬/E2E 무인증) 붙이지 않는다.
        "X-API-Key": process.env.BACKEND_API_KEY || null,
        "X-KTC-Actor": proxySecret ? adminUsernameFromEnv() : null,
        "X-KTC-Admin-Proxy-Secret": proxySecret || null,
        // 세션 역할. 백엔드가 조회 viewer·운영 operator·설정과 삭제 admin으로 가른다(ADR-024).
        [ADMIN_ROLES_HEADER]: proxySecret ? sessionRolesHeader() : null,
      },
    };
  },
});

type RouteContext = { params: Promise<{ path: string[] }> };

async function handle(request: NextRequest, context: RouteContext): Promise<Response> {
  const path = (await context.params).path ?? [];
  // 경로 검증은 weather 중계와 같다. `%`가 남은 segment는 받지 않는다.
  if (path.some((segment) => segment.includes("%"))) {
    return Response.json({ error: "INVALID_PATH" }, { status: 400, headers: NO_STORE });
  }
  // 로그인 기록은 로그인·로그아웃 route가 서버에서만 남긴다. 브라우저는 읽기만 한다.
  if (path.join("/") === "admin/auth-events" && request.method !== "GET" && request.method !== "HEAD") {
    return Response.json({ error: "FORBIDDEN" }, { status: 403, headers: NO_STORE });
  }
  return proxy(request, ["api", "v1", ...path]);
}

export {
  handle as GET,
  handle as POST,
  handle as PUT,
  handle as PATCH,
  handle as DELETE,
};
