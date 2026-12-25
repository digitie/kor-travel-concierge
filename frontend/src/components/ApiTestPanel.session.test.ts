// @vitest-environment jsdom

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";

import { ADMIN_IDENTITY_KEY } from "@/lib/admin-identity";
import { ApiTestPanel } from "./ApiTestPanel";

afterEach(() => vi.unstubAllGlobals());

it("수동 조회 결과와 지연 응답은 같은 역할의 다음 계정에 남지 않는다", async () => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  vi.stubGlobal("matchMedia", () => ({ matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn() }));
  let finish!: (response: Response) => void;
  const pending = new Promise<Response>(resolve => { finish = resolve; });
  const probe = vi.fn().mockResolvedValueOnce(Response.json({ message: "첫 응답" })).mockReturnValueOnce(pending);
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url.endsWith("/admin/me")) return Response.json({ actor: "second", roles: ["viewer"] });
    if (url.endsWith("/themes")) return probe();
    return Response.json({ items: [], next_cursor: null });
  }));
  const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity, retry: false } } });
  client.setQueryData(ADMIN_IDENTITY_KEY, { actor: "first", roles: ["viewer"] });
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  const run = () => [...host.querySelectorAll("button")].find(button => button.textContent === "실행");
  try {
    await act(async () => root.render(createElement(QueryClientProvider, { client }, createElement(ApiTestPanel))));
    expect(probe).not.toHaveBeenCalled();
    await act(async () => run()!.click());
    expect(host.textContent).toContain("첫 응답");
    await act(async () => run()!.click());
    expect(run()?.getAttribute("aria-disabled")).toBe("true");
    await act(async () => {
      window.dispatchEvent(new Event("focus"));
      await new Promise(resolve => setTimeout(resolve, 0));
    });
    await vi.waitFor(() => expect(run()?.disabled).toBe(false));
    expect(client.getQueryData(ADMIN_IDENTITY_KEY)).toMatchObject({ actor: "second" });
    await act(async () => finish(Response.json({ message: "이전 계정 지연 응답" })));
    expect(host.textContent).not.toContain("첫 응답");
    expect(host.textContent).not.toContain("이전 계정 지연 응답");
    expect(probe).toHaveBeenCalledTimes(2);
  } finally {
    await act(async () => root.unmount());
    host.remove();
    client.clear();
  }
});
