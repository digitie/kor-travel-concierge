// @vitest-environment jsdom

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import OverviewPage from "@/app/(admin)/ops/overview/page";
import { accessKey, session } from "@/lib/ops-read";
import { OpsLiveProvider } from "./OpsLive";
import { OpsObservations } from "./OpsObservations";

const base = "/api/v1/admin/ops";
const activeRuns = base + "/dagster/runs?page_size=30&group=active";
const recentFailures = base + "/failures?page_size=5";
const signature = "test-failure";
const detail = base + "/failures/" + signature;
const action = base + "/actions";
const snapshot = (data: unknown) => Response.json({ data, meta: { request_id: "test", duration_ms: 1 } });

function setup() {
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  const client = new QueryClient();
  const server = {
    revision: "session-a",
    capabilities: ["failures", "logs"],
    actions: ["failure.ack"],
    item: {
      signature, state: "open", job_keys: ["test-job"], reason: "STEP_FAILURE",
      count_24h: 2, count_total: 2, sample_message: "로그 표본",
      ack: { by: "admin", at: "2026-12-10T01:00:00Z", memo: "이전 확인 메모" },
      first_seen_at: "2026-12-10T00:00:00Z", last_seen_at: "2026-12-10T01:00:00Z",
      allowed_actions: [{ action: "failure.ack", tier: 0 }, { action: "failure.mute", tier: 2 }],
    },
    authStatus: 200,
    accessStatus: 200,
    readStatus: 200,
    writeStatus: 200,
  };
  const fetcher = vi.fn(async (path: string, init?: RequestInit) => {
    if (path === "/api/auth/session") {
      if (server.authStatus !== 200) return new Response(null, { status: server.authStatus });
      return Response.json({ revision: server.revision });
    }
    if (path === base + "/capabilities") {
      if (server.accessStatus !== 200) return new Response(null, { status: server.accessStatus });
      return snapshot({ capabilities: server.capabilities, actions: server.actions });
    }
    if (path === activeRuns && server.readStatus !== 200) return new Response(null, { status: server.readStatus });
    if (path === activeRuns) return snapshot({ items: [{
      run_id: "active", job_key: "ktc:overview-run", status: "STARTED", started_at: null, duration_ms: null,
    }] });
    if (path === recentFailures) return snapshot({ items: [server.item] });
    if (path.startsWith(base + "/failures?")) {
      return Response.json({
        data: { items: [] },
        meta: { page: { next_cursor: path.includes("cursor=") ? null : "next+page" } },
      });
    }
    if (path === detail) return server.readStatus === 200 ? snapshot(server.item) : new Response(null, { status: server.readStatus });
    if (path === action && init?.method === "POST") {
      if (server.writeStatus !== 200) return new Response("원문", { status: server.writeStatus });
      return snapshot({ result: "unknown" });
    }
    if (path.startsWith(action + "/")) {
      server.item.state = "acked";
      server.item.allowed_actions = [];
      return snapshot({ result: "accepted" });
    }
    throw new Error("예상하지 않은 경로 " + path);
  });
  vi.stubGlobal("fetch", fetcher);
  const requests = (path: string) => fetcher.mock.calls.filter(([url]) => url === path);
  const button = (name: string) => [...host.querySelectorAll("button")].find(b => b.textContent === name);
  async function waitFor(text: string) {
    await vi.waitFor(async () => {
      await act(async () => { await new Promise(resolve => setTimeout(resolve, 5)); });
      expect(host.textContent).toContain(text);
    });
  }
  const render = (selected = signature) => act(async () => root.render(createElement(QueryClientProvider, { client },
    createElement(OpsObservations, { view: "failures", signature: selected, requestId: "", callId: "", runId: "" }))));
  const click = (name: string) => act(async () => button(name)!.click());
  return { host, root, client, server, requests, button, render, click, waitFor };
}

let ui: ReturnType<typeof setup>;
beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  ui = setup();
});
afterEach(async () => {
  await act(async () => ui.root.unmount());
  ui.client.clear();
  ui.host.remove();
  vi.unstubAllGlobals();
});

it.each([401, 403])("세션·권한 확인 실패(%s) 후 재시도하기 전에는 상세를 조회하지 않는다", async status => {
  if (status === 401) ui.server.authStatus = status;
  else ui.server.accessStatus = status;
  await ui.render();
  expect(ui.host.textContent).toContain("세션 또는 권한");
  expect(ui.requests(detail)).toHaveLength(0);
  if (status === 401) expect(ui.requests(base + "/capabilities")).toHaveLength(0);
  ui.server.authStatus = ui.server.accessStatus = 200;
  await ui.click("세션 다시 확인");
  await ui.waitFor(signature);
});

it("빈 실패 목록도 다음 커서를 따르고 필터와 쪽 크기를 바꾸면 처음부터 조회한다", async () => {
  await ui.render("");
  await ui.waitFor("쪽 크기");
  const list = base + "/failures?page_size=";
  expect(ui.requests(list + "25")).toHaveLength(1);
  await ui.click("다음");
  await ui.waitFor("쪽 크기");
  expect(ui.requests(list + "25&cursor=next%2Bpage")).toHaveLength(1);
  expect(ui.button("다음")?.disabled).toBe(true);

  await act(async () => ui.host.querySelector<HTMLElement>('[role="switch"]')!.click());
  await ui.waitFor("쪽 크기");
  expect(ui.requests(list + "25&include_canceled=true")).toHaveLength(1);
  await ui.click("다음");
  await ui.waitFor("쪽 크기");
  expect(ui.requests(list + "25&include_canceled=true&cursor=next%2Bpage")).toHaveLength(1);

  const size = ui.host.querySelector<HTMLSelectElement>("nav select")!;
  await act(async () => {
    size.value = "50";
    size.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await ui.waitFor("쪽 크기");
  expect(ui.requests(list + "50&include_canceled=true")).toHaveLength(1);
  expect(ui.button("처음")?.disabled).toBe(true);
});

it("조회 거절 시 요청하지 않고 다시 확인한 뒤에도 읽기 전용이면 동작을 감춘다", async () => {
  ui.server.capabilities = ["logs"];
  await ui.render();
  expect(ui.host.textContent).toContain("조회할 권한이 없습니다");
  expect(ui.requests(detail)).toHaveLength(0);
  ui.server.capabilities = ["failures"];
  ui.server.actions = [];
  await ui.click("다시 시도");
  await ui.waitFor(signature);
  expect(ui.button("확인 처리")).toBeUndefined();
  expect(ui.host.textContent).not.toContain("로그 표본");
  expect(ui.host.textContent).not.toContain("이전 확인 메모");
});

it("허용된 동작만 제출하고 같은 멱등 키로 결과를 확인한 뒤 상세를 다시 조회한다", async () => {
  await ui.render();
  await ui.waitFor("확인 처리");
  expect(ui.button("음소거")).toBeUndefined();
  expect(ui.host.textContent).toContain("로그 표본");
  await ui.click("확인 처리");
  const init = ui.requests(action)[0][1]!;
  const id = new Headers(init.headers).get("Idempotency-Key");
  expect(id).toBeTruthy();
  expect(JSON.parse(String(init.body))).toMatchObject({
    action: "failure.ack", target: { kind: "failure_signature", id: signature },
  });
  await ui.click("결과 확인");
  await ui.waitFor(signature);
  expect(ui.requests(action)).toHaveLength(1);
  expect(ui.requests(action + "/" + id)).toHaveLength(1);
  expect(ui.requests(detail)).toHaveLength(2);
  expect(ui.button("확인 처리")).toBeUndefined();
});

it("제출 직전 세션을 바꾸면 이전 동작을 보내지 않는다", async () => {
  await ui.render();
  await ui.waitFor("확인 처리");
  ui.server.revision = "session-b";
  await ui.click("확인 처리");
  expect(ui.requests(action)).toHaveLength(0);
  expect(ui.host.textContent).not.toContain(signature);
  expect(ui.button("세션 다시 확인")).toBeDefined();
});

it("같은 세션에서 권한이 줄어도 포커스 복귀 시 동작과 초안을 버린다", async () => {
  await ui.render();
  await ui.waitFor("확인 처리");
  ui.server.actions = [];
  await act(async () => { window.dispatchEvent(new Event("focus")); });
  await ui.waitFor(signature);
  expect(ui.requests(detail)).toHaveLength(2);
  expect(ui.host.querySelector("input")).toBeNull();
  expect(ui.button("확인 처리")).toBeUndefined();
});

it.each(["읽기", "쓰기"])("%s 403은 마지막 성공 화면을 닫고 세션을 다시 확인할 수 있다", async mode => {
  await ui.render();
  await ui.waitFor("확인 처리");
  if (mode === "쓰기") {
    ui.server.writeStatus = 403;
    await ui.click("확인 처리");
  } else {
    ui.server.readStatus = 403;
    await act(async () => { await ui.client.invalidateQueries({ queryKey: ["ops", "failures"] }); });
  }
  expect(ui.host.textContent).not.toContain(signature);
  expect(ui.host.textContent).not.toContain("원문");
  expect(ui.host.textContent).toContain("세션 또는 권한");
  ui.server.readStatus = 200;
  ui.server.actions = [];
  await ui.click("세션 다시 확인");
  await ui.waitFor(signature);
  expect(ui.button("확인 처리")).toBeUndefined();
});

it("동작 권한을 다시 확인하는 중에 로그아웃하면 늦은 응답이 제출로 이어지지 않는다", async () => {
  await ui.render();
  await ui.waitFor("확인 처리");
  const pending = Promise.withResolvers<Response>();
  vi.mocked(fetch).mockImplementationOnce(() => pending.promise);
  await ui.click("확인 처리");
  await act(async () => { window.dispatchEvent(new Event("concierge:logout")); });
  await act(async () => { pending.resolve(Response.json({ revision: ui.server.revision })); });
  expect(ui.requests(action)).toHaveLength(0);
  expect(ui.host.textContent).not.toContain(signature);
});

it("포커스 복귀에서 조회 권한이 사라지면 이전 상세를 다시 읽지 않는다", async () => {
  await ui.render();
  await ui.waitFor(signature);
  ui.server.capabilities = ["logs"];
  await act(async () => { window.dispatchEvent(new Event("focus")); });
  expect(ui.host.textContent).toContain("조회할 권한이 없습니다");
  expect(ui.host.textContent).not.toContain(signature);
  expect(ui.requests(detail)).toHaveLength(1);
});

it.each(["다른 탭 로그아웃", "권한 무효화", "실행 조회 403"])("운영 개요는 %s 즉시 두 목록을 숨기고 새 세션의 캐시를 분리한다", async reason => {
  ui.server.capabilities = ["dagster", "failures"];
  await act(async () => ui.root.render(createElement(QueryClientProvider, { client: ui.client },
    createElement(OverviewPage))));
  await ui.waitFor("overview-run");
  expect(ui.host.textContent).toContain("test-job");
  const keys = () => ui.client.getQueryCache().findAll({ type: "active" }).map(q => q.queryHash);
  const previous = keys();
  expect(previous).toHaveLength(2);
  await act(async () => {
    if (reason === "실행 조회 403") {
      ui.server.readStatus = 403;
      await ui.client.invalidateQueries({ queryKey: ["ops", "dagster"] });
      ui.server.readStatus = 200;
    } else if (reason === "다른 탭 로그아웃") {
      window.dispatchEvent(new StorageEvent("storage", { key: "concierge:logout" }));
    } else session.invalidate();
  });
  expect(ui.host.textContent).not.toContain("overview-run");
  expect(ui.host.textContent).not.toContain("test-job");
  expect(keys()).toHaveLength(0);
  ui.server.revision = "session-b";
  await ui.click("세션 다시 확인");
  await ui.waitFor("overview-run");
  expect(keys()).toHaveLength(2);
  expect(keys().some(key => previous.includes(key))).toBe(false);
});

it("운영 개요는 필요한 권한을 모두 확인한 뒤에만 실행과 실패를 조회한다", async () => {
  await act(async () => ui.root.render(createElement(QueryClientProvider, { client: ui.client },
    createElement(OverviewPage))));
  expect(ui.host.textContent).toContain("조회할 권한이 없습니다");
  expect(ui.requests(activeRuns)).toHaveLength(0);
  expect(ui.requests(recentFailures)).toHaveLength(0);
});

it("폐기한 세션에서 늦게 도착한 403은 복구된 화면과 새 캐시를 닫지 않는다", async () => {
  await ui.render();
  await ui.waitFor(signature);
  const old = ui.client.getQueryCache().findAll().map(query => query.queryHash);
  const pending = Promise.withResolvers<Response>();
  vi.mocked(fetch).mockImplementationOnce(() => pending.promise);
  let refetch!: Promise<void>;
  await act(async () => {
    refetch = ui.client.invalidateQueries({ queryKey: ["ops", "failures"] });
  });
  const signal = ui.requests(detail).at(-1)![1]?.signal;
  await act(async () => session.invalidate());
  expect(signal?.aborted).toBe(true);
  ui.server.revision = "session-b";
  ui.server.actions = [];
  await ui.click("세션 다시 확인");
  await ui.waitFor(signature);
  await act(async () => {
    pending.resolve(new Response(null, { status: 403 }));
    await refetch;
  });
  expect(ui.host.textContent).toContain(signature);
  expect(ui.button("확인 처리")).toBeUndefined();
  const active = ui.client.getQueryCache().findAll({ type: "active" });
  expect(active).toHaveLength(1);
  expect(old).not.toContain(active[0].queryHash);
});

it("실시간 티켓 403은 개요와 두 캐시를 닫고 재검증 뒤 새 연결만 허용한다", async () => {
  const ticket = Promise.withResolvers<Response>();
  const socket = vi.fn();
  vi.stubGlobal("WebSocket", class {
    constructor(...args: unknown[]) { socket(...args); }
    close() {}
  });
  const api = fetch;
  const issue = vi.fn().mockReturnValueOnce(ticket.promise)
    .mockImplementation(() => Response.json({ data: { ticket: "new-ticket" } }));
  vi.stubGlobal("fetch", async (path: string, init?: RequestInit) => {
    if (path === "/api/ops/live-ticket") return issue();
    if (path === base + "/capabilities") return Response.json({
      data: { capabilities: ["dagster", "failures", "live"], actions: [], topics: ["failure.signature"] },
      meta: { live_cursor: "42", ledger_id: "sample" },
    });
    return api(path, init);
  });
  await act(async () => ui.root.render(createElement(QueryClientProvider, { client: ui.client },
    createElement(OpsLiveProvider, {
      liveUrl: "wss://admin.invalid/live", children: createElement(OverviewPage),
    }))));
  await ui.waitFor("overview-run");
  const cache = () => ui.client.getQueryCache().findAll({ queryKey: ["ops"] });
  const previous = cache().map(q => q.queryHash);
  expect(previous).toHaveLength(2);
  expect(issue).toHaveBeenCalledTimes(1);
  await act(async () => ticket.resolve(new Response(null, { status: 403 })));
  await ui.waitFor("세션 다시 확인");
  expect(ui.host.textContent).not.toContain("overview-run");
  expect(ui.host.textContent).not.toContain("test-job");
  await vi.waitFor(() => expect(cache()).toHaveLength(0));
  expect(socket).not.toHaveBeenCalled();
  ui.server.revision = "session-b";
  await ui.click("세션 다시 확인");
  await ui.waitFor("overview-run");
  expect(cache()).toHaveLength(2);
  expect(cache().some(q => previous.includes(q.queryHash))).toBe(false);
  expect(issue).toHaveBeenCalledTimes(2);
  expect(socket).toHaveBeenCalledExactlyOnceWith("wss://admin.invalid/live", ["kt-ops-live.v1", "new-ticket"]);
});

it("권한 순서와 중복은 무시하고 세션 변경과 토픽 회수는 구분한다", () => {
  const access = { revision: "a", capabilities: ["logs", "live"], actions: [], topics: ["log.tail"] };
  const key = accessKey(access);
  expect(accessKey({ ...access, capabilities: ["live", "logs", "logs"] })).toBe(key);
  expect(accessKey({ ...access, revision: "b" })).not.toBe(key);
  expect(accessKey({ ...access, topics: [] })).not.toBe(key);
});
