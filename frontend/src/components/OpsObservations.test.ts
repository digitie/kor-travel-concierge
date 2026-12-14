// @vitest-environment jsdom

import userEvent from "@testing-library/user-event";
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";

import { OpsObservations } from "./OpsObservations";

it("개별 호출 첫 조회 실패는 오류만 표시하고 재시도 성공 후에만 빈 결과를 표시한다", async () => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  let attempts = 0;
  vi.stubGlobal("fetch", async (path: string) => {
    if (path === "/api/auth/session") return Response.json({ revision: "admin-1" });
    const endpoint = path.split("?")[0];
    if (endpoint === "/api/v1/admin/ops/calls/outbound/records" && ++attempts === 1) {
      return new Response("내부 오류 원문", { status: 503 });
    }
    const data = endpoint.endsWith("/outbound") ? { targets: [], window_from: "2026-12-12T00:00:00Z", window_to: "2026-12-13T00:00:00Z" } : { items: [] };
    return Response.json({ data, meta: {} });
  });
  try {
    await act(async () => root.render(createElement(OpsObservations, {
      view: "calls", requestId: "", callId: "", runId: "", signature: "",
    })));
    const tab = [...host.querySelectorAll<HTMLElement>('[role="tab"]')]
      .find(node => node.textContent === "아웃바운드 호출");
    expect(tab).toBeDefined();
    await act(async () => userEvent.click(tab!));
    const alert = host.querySelector('[data-slot="ops-list-error"]');
    expect(alert?.textContent).toContain("호출 목록을 불러오지 못했습니다.");
    expect(host.textContent).not.toContain("내부 오류 원문");
    expect(host.textContent).not.toContain("조건에 맞는 호출이 없습니다.");
    await act(async () => alert!.querySelector("button")!.click());
    expect(attempts).toBe(2);
    expect(host.querySelector('[data-slot="ops-list-error"]')).toBeNull();
    expect(host.textContent).toContain("조건에 맞는 호출이 없습니다.");
  } finally {
    await act(async () => root.unmount());
    host.remove();
    vi.unstubAllGlobals();
  }
});
