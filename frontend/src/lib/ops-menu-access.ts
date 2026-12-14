"use client";

import type { OpsCapabilities } from "@kor-travel/ui/ops";
import { createContext, useMemo, useSyncExternalStore } from "react";

import { readOps, session } from "@/lib/ops-read";

type Capabilities = readonly string[];
const empty: Capabilities = [];
const serverSnapshot = () => empty;
export const MenuAccessContext = createContext<(names: Capabilities) => void>(() => {});

// 운영 화면에서는 OpsAccess가 방금 확인한 권한을 쓴다. 나머지 화면도 셸이 유지되는 동안
// 포커스 복귀와 세션 무효화를 반영하되, 권한 확인 전에는 운영 링크를 만들지 않는다.
function createMenuAccess(standalone: boolean) {
  let current = empty;
  let pending: AbortController | undefined;
  let notify: (() => void) | undefined;

  function publish(names: Capabilities) {
    pending?.abort();
    pending = undefined;
    current = names;
    notify?.();
  }

  function refresh() {
    if (document.visibilityState !== "visible") return publish(empty);
    if (!standalone) return;
    pending?.abort();
    const request = new AbortController();
    pending = request;
    const signal = AbortSignal.any([request.signal, AbortSignal.timeout(10_000)]);
    void readOps<OpsCapabilities>("/capabilities", signal).then(({ data }) => {
      if (!request.signal.aborted) publish(Array.isArray(data?.capabilities) ? data.capabilities : empty);
    }).catch(() => {
      if (!request.signal.aborted) publish(empty);
    });
  }

  function subscribe(update: () => void) {
    notify = update;
    const clear = () => publish(empty);
    const unsubscribe = session.subscribe(clear);
    const restore = (event: PageTransitionEvent) => { if (event.persisted) refresh(); };
    window.addEventListener("focus", refresh);
    window.addEventListener("pagehide", clear);
    window.addEventListener("pageshow", restore);
    document.addEventListener("visibilitychange", refresh);
    refresh();
    return () => {
      notify = undefined;
      pending?.abort();
      unsubscribe();
      window.removeEventListener("focus", refresh);
      window.removeEventListener("pagehide", clear);
      window.removeEventListener("pageshow", restore);
      document.removeEventListener("visibilitychange", refresh);
    };
  }

  return { subscribe, publish, read: () => current };
}

export function useMenuAccess(pathname: string, locked: boolean) {
  const store = useMemo(() => createMenuAccess(
    !locked && !["/ops", "/ops/overview", "/ops/resources"].includes(pathname)
  ), [pathname, locked]);
  const capabilities = useSyncExternalStore(store.subscribe, store.read, serverSnapshot);
  return { capabilities, publish: store.publish };
}
