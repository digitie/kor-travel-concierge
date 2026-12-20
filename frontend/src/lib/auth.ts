// 관리 UI 서버 세션 설정(서버 전용). 세션 쿠키·로그인 실패 제한·Origin·신뢰 IP 판정은
// `@kor-travel/ui`의 서버 전용 subpath가 맡고, 여기에는 Concierge가 정하는 값만 둔다
// (common `docs/architecture/admin-server-session.md` 이관 노트 — Concierge 항목).
//
// - audience `kor-travel-concierge-ui`, payload `v` 2, 쿠키 `ktc_ui_session`(이관 전 발급 쿠키도 그대로 검증된다).
// - 서명 비밀은 `KTC_UI_SESSION_SECRET` 자체를 먼저 확인한 뒤 `${비밀}:${nonce}`를 쓴다(합친 값만 보면 미설정을
//   잡지 못한다). nonce·폐기 표식은 파일 저장소(`auth-session-store.ts`)가 정본이다.
// - 클라이언트 IP는 `KTC_UI_TRUST_FORWARDED_IPS`(참·거짓 또는 단 수)만큼 XFF 오른쪽에서 고른다.
import {
  constantTimeEqual,
  createAdminSession,
  isStrongSessionSecret,
  type AdminSession,
  type SessionRevocationStore,
  type SessionVerification,
} from "@kor-travel/ui/admin-session";
import { createLoginGuard, createMemoryLoginRateLimitStore, hashLoginBucket } from "@kor-travel/ui/admin-login-limit";
import { createPasswordRotation } from "@kor-travel/ui/admin-password-rotation";
import {
  isSameOriginRequest,
  parseOriginList,
  parseTrustedProxyHops,
  trustedClientIp,
  type RequestHeadersLike,
} from "@kor-travel/ui/admin-request";
import { createLoginPathSanitizer } from "@kor-travel/ui/navigation";

import { revokeSession, sessionIsRevoked, sessionSigningSecret } from "./auth-session-store";

export const SESSION_COOKIE_NAME = "ktc_ui_session";
export const SESSION_AUDIENCE = "kor-travel-concierge-ui";
export const SESSION_VERSION = 2;

const ADMIN_USERNAME_ENV = "KTC_ADMIN_USERNAME";
const ADMIN_PASSWORD_HASH_ENV = "KTC_ADMIN_PASSWORD_HASH";
const SESSION_SECRET_ENV = "KTC_UI_SESSION_SECRET";
const TRUST_FORWARDED_IPS_ENV = "KTC_UI_TRUST_FORWARDED_IPS";
// TLS 종단 리버스 프록시가 X-Forwarded-Proto를 넣지 않아 요청 origin이 http로 재구성되는 환경에서도
// https 공개 도메인을 허용하도록 신뢰할 브라우저 origin을 쉼표로 둔다(예: https://concierge.example.org).
const PUBLIC_ORIGINS_ENV = "KTC_UI_PUBLIC_ORIGINS";

type Env = Record<string, string | undefined>;

export type LoginVerification = "ok" | "invalid" | "misconfigured";
export type SessionStatus = SessionVerification["status"];

export function adminUsernameFromEnv(env: Env = process.env): string {
  return (env[ADMIN_USERNAME_ENV] ?? "admin").trim() || "admin";
}

export function adminPasswordRotation(env: Env = process.env) {
  return createPasswordRotation({
    path: env.KTC_UI_PASSWORD_DB,
    actor: adminUsernameFromEnv(env),
    bootstrapHash: env[ADMIN_PASSWORD_HASH_ENV]?.trim(),
  });
}

export async function verifyAdminLogin(
  input: { username: string; password: string },
  env: Env = process.env,
): Promise<LoginVerification> {
  const passwordHash = env[ADMIN_PASSWORD_HASH_ENV]?.trim();
  if ((!passwordHash && env.KTC_UI_PASSWORD_DB === undefined) || !isStrongSessionSecret(env[SESSION_SECRET_ENV]?.trim())) {
    return "misconfigured";
  }
  // 사용자명이 달라도 PBKDF2 검증을 항상 수행한다. 즉시 반환하면 응답 시간이 사용자명 일치 여부를 드러낸다.
  const usernameOk = constantTimeEqual(input.username.trim(), adminUsernameFromEnv(env));
  try {
    const passwordOk = await adminPasswordRotation(env).verify(input.password);
    return usernameOk && passwordOk ? "ok" : "invalid";
  } catch {
    return "misconfigured";
  }
}

/** 파일 폐기 표식을 공용 `SessionRevocationStore` 계약으로 감싼다. 예외는 세션 판정 `unavailable`이 된다. */
function fileRevocationStore(env: Env, now: () => number): SessionRevocationStore {
  return {
    isRevoked: (ref) => sessionIsRevoked(env, ref.sid, ref.exp),
    revoke: (ref) => revokeSession(env, ref.sid, ref.exp, Math.floor(now() / 1000)),
  };
}

/** 시험에서 env·시각을 바꿔 만들 수 있게 공장 함수로 둔다. 운영 코드는 `adminSession`을 쓴다. */
export function createConciergeSession(env: Env = process.env, now: () => number = Date.now): AdminSession {
  return createAdminSession({
    audience: SESSION_AUDIENCE,
    cookieName: SESSION_COOKIE_NAME,
    version: SESSION_VERSION,
    secret: async () => {
      const secret = env[SESSION_SECRET_ENV]?.trim();
      if (!isStrongSessionSecret(secret)) return undefined;
      return sessionSigningSecret(env);
    },
    expectedSubject: () => adminUsernameFromEnv(env),
    // 기존 동작과 같이 앞단 프록시의 X-Forwarded-Proto·Host를 믿는다(Secure 판정·Origin 재구성).
    https: { trustForwardedHeaders: true },
    revocations: fileRevocationStore(env, now),
    now,
  });
}

export const adminSession = createConciergeSession();

type CookieRequest = RequestHeadersLike & {
  method?: string;
  cookies?: { get(name: string): { value: string } | undefined };
};

/**
 * 요청 세션 상태. 쿠키가 없으면 상태 저장소를 건드리지 않고 `invalid`(로그인 이동)로 끝낸다.
 * `misconfigured`·`unavailable`은 보호 자원을 열지 않고 503으로 응답한다.
 */
export async function requestSessionStatus(
  request: CookieRequest,
  session: AdminSession = adminSession,
): Promise<SessionStatus> {
  if (!session.readCookie(request)) return "invalid";
  return (await session.verifyRequest(request)).status;
}

export function requestHasSameOrigin(request: RequestHeadersLike, env: Env = process.env): boolean {
  // Origin이 없으면 거절한다(kor-travel-docker-manager require_frontend_origin과 같다).
  return isSameOriginRequest(request, {
    publicOrigins: parseOriginList(env[PUBLIC_ORIGINS_ENV]),
    trustForwardedHeaders: true,
  });
}

export function trustedProxyHops(env: Env = process.env): number {
  return parseTrustedProxyHops(env[TRUST_FORWARDED_IPS_ENV]);
}

export function clientIpForSecurity(request: RequestHeadersLike, env: Env = process.env): string | null {
  return trustedClientIp(request, { trustedProxyHops: trustedProxyHops(env) });
}

/**
 * 로그인 실패 버킷. 신뢰 IP가 있으면 IP+계정, 없으면 계정 단위로만 묶인다. 운영에서는 리버스 프록시
 * 단 수를 `KTC_UI_TRUST_FORWARDED_IPS`로 지정해 클라이언트별 제한을 켠다.
 */
export function loginBucket(request: RequestHeadersLike, username: string, env: Env = process.env): Promise<string> {
  const ip = (clientIpForSecurity(request, env) ?? "local").slice(0, 128);
  const who = username.trim().toLowerCase().slice(0, 64);
  return hashLoginBucket(`ip:${ip}|user:${who}`);
}

/** 단일 replica UI라 프로세스 메모리 저장소를 쓴다(5회/10분, 같은 버킷 동시 시도 1개). */
export const loginGuard = createLoginGuard({
  stores: [createMemoryLoginRateLimitStore({ key: SESSION_AUDIENCE })],
});

export const sanitizeLocalPath = createLoginPathSanitizer({ decode: true });
