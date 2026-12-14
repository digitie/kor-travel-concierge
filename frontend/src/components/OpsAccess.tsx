"use client";

import {
  createOpsActionAdapter, OpsScreenFallback, OpsSessionBoundary,
  type OpsActionHandlers, type OpsAllowedAction, type OpsCapabilities,
} from "@kor-travel/ui/ops";
import { createContext, useCallback, useContext, useEffect, useId, useRef, useState, type ReactNode } from "react";

import { useLiveSession } from "@/components/OpsLive";
import { readOps, session, verifyAdmin } from "@/lib/ops-read";

type Access = OpsCapabilities & { revision: string };
const AccessContext = createContext<Access>({ capabilities: [], actions: [], topics: [], revision: "" });

async function readAccess(signal: AbortSignal) {
  const revision = await verifyAdmin(signal);
  signal.throwIfAborted();
  if (!revision?.trim()) return null;
  const { data, meta } = await readOps<OpsCapabilities>("/capabilities", signal);
  if (!Array.isArray(data?.capabilities) || !Array.isArray(data.actions)) return null;
  const access: Access = { revision, capabilities: [...data.capabilities].sort(),
    actions: [...data.actions].sort(), topics: [...(data.topics ?? [])].sort() };
  return { access, meta };
}

export function OpsAccess({ required, children }: { required: readonly string[]; children: ReactNode }) {
  const renew = useLiveSession();
  const [access, setAccess] = useState<Access | null>(null);
  const [attempt, setAttempt] = useState(0);
  const verify = useCallback(async (signal: AbortSignal) => {
    const next = await readAccess(AbortSignal.any([signal, AbortSignal.timeout(10_000)])).catch(() => null);
    signal.throwIfAborted();
    const key = next && JSON.stringify(next.access);
    const capabilities = new Set(next?.access.capabilities);
    const allowed = next && required.every(name => capabilities.has(name));
    setAccess(allowed ? next.access : null);
    renew(allowed && key
      ? { key, data: next.access, meta: next.meta } : null);
    return key;
  }, [required, renew]);
  return (
    <OpsSessionBoundary key={attempt} scopeKey={JSON.stringify(required)} verify={verify} subscribe={session.subscribe}>
      {access
        ? <AccessContext.Provider value={access}>{children}</AccessContext.Provider>
        : <OpsScreenFallback slot="ops-access" error="이 운영 화면을 조회할 권한이 없습니다." onRetry={() => setAttempt(n => n + 1)} />}
    </OpsSessionBoundary>
  );
}

export function useOpsAccess() {
  const access = useContext(AccessContext);
  // 세션 경계가 다시 열릴 때 이전 조회 캐시를 재사용하지 않는다.
  const scopeKey = useId();
  return { ...access, scopeKey };
}

export function useOpsActions(refresh: () => void) {
  const access = useContext(AccessContext);
  const lifetime = useRef<AbortSignal | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    lifetime.current = controller.signal;
    return () => controller.abort();
  }, []);
  const adapter = () => createOpsActionAdapter({
    request: async (path, init) => {
      // 다른 탭에서 다시 로그인한 뒤 이전 세션의 확인 창을 제출하지 않는다.
      const active = lifetime.current;
      if (!active) throw new Error("운영 화면을 다시 여세요.");
      const signal = AbortSignal.any([active, AbortSignal.timeout(10_000)]);
      const current = await readAccess(signal);
      signal.throwIfAborted();
      if (JSON.stringify(current?.access) !== JSON.stringify(access)) {
        session.invalidate();
        throw new Error("운영 권한을 다시 확인하세요.");
      }
      const response = await fetch("/api/v1/admin/ops" + path, { ...init, redirect: "error" });
      active.throwIfAborted();
      if (response.status === 401 || response.status === 403) session.invalidate();
      return response;
    },
  });
  const permitted = new Set(access.actions);
  const actions: OpsActionHandlers | undefined = permitted.size ? {
    run: intent => adapter().run(intent),
    checkStatus: id => adapter().checkStatus(id),
    onResult: ({ result }) => {
      if (!lifetime.current?.aborted && (result === "accepted" || result === "unchanged")) refresh();
    },
  } : undefined;
  function restrict<T extends { allowed_actions: OpsAllowedAction[] }>(item: T): T {
    return { ...item, allowed_actions: item.allowed_actions?.filter(a => permitted.has(a.action)) ?? [] };
  }
  return { actions, restrict };
}
