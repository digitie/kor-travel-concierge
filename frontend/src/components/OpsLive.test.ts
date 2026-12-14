// @vitest-environment jsdom

import { useOpsLive } from "@kor-travel/ui/ops";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";

import { session } from "@/lib/ops-read";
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
