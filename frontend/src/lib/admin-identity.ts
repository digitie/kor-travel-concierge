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
  /** 응답을 한 번도 받지 못한 채 조회가 실패했다(역할 없음). 형식 오류와 같은 안내·"권한 확인 불가"로 보인다. */
  unavailable: boolean;
  refetch: () => void;
  isFetching: boolean;
};

/**
 * 현재 관리 세션의 actor와 기준 역할(Common AC-17 fail-closed). 응답을 기다리는 동안은 역할 없음(`pending`)이고,
 * `roles`가 없거나 틀린 2xx 응답은 빈 역할 집합(`malformed`)이다.
 * - 이미 받은 응답이 있으면 다시 받다 실패해도(react-query는 직전 `data`를 남긴다) 그 역할을 유지한다 — 일시 장애로
 *   확인된 권한이 사라지지 않게 한다.
 * - 한 번도 받지 못하고 실패하면 역할 없음이고 `unavailable`이다(셸은 다시 시도 안내를 보인다). 형식 오류 지표로는
 *   세지 않는다.
 * 역할 판단은 백엔드가 다시 하므로 화면 표시·편집 가능 여부에만 쓴다.
 */
export function useAdminIdentity(): AdminSessionIdentity {
  const query = useQuery<unknown>({
    queryKey: ADMIN_IDENTITY_KEY,
    queryFn: getAdminIdentity,
    staleTime: 60_000,
    retry: false,
  });
  const unavailable = query.isError && query.data === undefined;
  const roles = useAdminRoles(query.data, { pending: query.isPending || unavailable });
  return {
    actor: actorOf(query.data),
    roles,
    unavailable,
    refetch: () => void query.refetch(),
    isFetching: query.isFetching,
  };
}
