// SPDX-License-Identifier: GPL-3.0-or-later
"use client";

import { hasAdminRole } from "@kor-travel/ui/admin-identity";
import type { SettingsState } from "@kor-travel/ui/settings";
import { useQueryClient } from "@tanstack/react-query";
import { useEffectEvent, useLayoutEffect, useMemo, useRef, useState } from "react";
import { flushSync } from "react-dom";

import { ADMIN_IDENTITY_KEY, useAdminIdentity } from "@/lib/admin-identity";
import { session } from "@/lib/ops-read";

// 세션 폐기는 경로 전환과 별개로 처리한다. 이전 화면의 지연된 동작도 막는다.
export function useSettingsSession() {
  const client = useQueryClient();
  const account = useAdminIdentity();
  const { roles, actor } = account;
  const [expired, setExpired] = useState(false);
  const [revision, setRevision] = useState(0);
  const query = client.getQueryState(ADMIN_IDENTITY_KEY);
  const failed = account.unavailable || query?.status === "error";
  const state: SettingsState = expired ? "denied" : failed ? "error"
    : roles.status === "pending" || account.isFetching || query?.fetchStatus === "paused" ? "loading" : actor?.trim() ? "ready" : "denied";
  const sessionKey = state === "ready" ? JSON.stringify([actor, roles.status, roles.roles, revision]) : null;
  // 같은 계정으로 돌아와도 이전 화면의 콜백은 다시 유효해지지 않는다.
  const generation = useMemo(() => ({ sessionKey }), [sessionKey]);
  const current = useRef<typeof generation | null>(null);
  const recheck = useEffectEvent(() => {
    if (expired) return;
    // 다음 브라우저 이벤트 전에 이전 동작과 화면을 함께 폐기한다.
    current.current = null;
    flushSync(() => {
      account.refetch();
      setRevision(value => value + 1);
    });
  });
  useLayoutEffect(() => {
    current.current = generation;
    const focus = () => recheck();
    const restore = (event: PageTransitionEvent) => { if (event.persisted) recheck(); };
    window.addEventListener("focus", focus);
    window.addEventListener("pageshow", restore);
    const unsubscribe = session.subscribe(() => {
      current.current = null;
      setExpired(true);
    });
    return () => {
      current.current = null;
      window.removeEventListener("focus", focus);
      window.removeEventListener("pageshow", restore);
      unsubscribe();
    };
  }, [generation]);
  return {
    sessionKey, state, retry: account.refetch,
    isAdmin: sessionKey !== null && hasAdminRole(roles, "admin"),
    isCurrent: () => sessionKey !== null && current.current === generation,
  };
}
