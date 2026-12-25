// @vitest-environment jsdom

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, createElement, type AnchorHTMLAttributes } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { OpsAccess } from "./OpsAccess";
import { OpsDagster } from "./OpsDagster";

vi.mock("next/link", () => ({
  default: (props: AnchorHTMLAttributes<HTMLAnchorElement>) => createElement("a", props),
}));

const id = "6cdef1b5-8104-486c-9556-b6621c404ffd";
const run = {
  run_id: id, job_key: "ktc.dagster.definitions:concierge_batch", status: "SUCCESS",
  tags: { "concierge/crawl_run_id": "15" }, max_runtime_ms: 600000,
  started_at: null, ended_at: null, elapsed_ms: null, trigger: null,
};
let client: QueryClient;
let host: HTMLDivElement;
let root: Root;
let result: number;

function response(path: string) {
  if (path.endsWith("/auth/session")) return Response.json({ revision: "session" });
  if (path.endsWith("/capabilities")) return Response.json({ data: { capabilities: ["dagster", "logs"], actions: [] } });
  const data = path.endsWith("/catalog") ? { locations: [{
    name: "ktc.dagster.definitions", jobs: [], load_status: "LOADED",
    asset_count: 0, sensor_count: 0, schedule_count: 0,
  }] } : path.endsWith(id) ? {
    run, steps: [], allowed_actions: [], failure: null, signature: null, stall: null,
  } : { items: path.includes("group=finished") ? [run] : [] };
  if (path.endsWith(id) && result !== 200) return new Response(null, { status: result });
  return Response.json({ data, meta: { request_id: "test", duration_ms: 1 } }, {
    headers: { Link: '<https://example.invalid/runs/' + id + '>; rel="alternate"' },
  });
}

async function render(runId: string, schedulesOnly = false) {
  await act(async () => root.render(createElement(QueryClientProvider, { client }, createElement(OpsAccess, {
    required: ["dagster"], children: createElement(OpsDagster, { runId, schedulesOnly }),
  }))));
  await act(async () => { await new Promise(resolve => setTimeout(resolve, 20)); });
}

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.stubGlobal("fetch", vi.fn(async (path: string) => response(path)));
  host = document.createElement("div");
  root = createRoot(host, { onCaughtError: (error) => { if (!(error instanceof Error && error.message.startsWith("관리자 권한"))) throw error; } });
  client = new QueryClient();
  result = 200;
});
afterEach(async () => {
  await act(async () => root.unmount());
  client.clear();
  vi.unstubAllGlobals();
});

describe("공용 Dagster 화면", () => {
  it("진행 중과 최근 종료를 별도로 요청하고 공용 상세로 연결한다", async () => {
    await render("");
    const paths = vi.mocked(fetch).mock.calls.map(([path]) => path);
    expect(paths).toContain("/api/v1/admin/ops/dagster/runs?page_size=30&group=active");
    expect(paths).toContain("/api/v1/admin/ops/dagster/runs?page_size=30&group=finished");
    expect(host.querySelector('a[href="/ops?view=dagster&run=' + id + '"]')).not.toBeNull();
  });
  it("종료 목록의 커서만 인코딩하고 마지막 쪽에서 첫 페이지로 돌아간다", async () => {
    vi.mocked(fetch).mockImplementation(async path => {
      const url = String(path);
      if (!url.endsWith("group=finished")) return response(url);
      const body = await response(url).json();
      return Response.json({ ...body, meta: { ...body.meta, page: { next_cursor: "a+b/c" } } });
    });
    await render("");
    const finished = host.querySelector('section[aria-label="최근 종료"]')!;
    const pager = () => finished.querySelector('nav[data-slot="pager"]')!;
    expect(host.querySelector('section[aria-label="진행 중·대기"] nav')).toBeNull();
    expect(pager()?.textContent).toBe("다음 페이지");
    async function move() {
      await act(async () => { pager().querySelector("button")!.click(); });
      await act(async () => { await new Promise(resolve => setTimeout(resolve, 20)); });
    }
    await move();
    expect(vi.mocked(fetch).mock.calls.map(([path]) => path)).toContain(
      "/api/v1/admin/ops/dagster/runs?page_size=30&group=finished&cursor=a%2Bb%2Fc",
    );
    expect(pager().textContent).toBe("첫 페이지");
    await move();
    expect(pager().textContent).toBe("다음 페이지");
  });
  it("로그 권한이 없으면 실행 요약만 표시하고 예외 원문·이벤트·로그 링크를 숨긴다", async () => {
    vi.mocked(fetch).mockImplementation(async path => {
      const url = String(path);
      if (url.endsWith("/capabilities")) return Response.json({ data: { capabilities: ["dagster"], actions: [] } });
      if (!url.endsWith(id)) return response(url);
      const body = await response(url).json();
      body.data.failure = { reason: "STEP_FAILURE", chain: [
        { level: "exception", error_class: "ValueError", message: "예외 원문" },
      ] };
      return Response.json(body, { headers: response(url).headers });
    });
    await render(id);
    expect(host.textContent).toContain(id);
    expect(host.textContent).not.toContain("예외 원문");
    expect(host.textContent).not.toContain("Dagster 실행 로그");
    expect(vi.mocked(fetch).mock.calls.some(([path]) => String(path).includes("/events"))).toBe(false);
  });

  it("실행·스케줄·센서에서 세션과 대상 양쪽이 허용한 동작만 제공한다", async () => {
    vi.mocked(fetch).mockImplementation(async path => {
      const url = String(path);
      if (url.endsWith("/capabilities")) return Response.json({ data: {
        capabilities: ["dagster"], actions: ["run.reexecute", "schedule.start", "sensor.stop"],
      } });
      if (url.endsWith("/schedules")) return Response.json({
        data: { items: ["schedule", "sensor"].map(kind => ({
          kind, name: kind + "-test", repository: "repo", code_location: "ktc", flags: {}, holds: [],
          status: kind === "schedule" ? "STOPPED" : "RUNNING",
          allowed_actions: [{ action: kind === "schedule" ? "schedule.start" : "sensor.stop", tier: 1 }],
        })) },
        meta: { request_id: "test", duration_ms: 1 },
      });
      if (!url.endsWith(id)) return response(url);
      const body = await response(url).json();
      body.data.allowed_actions = [{ action: "run.reexecute", tier: 1 }, { action: "run.cancel", tier: 2 }];
      return Response.json(body);
    });
    const buttons = () => [...host.querySelectorAll("button")].map(b => b.textContent);
    await render(id);
    expect(buttons()).toContain("재실행");
    expect(buttons()).not.toContain("실행 취소");
    await render("", true);
    expect(buttons()).toContain("스케줄 켜기");
    expect(buttons()).toContain("센서 끄기");
  });

  it.each([["", "/catalog", false], [id, id, false], ["", "/schedules", true]] as const)("읽지 못하면 요청 번호와 복사 단추를 보인다 %s%s", async (runId, failing, schedulesOnly) => {
    vi.mocked(fetch).mockImplementation(async path => String(path).endsWith(failing)
      ? Response.json({ detail: "x" }, { status: 503, headers: { "X-Request-ID": "req-dagster-1" } })
      : response(String(path)));
    await render(runId, schedulesOnly);
    const alert = [...host.querySelectorAll('[role="alert"]')].find(node => node.textContent!.includes("Dagster 상태를 확인하지 못했습니다."))!;
    expect(alert.querySelector("code")?.textContent).toBe("req-dagster-1");
    expect(alert.querySelector('button[aria-label="요청 번호 복사"]')).not.toBeNull();
    expect(alert.textContent).not.toContain("(요청 번호");
  });
  it.each([401, 403, 404, 503])("상세 연결과 재조회 후 노출 범위를 지킨다 %s", async status => {
    await render(id);
    expect(host.querySelector('a[href="/jobs/15"]')).not.toBeNull();
    expect(host.querySelector('a[href="https://example.invalid/runs/' + id + '"]')).not.toBeNull();
    expect(host.textContent).toContain("시간 상한: 600초");
    result = status;
    await act(async () => { host.querySelector("button")!.click(); });
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 20)); });
    if (status === 503) {
      expect(host.textContent).toContain("마지막 정상 조회");
      expect(host.textContent).toContain(id);
    } else {
      expect(host.textContent).toContain("관리자 권한");
      expect(host.textContent).not.toContain(id);
      expect(host.querySelector('a[href="/jobs/15"]')).toBeNull();
    }
    result = 200;
    await act(async () => { host.querySelector("button")!.click(); });
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 20)); });
    expect(host.textContent).toContain(id);
    expect(host.textContent).not.toContain("마지막 정상 조회");
  });
});
