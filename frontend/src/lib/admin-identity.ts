// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 kor-travel-concierge contributors
"use client";

import { useQuery } from "@tanstack/react-query";
import { type AdminRolesState, useAdminRoles } from "@kor-travel/ui/admin-roles-notice";

import { getAdminIdentity } from "@/lib/api";

export const ADMIN_IDENTITY_KEY = ["admin-identity"] as const;

/** 응답 본문의 actor. 문자열이 아니면 표시하지 않는다(셸 하단은 "관리자 계정"으로 남는다). */
function actorOf(body: unknown): string | undefined {
  if (!body || typeof body !== "object") return undefined;
  const { actor } = body as { actor?: unknown };
  return typeof actor === "string" ? actor : undefined;
}

export type AdminSessionIdentity = {
  actor: string | undefined;
  /** Common `useAdminRoles` 결과. 권한 판단은 `hasAdminRole(roles, …)`로만 한다(AC-17). */
  roles: AdminRolesState;
  refetch: () => void;
  isFetching: boolean;
};

/**
 * 현재 관리 세션의 actor와 기준 역할(Common AC-17 fail-closed). 응답을 기다리는 동안은 역할 없음(`pending`)이고,
 * `roles`가 없거나 틀린 2xx 응답은 빈 역할 집합(`malformed`)이다. 조회 자체가 실패하면(401은 BFF·proxy가 로그인으로
 * 보내고, 그 밖의 실패는 셸을 깨지 않게) 형식 오류로 보지 않고 역할 없음으로 둔다. 역할 판단은 백엔드가 다시 하므로
 * 화면 표시·편집 가능 여부에만 쓴다.
 */
export function useAdminIdentity(): AdminSessionIdentity {
  const query = useQuery<unknown>({
    queryKey: ADMIN_IDENTITY_KEY,
    queryFn: getAdminIdentity,
    staleTime: 60_000,
    retry: false,
  });
  const roles = useAdminRoles(query.data, { pending: query.isPending || query.isError });
  return {
    actor: actorOf(query.data),
    roles,
    refetch: () => void query.refetch(),
    isFetching: query.isFetching,
  };
}
