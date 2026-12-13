// @vitest-environment jsdom

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, createElement, type AnchorHTMLAttributes } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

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

async function render(runId: string) {
  await act(async () => root.render(createElement(QueryClientProvider, { client }, createElement(OpsDagster, { runId }))));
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
