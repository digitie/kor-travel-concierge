// 관리 UI 로그인과 세션의 설정(서버 전용). 로그인, 로그아웃, 비밀번호 변경, 화면 진입 검사의 순서와 응답은
// `@kor-travel/ui/admin-auth`가 정하고, 여기에는 Concierge가 정하는 값만 둔다.
//
// - audience `kor-travel-concierge-ui`, payload `v` 2, 쿠키 `ktc_ui_session`. 바꾸면 모두 다시 로그인해야 한다.
// - 서명 비밀은 `KTC_UI_SESSION_SECRET` 자체를 먼저 확인한 뒤 `${비밀}:${nonce}`를 쓴다(합친 값만 보면 미설정을
//   잡지 못한다). nonce·폐기 표식은 파일 저장소(`auth-session-store.ts`)가 정본이다.
// - 접속 주소는 신뢰하는 프록시의 단 수만큼 XFF 오른쪽에서 고른다.
import type { AdminAuthOptions } from "@kor-travel/ui/admin-auth";
import { createPasswordRotation } from "@kor-travel/ui/admin-password-rotation";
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

export function adminPasswordRotation(env: Env = process.env) {
  return createPasswordRotation({
    path: env.KTC_UI_PASSWORD_DB,
    actor: adminUsernameFromEnv(env),
    bootstrapHash: env[ADMIN_PASSWORD_HASH_ENV]?.trim(),
  });
}

/** 비밀번호 설정이 하나라도 있는가. 저장소 경로를 적었으면 초기 해시가 없어도 된다. */
export function adminPasswordConfigured(env: Env = process.env): boolean {
  return Boolean(env[ADMIN_PASSWORD_HASH_ENV]?.trim()) || env.KTC_UI_PASSWORD_DB !== undefined;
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
    // 비밀번호를 바꾸면 그 전에 받은 다른 기기의 세션을 끝낸다.
    validFrom: () => adminPasswordRotation(env).changedAt(),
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
  username: () => adminUsernameFromEnv(),
  origin: () => originOptions(),
  trustedProxyHops: () => trustedProxyHops(),
  record: recordAuthEvent,
};
