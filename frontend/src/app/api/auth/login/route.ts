import { readBoundedJsonObject } from "@kor-travel/ui/admin-request";
import { NextRequest, NextResponse } from "next/server";

import { recordAuthAuditEvent } from "@/lib/auth-audit";
import {
  SESSION_COOKIE_NAME,
  adminSession,
  adminUsernameFromEnv,
  loginBucket,
  loginGuard,
  requestHasSameOrigin,
  sanitizeLocalPath,
  verifyAdminLogin,
} from "@/lib/auth";

// 로그인 본문은 아이디·비밀번호·이동 경로뿐이다. 큰 본문은 읽기 전에 끊는다.
const LOGIN_BODY_MAX_BYTES = 4096;

export async function POST(request: NextRequest) {
  if (!requestHasSameOrigin(request)) {
    await recordAuthAuditEvent(request, { eventType: "login", outcome: "denied", reason: "invalid_origin" });
    return NextResponse.json({ error: "INVALID_ORIGIN" }, { status: 403 });
  }

  const body = await readBoundedJsonObject(request, LOGIN_BODY_MAX_BYTES);
  if (!body.ok) {
    const tooLarge = body.reason === "too-large";
    await recordAuthAuditEvent(request, {
      eventType: "login",
      outcome: "denied",
      reason: tooLarge ? "body_too_large" : "invalid_json",
    });
    return NextResponse.json(
      { error: tooLarge ? "PAYLOAD_TOO_LARGE" : "INVALID_JSON" },
      { status: tooLarge ? 413 : 400 },
    );
  }

  const payload = body.value;
  const username = typeof payload.username === "string" ? payload.username : "";
  const password = typeof payload.password === "string" ? payload.password : "";
  const nextPath = sanitizeLocalPath(typeof payload.next === "string" ? payload.next : null);
  const audit = (outcome: "succeeded" | "failed" | "denied", reason: string) =>
    recordAuthAuditEvent(request, { attemptedUsername: username, eventType: "login", nextPath, outcome, reason });

  const attempt = await loginGuard.attempt(await loginBucket(request, username), () =>
    verifyAdminLogin({ username, password }),
  );
  switch (attempt.outcome) {
    case "limited":
      await audit("denied", "rate_limited");
      return NextResponse.json(
        { error: "RATE_LIMITED" },
        { status: 429, headers: { "Retry-After": String(attempt.retryAfterSeconds) } },
      );
    case "unavailable":
      await audit("failed", "rate_limit_unavailable");
      return NextResponse.json({ error: "AUTH_UNAVAILABLE" }, { status: 503, headers: { "Retry-After": "1" } });
    case "misconfigured":
      await audit("failed", "misconfigured");
      return NextResponse.json({ error: "AUTH_MISCONFIGURED" }, { status: 503 });
    case "invalid":
      await audit("denied", "invalid_credentials");
      return NextResponse.json({ error: "INVALID_CREDENTIALS" }, { status: 401 });
    case "ok":
      break;
  }

  // 기존 쿠키를 먼저 폐기한다. 폐기를 기록하지 못하면 복사된 쿠키가 계속 유효하므로 새 쿠키도 주지 않는다.
  let session: string;
  try {
    const previous = adminSession.readCookie(request);
    if (previous && (await adminSession.revoke(previous, request)) === "unavailable") {
      throw new Error("session revocation unavailable");
    }
    session = await adminSession.issue(adminUsernameFromEnv(), request);
  } catch {
    await audit("failed", "session_state_unavailable");
    return NextResponse.json({ error: "AUTH_UNAVAILABLE" }, { status: 503 });
  }
  await audit("succeeded", "authenticated");

  const response = NextResponse.json({ ok: true, next: nextPath });
  response.cookies.set(SESSION_COOKIE_NAME, session, adminSession.cookieOptions(request));
  return response;
}
