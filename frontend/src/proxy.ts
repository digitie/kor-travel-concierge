import { createAdminPageGate } from "@kor-travel/ui/admin-auth";
import { NextRequest, NextResponse } from "next/server";

import { adminAuth, sanitizeLocalPath } from "@/lib/auth";
import { isPublicPath } from "@/lib/public-paths";

// 쿠키의 유무가 아니라 세션을 검증한다. 상태 저장소 장애는 로그인으로 보내지 않고 503이라 쿠키가 남고, 설정 누락은 화면이면
// 로그인 화면의 안내를 보게 한다. `/login`도 여기로 온다. 이미 로그인했으면 가려던 화면으로 보낸다.
const gate = createAdminPageGate({ ...adminAuth, sanitizeNext: sanitizeLocalPath });

export async function proxy(request: NextRequest) {
  if (isPublicPath(request.nextUrl.pathname)) return NextResponse.next();
  return (await gate(request)) ?? NextResponse.next();
}

// 인증을 건너뛰는 것은 경로 prefix로만 정한다(public-paths.ts의 정적 prefix와 같은 집합). 예전 matcher는
// 확장자(.png·.js·.css·.map 등)로 끝나는 모든 경로를 뺐다 — `/place/x.png`·`/review/1.css`처럼 동적 segment에
// 확장자를 붙이면 proxy 없이 관리자 레이아웃이 렌더돼 실행 시 지도 키(T-212)까지 인증 없이 실렸다.
// public/에는 빌드가 복사하는 maplibre worker만 있다.
export const config = {
  matcher: ["/((?!_next/static/|_next/image|favicon\\.ico$|maplibre/).*)"],
};
