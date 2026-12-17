// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 kor-travel-concierge contributors
"use client";

import { useQuery } from "@tanstack/react-query";

import { getAdminIdentity, type AdminIdentity } from "@/lib/api";

export const ADMIN_IDENTITY_KEY = ["admin-identity"] as const;

/** 현재 관리 세션의 actor와 기준 역할. 역할 판단은 백엔드가 다시 하므로 화면 표시·편집 가능 여부에만 쓴다. */
export function useAdminIdentity() {
  return useQuery<AdminIdentity>({
    queryKey: ADMIN_IDENTITY_KEY,
    queryFn: getAdminIdentity,
    staleTime: 60_000,
    retry: false,
  });
}

export function identityHasRole(identity: AdminIdentity | undefined, role: AdminIdentity["roles"][number]): boolean {
  return Array.isArray(identity?.roles) && identity.roles.includes(role);
}
