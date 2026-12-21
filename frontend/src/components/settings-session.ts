// SPDX-License-Identifier: GPL-3.0-or-later
"use client";

import { hasAdminRole } from "@kor-travel/ui/admin-identity";
import { useSettingsSessionGuard, type SettingsState } from "@kor-travel/ui/settings";
import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { ADMIN_IDENTITY_KEY, useAdminIdentity } from "@/lib/admin-identity";
import { session } from "@/lib/ops-read";

// 세션 폐기는 경로 전환과 별개로 처리한다. 이전 화면의 지연된 동작도 막는다.
export function useSettingsSession() {
  const client = useQueryClient();
  const account = useAdminIdentity();
  const { roles, actor } = account;
  const [revision, setRevision] = useState(0);
  const query = client.getQueryState(ADMIN_IDENTITY_KEY);
  const failed = account.unavailable || query?.status === "error";
  const status: SettingsState = failed ? "error"
    : roles.status === "pending" || account.isFetching || (query && query.fetchStatus !== "idle") ? "loading" : actor?.trim() ? "ready" : "denied";
  const readyKey = status === "ready" ? JSON.stringify([actor, roles.status, roles.roles, revision]) : null;
  const { expired, isCurrent } = useSettingsSessionGuard({
    sessionKey: readyKey,
    subscribe: session.subscribe,
    recheck: () => {
      void account.refetch();
      setRevision(value => value + 1);
    },
  });
  const state: SettingsState = expired ? "denied" : status;
  const sessionKey = expired ? null : readyKey;
  return {
    sessionKey, state, retry: account.refetch,
    isAdmin: sessionKey !== null && hasAdminRole(roles, "admin"),
    isCurrent,
  };
}
