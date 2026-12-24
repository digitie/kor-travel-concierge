// 관리 UI 로그인과 세션의 설정(서버 전용). 로그인, 로그아웃, 비밀번호 변경, 화면 진입 검사의 순서와 응답은
// `@kor-travel/ui/admin-auth`가 정하고, 여기에는 Concierge가 정하는 값만 둔다.
//
// - audience `kor-travel-concierge-ui`, payload `v` 2, 쿠키 `ktc_ui_session`. 바꾸면 모두 다시 로그인해야 한다.
// - 서명 비밀은 `KTC_UI_SESSION_SECRET` 자체를 먼저 확인한 뒤 `${비밀}:${nonce}`를 쓴다(합친 값만 보면 미설정을
//   잡지 못한다). nonce·폐기 표식은 파일 저장소(`auth-session-store.ts`)가 정본이다.
// - 계정은 비밀번호 저장소(SQLite)에 여럿 둔다. 첫 계정이 `KTC_ADMIN_USERNAME`이고 비밀번호를 지금 자리에서 읽는다(ADR-56).
// - 접속 주소는 신뢰하는 프록시의 단 수만큼 XFF 오른쪽에서 고른다.
import { createAdminAccounts } from "@kor-travel/ui/admin-accounts";
import type { AdminAuthOptions } from "@kor-travel/ui/admin-auth";
import { createAdminLoginLimit } from "@kor-travel/ui/admin-login-limit";
import {
  isSameOriginRequest,
  parseOriginList,
  trustedProxyHopsSetting,
  type RequestHeadersLike,
} from "@kor-travel/ui/admin-request";
import {
  createAdminSession,
  isStrongSessionSecret,
  type AdminSession,
  type SessionRevocationStore,
  type SessionVerification,
} from "@kor-travel/ui/admin-session";
import { createLoginPathSanitizer } from "@kor-travel/ui/navigation";

import { recordAuthEvent } from "./auth-audit";
import { revokeSession, sessionIsRevoked, sessionSigningSecret } from "./auth-session-store";

export const SESSION_COOKIE_NAME = "ktc_ui_session";
export const SESSION_AUDIENCE = "kor-travel-concierge-ui";
export const SESSION_VERSION = 2;
/** 백엔드가 관리자 proxy 비밀과 함께만 믿는 역할 헤더. 로그인한 계정의 권한을 넣는다. */
export const ADMIN_ROLES_HEADER = "X-KTC-Roles";

const ADMIN_USERNAME_ENV = "KTC_ADMIN_USERNAME";
const ADMIN_PASSWORD_HASH_ENV = "KTC_ADMIN_PASSWORD_HASH";
const SESSION_SECRET_ENV = "KTC_UI_SESSION_SECRET";
// TLS 종단 리버스 프록시가 X-Forwarded-Proto를 넣지 않아 요청 origin이 http로 재구성되는 환경에서도
// https 공개 도메인을 허용하도록 신뢰할 브라우저 origin을 쉼표로 둔다(예: https://concierge.example.org).
const PUBLIC_ORIGINS_ENV = "KTC_UI_PUBLIC_ORIGINS";

type Env = Record<string, string | undefined>;

export type SessionStatus = SessionVerification["status"];

export function adminUsernameFromEnv(env: Env = process.env): string {
  return (env[ADMIN_USERNAME_ENV] ?? "admin").trim() || "admin";
}

/** 관리자 계정. 저장소 파일은 부를 때마다 열고 닫으므로 요청마다 만들어도 된다. 경로가 빈 값이면 로그인을 막는다. */
export function adminAccounts(env: Env = process.env) {
  return createAdminAccounts({
    path: env.KTC_UI_PASSWORD_DB,
    username: adminUsernameFromEnv(env),
    bootstrapHash: env[ADMIN_PASSWORD_HASH_ENV]?.trim(),
  });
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
    // 비밀번호를 바꾸거나 계정을 멈추면 그 전에 받은 세션을 끝낸다.
    validFrom: (username) => adminAccounts(env).session.validFrom(username),
    passwordChangeRequired: (username) => adminAccounts(env).session.passwordChangeRequired(username),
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

export type AdminRequest =
  | { status: "valid"; actor: string; roles: string }
  | { status: Exclude<SessionStatus, "valid"> };

/** 로그인한 계정의 이름과 `X-KTC-Roles` 값. 권한은 요청마다 저장소에서 읽는다. */
export async function requestAdmin(request: CookieRequest, session: AdminSession = adminSession): Promise<AdminRequest> {
  if (!session.readCookie(request)) return { status: "invalid" };
  const verified = await session.verifyRequest(request);
  if (verified.status !== "valid") return { status: verified.status };
  try {
    const account = adminAccounts().current(verified.subject);
    return account ? { status: "valid", actor: account.username, roles: account.roles.join(",") } : { status: "invalid" };
  } catch {
    return { status: "unavailable" };
  }
}

/** 로그인하지 않았거나 확인하지 못한 요청의 응답. BFF와 API route가 함께 쓴다. */
export function adminDenied(status: Exclude<SessionStatus, "valid">): Response {
  const headers = { "Cache-Control": "no-store" };
  if (status === "invalid") return Response.json({ error: "AUTH_REQUIRED" }, { status: 401, headers });
  if (status === "password_change") return Response.json({ error: "PASSWORD_CHANGE_REQUIRED" }, { status: 403, headers });
  return Response.json({ error: "AUTH_UNAVAILABLE" }, { status: 503, headers: { ...headers, "Retry-After": "1" } });
}

function originOptions(env: Env = process.env) {
  // Origin이 없으면 거절한다(kor-travel-docker-manager require_frontend_origin과 같다).
  return { publicOrigins: parseOriginList(env[PUBLIC_ORIGINS_ENV]), trustForwardedHeaders: true };
}

export function requestHasSameOrigin(request: RequestHeadersLike, env: Env = process.env): boolean {
  return isSameOriginRequest(request, originOptions(env));
}

/** 신뢰하는 앞단 프록시의 단 수. 새 이름이 비었을 때만 옛 이름을 읽는다. */
export function trustedProxyHops(env: Env = process.env): string | undefined {
  return trustedProxyHopsSetting(env.KTC_UI_TRUSTED_PROXY_HOPS, env.KTC_UI_TRUST_FORWARDED_IPS);
}

export const sanitizeLocalPath = createLoginPathSanitizer({ decode: true });

/** 로그인, 로그아웃, 비밀번호 변경 route와 화면 진입 검사(proxy)가 함께 쓴다. */
export const adminAuth: AdminAuthOptions = {
  session: adminSession,
  username: (attempted) => adminAccounts().login.username(attempted),
  origin: () => originOptions(),
  trustedProxyHops: () => trustedProxyHops(),
  record: recordAuthEvent,
};

/** 로그인과 계정 관리의 비밀번호 확인이 실패 횟수를 함께 센다. */
export const loginLimit = createAdminLoginLimit({ key: SESSION_AUDIENCE, perAccount: true });
