// @vitest-environment jsdom

import { useOpsLive } from "@kor-travel/ui/ops";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";

import { session } from "@/lib/ops-read";
import { OpsAccess } from "./OpsAccess";
import { OpsLiveProvider, useLogConnection } from "./OpsLive";

vi.mock("@kor-travel/ui/ops", async importOriginal => ({
  ...await importOriginal<typeof import("@kor-travel/ui/ops")>(),
  useOpsLive: vi.fn(() => ({ state: "idle", lastEventAt: null })),
}));

function LogStatus() {
  const connection = useLogConnection();
  if (!connection) return "중단";
  const row = { source: "system", level: "INFO", at: "2026-12-14T00:00:00Z", message: "test", log_id: "1" } as const;
  return [row, { ...row, log_id: "2", run_id: "run-1" }, { ...row, log_id: "3", run_id: null }]
    .filter(item => connection.accept?.(item) !== false).map(item => item.log_id).join(",");
}

it.each([true, false])("허용한 토픽만 구독하고 시스템 로그에서 실행 행을 제외하며 세션 무효화 시 연결을 닫는다 (로그 %s)", async logs => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  const client = new QueryClient();
  const host = document.createElement("div");
  const root = createRoot(host);
  const options = () => vi.mocked(useOpsLive).mock.calls.at(-1)![0];
  vi.stubGlobal("fetch", async () => Response.json({
    data: {
      capabilities: ["live", "failures", ...(logs ? ["logs"] : [])],
      topics: ["failure.signature", "log.tail"],
    },
    meta: { live_cursor: "1", ledger_id: "test" },
  }));
  try {
    await act(async () => root.render(createElement(QueryClientProvider, { client }, createElement(OpsLiveProvider, {
      liveUrl: "wss://example.invalid/live", children: createElement(LogStatus),
    }))));
    await vi.waitFor(async () => {
      await act(async () => { await new Promise(resolve => setTimeout(resolve, 5)); });
      expect(options().enabled).toBe(true);
    });
    expect(options().subs.map(sub => sub.topic)).toEqual(["failure.signature"]);
    expect(host.textContent).toBe(logs ? "1,3" : "중단");
    await act(async () => session.invalidate());
    expect(options().enabled).toBe(false);
    expect(host.textContent).toBe("중단");
  } finally {
    await act(async () => root.unmount());
    client.clear();
    vi.unstubAllGlobals();
  }
});

it("거절·로그아웃 뒤 검증된 새 권한과 위치로만 복귀하고 이전 원장 응답은 무시한다", async () => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  const client = new QueryClient();
  const host = document.createElement("div");
  const root = createRoot(host);
  const options = () => vi.mocked(useOpsLive).mock.calls.at(-1)![0];
  const verify = (text: string) => act(async () => {
    const button = [...host.querySelectorAll("button")].find(b => b.textContent === text);
    expect(button).toBeDefined();
    button!.click();
  });
  let logs = true;
  let failures = true;
  let cursor = "1";
  let pending = false;
  let release!: () => void;
  let resetSignal: AbortSignal | undefined;
  const resume = vi.fn();
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
    if (url === "/api/auth/session") return Response.json({ revision: "same" });
    if (url !== "/api/v1/admin/ops/capabilities") throw new Error("예상하지 않은 요청");
    const response = Response.json({
      data: {
        capabilities: ["live", ...(failures ? ["failures"] : []), ...(logs ? ["logs"] : [])],
        actions: [], topics: ["failure.signature", "log.tail"],
      },
      meta: { live_cursor: cursor, ledger_id: "L" + cursor },
    });
    if (pending) {
      resetSignal = init?.signal ?? undefined;
      await new Promise<void>(resolve => { release = resolve; });
    }
    return response;
  });
  const connected = async () => vi.waitFor(async () => {
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 5)); });
    expect(options().enabled).toBe(true);
    expect(options().subs).toEqual([{ name: "failures", topic: "failure.signature", since: cursor, ledgerId: "L" + cursor }]);
  });
  try {
    await act(async () => root.render(createElement(QueryClientProvider, { client }, createElement(OpsLiveProvider, {
      liveUrl: "wss://example.invalid/live",
      children: createElement(OpsAccess, { required: ["failures"], children: createElement(LogStatus) }),
    }))));
    await connected();
    expect(host.textContent).toBe("1,3");
    pending = true;
    await act(async () => options().onReset("failures", "ledger_changed", resume));
    pending = false;
    await act(async () => options().onDenied?.());
    expect(options().enabled).toBe(false);
    failures = false;
    await verify("세션 다시 확인");
    expect(host.textContent).toContain("조회할 권한이 없습니다");
    expect(options().enabled).toBe(false);
    failures = true;
    logs = false;
    cursor = "25";
    await verify("다시 시도");
    await connected();
    expect(host.textContent).toBe("중단");
    await act(async () => release());
    expect(resetSignal?.aborted).toBe(true);
    expect(resume).not.toHaveBeenCalled();
    await act(async () => session.invalidate());
    expect(options().enabled).toBe(false);
    logs = true;
    cursor = "40";
    await verify("세션 다시 확인");
    await connected();
    expect(host.textContent).toBe("1,3");
  } finally {
    await act(async () => root.unmount());
    client.clear();
    vi.unstubAllGlobals();
  }
});
