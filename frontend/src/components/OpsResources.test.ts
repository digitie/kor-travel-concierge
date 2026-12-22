// @vitest-environment jsdom
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";

import OpsResourcesPage from "@/app/(admin)/ops/resources/page";
import { session } from "@/lib/ops-read";

afterEach(() => vi.unstubAllGlobals());

it.each(["allowed", "denied", "expired"])("세션과 자원 권한을 확인하고 권한 회수 시 비운다 (%s)", async state => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  const request = vi.fn(async (url: string) => {
    if (url === "/api/auth/session") {
      return state === "expired" ? new Response(null, { status: 401 }) : Response.json({ revision: "r" });
    }
    if (url === "/api/v1/admin/ops/capabilities") {
      return Response.json({ data: { capabilities: state === "allowed" ? ["resources"] : ["logs"], actions: [] } });
    }
    return Response.json({
      data: { hosts: [], containers: [], db: null, concurrency: null, run_queue: null,
        valkey: { connected_clients: 1, used_memory: 0 } },
      meta: { request_id: "r", duration_ms: 1 },
    });
  });
  vi.stubGlobal("fetch", request);
  const host = document.createElement("div");
  const root = createRoot(host);
  try {
    await act(async () => root.render(createElement(OpsResourcesPage)));
    const paths = ["/api/auth/session"];
    if (state !== "expired") paths.push("/api/v1/admin/ops/capabilities");
    if (state === "allowed") {
      paths.push("/api/v1/admin/ops/resources");
      await vi.waitFor(async () => {
        await act(async () => { await new Promise(resolve => setTimeout(resolve, 5)); });
        expect(host.textContent).toContain("Valkey");
      });
    } else {
      expect(host.querySelector('[role="alert"]')).not.toBeNull();
    }
    expect(request.mock.calls.map(([url]) => url)).toEqual(paths);
    act(() => session.invalidate());
    expect(host.textContent).not.toContain("Valkey");
    expect(host.querySelector('[role="alert"]')).not.toBeNull();
  } finally {
    await act(async () => root.unmount());
  }
});
