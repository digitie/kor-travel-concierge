// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 kor-travel-concierge contributors
"use client";

import { useQuery } from "@tanstack/react-query";

import { getAdminIdentity, type AdminIdentity } from "@/lib/api";

export const ADMIN_IDENTITY_KEY = ["admin-identity"] as const;

const ROLE_KEYS = new Set(["viewer", "operator", "admin"]);

/** 응답 모양이 다르면(구 백엔드·오류 본문) null로 둔다. 셸 하단 표시가 깨지지 않게 한다. */
function parseIdentity(value: unknown): AdminIdentity | null {
  if (!value || typeof value !== "object") return null;
  const { actor, roles } = value as Partial<AdminIdentity>;
  if (typeof actor !== "string" || !Array.isArray(roles)) return null;
  return { actor, roles: roles.filter((role): role is AdminIdentity["roles"][number] => ROLE_KEYS.has(role)) };
}

/** 현재 관리 세션의 actor와 기준 역할. 역할 판단은 백엔드가 다시 하므로 화면 표시·편집 가능 여부에만 쓴다. */
export function useAdminIdentity() {
  return useQuery<AdminIdentity | null>({
    queryKey: ADMIN_IDENTITY_KEY,
    queryFn: async () => parseIdentity(await getAdminIdentity()),
    staleTime: 60_000,
    retry: false,
  });
}

export function identityHasRole(identity: AdminIdentity | null | undefined, role: AdminIdentity["roles"][number]): boolean {
  return identity?.roles.includes(role) ?? false;
}
