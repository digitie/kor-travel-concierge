// SPDX-License-Identifier: GPL-3.0-or-later
"use client";

import { useAdminSettingsSession } from "@kor-travel/ui/settings";
import { useQueryClient } from "@tanstack/react-query";

import { ADMIN_IDENTITY_KEY, useAdminIdentity } from "@/lib/admin-identity";
import { session } from "@/lib/ops-read";

/** 설정 화면의 세션 상태. 계정이나 역할이 바뀌거나 창에 돌아오면 이전 화면의 동작을 막는다. */
export function useSettingsSession() {
  const query = useQueryClient().getQueryState(ADMIN_IDENTITY_KEY);
  const { actor, roles, unavailable, isFetching, refetch } = useAdminIdentity();
  return useAdminSettingsSession({
    actor,
    roles,
    loading: roles.status === "pending" || isFetching,
    failed: unavailable || query?.status === "error",
    refetch,
    subscribe: session.subscribe,
  });
}
