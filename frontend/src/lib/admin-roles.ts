// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 kor-travel-concierge contributors
// 관리 세션 기준 역할(viewer ⊂ operator ⊂ admin, 공용 ADR-024). 서버(BFF) 전용이다.

type Env = Record<string, string | undefined>;

/** 공용 역할 계층. 뒤의 역할이 앞의 역할을 모두 포함한다. `@kor-travel/ui/admin-identity`의 순서와 같다. */
export const ADMIN_ROLE_ORDER = ["viewer", "operator", "admin"] as const;
export type AdminRole = (typeof ADMIN_ROLE_ORDER)[number];

/** 백엔드가 관리자 proxy 비밀과 함께만 믿는 세션 역할 헤더(`X-KTC-Roles`). */
export const ADMIN_ROLES_HEADER = "X-KTC-Roles";
export const ADMIN_SESSION_ROLES_ENV = "KTC_ADMIN_SESSION_ROLES";
/** 형식이 틀린 설정은 이 값으로 보내 백엔드가 403으로 거부하게 한다(조용히 admin으로 올리지 않는다). */
const INVALID_ROLES = "invalid";

/**
 * 세션 역할(낮은 순으로 펼침). 변수가 없으면 기존 단일 관리자처럼 admin이다.
 * 빈 값은 역할 없음(빈 배열), 모르는 역할이 섞이면 null이다.
 */
export function sessionRoles(env: Env = process.env): AdminRole[] | null {
  const raw = env[ADMIN_SESSION_ROLES_ENV];
  if (raw === undefined) return [...ADMIN_ROLE_ORDER];
  const parts = raw.split(",").map((part) => part.trim().toLowerCase()).filter(Boolean);
  if (!parts.every((part): part is AdminRole => (ADMIN_ROLE_ORDER as readonly string[]).includes(part))) {
    return null;
  }
  if (parts.length === 0) return [];
  const top = Math.max(...parts.map((part) => ADMIN_ROLE_ORDER.indexOf(part)));
  return [...ADMIN_ROLE_ORDER.slice(0, top + 1)];
}

/** 백엔드로 보낼 역할 헤더 값. 빈 값은 그대로 보내 백엔드가 fail-closed로 거부한다. */
export function sessionRolesHeader(env: Env = process.env): string {
  return sessionRoles(env)?.join(",") ?? INVALID_ROLES;
}
