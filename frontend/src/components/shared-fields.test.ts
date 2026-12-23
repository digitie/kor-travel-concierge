// @vitest-environment jsdom

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import userEvent from "@testing-library/user-event";
import { act, createElement, type ComponentType } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";

import { HarvestConsole } from "./HarvestConsole";
import { SettingsPanel } from "./SettingsPanel";

let unmount: () => void;

async function render(Component: ComponentType, coarse = false) {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.stubGlobal("ResizeObserver", class {
    observe = vi.fn();
    unobserve = vi.fn();
    disconnect = vi.fn();
  });
  vi.stubGlobal("matchMedia", () => ({
    matches: coarse, addEventListener: vi.fn(), removeEventListener: vi.fn(),
  }));
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url.endsWith("/api/v1/settings")) return Response.json({
      gemini_engine_version: "demo", gemini_engine_options: ["demo"],
      gemini_engine_default: "demo", ai_preprompt: "a".repeat(4001),
    });
    if (url.endsWith("/api/v1/settings/provider-keys")) return Response.json({ writable: true, provider_keys: [] });
    if (url.endsWith("/api/v1/admin/public-api-keys")) return Response.json([]);
    return Response.json({
      model: "default", can_edit: false,
      models: [{ id: "default", label: "기존 엔진", available: true }],
    });
  }));
  const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } });
  client.setQueryData(["categories"], []);
  if (Component === SettingsPanel) client.setQueryData(["admin-identity"], { actor: "viewer", roles: ["viewer"] });
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  unmount = () => {
    root.unmount();
    host.remove();
    client.clear();
  };
  await act(async () => root.render(createElement(QueryClientProvider, { client }, createElement(Component))));
}

afterEach(async () => {
  await act(async () => unmount());
  vi.unstubAllGlobals();
});

function description(control: Element) {
  const id = control.getAttribute("aria-describedby");
  expect(id).toBeTruthy();
  return document.getElementById(id!)?.textContent;
}

it("수집 대상의 감지 안내와 제출 오류를 현재 입력에 연결한다", async () => {
  await render(HarvestConsole);
  const target = document.getElementById("harvest-target")!;
  expect(target.hasAttribute("aria-describedby")).toBe(false);
  await act(async () => {
    document.querySelector("form")!.dispatchEvent(new Event("submit", { bubbles: true, cancelable: true }));
  });
  expect(description(target)).toContain("수집 대상을 입력하세요.");
  const user = userEvent.setup();
  await act(async () => { await user.type(target, "서울"); });
  expect(description(target)).toContain("자동 인식");
  expect(document.querySelector('label[for="harvest-target-type"]')?.textContent).toBe("대상 유형");
});

it.each([false, true])("엔진 선택과 사전 프롬프트 안내를 유지한다 (터치 %s)", async coarse => {
  await render(SettingsPanel, coarse);
  await vi.waitFor(async () => {
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 0)); });
    expect(document.getElementById("ai-engine-select")).not.toBeNull();
  });
  const engine = document.getElementById("ai-engine-select")!;
  expect(engine.tagName).toBe(coarse ? "SELECT" : "BUTTON");
  expect(description(engine)).toContain("기본값: demo");
  const prompt = document.getElementById("settings-preprompt")!;
  expect(prompt.getAttribute("aria-invalid")).toBe("true");
  expect(description(prompt)).toContain((4001).toLocaleString());
});
