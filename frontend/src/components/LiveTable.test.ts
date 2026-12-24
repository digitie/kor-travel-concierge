// @vitest-environment jsdom
// SPDX-License-Identifier: GPL-3.0-or-later
// 목록을 새로 읽을 때 표의 칸이 다시 만들어지면 그 안에서 연 확인 창이 닫힌다.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, createElement, type ComponentType } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import JobDetailPage from "@/app/(admin)/jobs/[jobId]/page";
import { CollectWorkspace } from "@/components/CollectWorkspace";
import { JobsDashboard } from "@/components/JobsDashboard";
import { ADMIN_IDENTITY_KEY } from "@/lib/admin-identity";
import { RUN_QUEUE_QUERY_KEY } from "@/lib/api";
import { JOB_HISTORY_STATE_ALL, JOB_HISTORY_TYPE_ALL } from "@/lib/jobs-history";

vi.mock("next/navigation", () => ({
  useParams: () => ({ jobId: "7" }),
  usePathname: () => "/jobs",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
}));

const run = (state: string, label: string) => ({
  job_id: "7", job_type: "harvest", source: "web", target_type: "query", target_id: null, target_label: label,
  state, progress: 0.1, current_message: null, status_logs: [], retry_count: 0, last_error: null,
  restart_of_run_id: null, attention: null, result: null, created_at: "2026-12-23T00:00:00Z", started_at: null, finished_at: null,
});
const queue = (label: string) => ({
  items: [run("running", label)], open_attention_count: 0, running_count: 1, pending_count: 0, has_more: false, user_job_types: [],
});
const target = (label: string) => ({
  id: 3, target_type: "query", source_value: "제주 카페", display_name: null, target_label: "제주 카페",
  is_active: true, scan_interval_minutes: 60, max_runs: 5, max_videos: null, default_category_code: null,
  default_category_label: label, run_count: 1, next_crawl_at: null, last_crawled_at: null, last_scan_at: null,
  last_seen_video_published_at: null, scan_failure_count: 0, last_scan_error: null, created_at: "2026-12-23T00:00:00Z",
});

const video = (title: string) => ({
  video_id: "v1", title, url: "https://example.com/v1", poi_auto: 0, poi_needs_review: 0, poi_resolved: 0, poi_total: 0,
});

let client: QueryClient;
let host: HTMLElement;
let root: Root;

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  vi.stubGlobal("fetch", vi.fn(() => new Promise(() => undefined)));
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData(ADMIN_IDENTITY_KEY, { actor: "admin", roles: ["viewer", "operator", "admin"] });
  host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  client.clear();
  vi.unstubAllGlobals();
});

const show = (Screen: ComponentType) =>
  act(async () => root.render(createElement(QueryClientProvider, { client }, createElement(Screen))));
const button = (name: string) =>
  [...host.querySelectorAll("button")].find((node) => (node.getAttribute("aria-label") ?? node.textContent) === name)!;
const reread = (key: readonly unknown[], data: unknown) =>
  act(async () => {
    client.setQueryData(key, data);
    await new Promise((done) => setTimeout(done, 20));
  });
const dialog = () => document.querySelector("[role=alertdialog]");

test.each([
  ["작업 목록의 중지", JobsDashboard, "중지", RUN_QUEUE_QUERY_KEY, queue("처음 값"), queue("새로 읽은 값")],
  ["최근 1회성 수집의 삭제", CollectWorkspace, "삭제", ["runs", "one-time-harvest"], [run("done", "처음 값")], [run("done", "새로 읽은 값")]],
  ["반복 작업의 삭제", CollectWorkspace, "제주 카페 반복 삭제", ["source-targets"], [target("처음 값")], [target("새로 읽은 값")]],
  ["작업 상세의 재실행", JobDetailPage, "재실행", ["run-video-stats", "7"], [video("처음 값")], [video("새로 읽은 값")]],
] as const)("%s 확인 창은 목록을 새로 읽어도 닫히지 않는다", async (_, Screen, name, key, before, after) => {
  client.setQueryData(["run", "7"], run("done", "작업"));
  client.setQueryData(key, before);
  await show(Screen);
  await act(async () => button(name).click());
  const opened = dialog();
  expect(opened).not.toBeNull();
  await reread(key, after);
  expect(host.textContent).toContain("새로 읽은 값");
  expect(dialog()).toBe(opened);
});

test.each([
  ["작업 목록", JobsDashboard, RUN_QUEUE_QUERY_KEY, queue("처음 값"), queue("새로 읽은 값")],
  ["반복 작업", CollectWorkspace, ["source-targets"], [target("처음 값")], [target("새로 읽은 값")]],
] as const)("%s의 머리글 도움말은 목록을 새로 읽어도 닫히지 않는다", async (_, Screen, key, before, after) => {
  client.setQueryData(key, before);
  await show(Screen);
  const help = host.querySelector<HTMLButtonElement>("th button[aria-label=도움말]")!;
  await act(async () => help.click());
  expect(help.getAttribute("aria-expanded")).toBe("true");
  await reread(key, after);
  expect(host.textContent).toContain("새로 읽은 값");
  expect(help.isConnected && help.getAttribute("aria-expanded")).toBe("true");
});

test("중지를 요청한 작업이 끝나면 요청했다는 안내를 지운다", async () => {
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) =>
    String(input).endsWith("/stop") ? Response.json({ job_id: "7", state: "running" }) : new Promise<Response>(() => undefined)));
  const history = (state: string) => ({
    pages: [{ items: [run(state, "작업")], total: 1, has_more: false, next_cursor: null }], pageParams: [null],
  });
  const historyKey = ["runs", "jobs", false, JOB_HISTORY_STATE_ALL, JOB_HISTORY_TYPE_ALL];
  client.setQueryData(historyKey, history("running"));
  client.setQueryData(RUN_QUEUE_QUERY_KEY, queue("작업"));
  await show(JobsDashboard);
  await act(async () => button("중지").click());
  await act(async () => [...dialog()!.querySelectorAll("button")].find((node) => node.textContent === "중지")!.click());
  await vi.waitFor(() => expect(host.textContent).toContain("중지를 요청했습니다."));
  await reread(historyKey, history("cancelled"));
  expect(host.textContent).not.toContain("중지를 요청했습니다.");
});
