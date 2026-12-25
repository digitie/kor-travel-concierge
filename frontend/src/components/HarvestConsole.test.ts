// @vitest-environment jsdom

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import userEvent from "@testing-library/user-event";
import { act, createElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { HarvestConsole } from "./HarvestConsole";

let root: Root;
let host: HTMLDivElement;
let finish: (response: Response) => void;
const posts: string[] = [];

beforeEach(async () => {
  posts.length = 0;
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  vi.stubGlobal("fetch", (path: string, init: RequestInit = {}) => {
    if (init.method !== "POST") return Promise.resolve(Response.json([]));
    posts.push(String(init.body));
    return new Promise<Response>((resolve) => { finish = resolve; });
  });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  await act(async () => root.render(createElement(QueryClientProvider, { client }, createElement(HarvestConsole))));
});

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  vi.unstubAllGlobals();
});

const settle = () => act(async () => { await new Promise((resolve) => setTimeout(resolve, 20)); });
const button = () => host.querySelector<HTMLButtonElement>('button[type="submit"]')!;

async function fill() {
  const input = host.querySelector<HTMLInputElement>('input[name="targetValue"]')!;
  await act(async () => { await userEvent.type(input, "제주 여행"); });
  return input;
}

it("보내는 중에 Enter, 클릭, 폼 제출을 다시 해도 한 번만 보낸다", async () => {
  const input = await fill();
  // 화면이 다시 그려지기 전의 연타도 막는다.
  await act(async () => {
    host.querySelector("form")!.requestSubmit();
    host.querySelector("form")!.requestSubmit();
  });
  await settle();
  expect(posts).toHaveLength(1);

  await act(async () => { await userEvent.type(input, "{Enter}"); });
  await act(async () => { await userEvent.click(button()); });
  await act(async () => { host.querySelector("form")!.requestSubmit(); });
  await settle();
  expect(posts).toHaveLength(1);
});

it("보내는 중에도 단추의 초점이 남고, 실패한 뒤에는 다시 보낼 수 있다", async () => {
  await fill();
  await act(async () => { await userEvent.click(button()); });
  await settle();
  expect(posts).toHaveLength(1);
  expect(button().disabled).toBe(false);
  expect(button().getAttribute("aria-disabled")).toBe("true");
  expect(button().getAttribute("aria-busy")).toBe("true");
  expect(document.activeElement).toBe(button());

  await act(async () => { finish(Response.json({ detail: "잠시 뒤 다시" }, { status: 503 })); });
  await settle();
  expect(button().getAttribute("aria-disabled")).toBeNull();
  await act(async () => { await userEvent.click(button()); });
  await settle();
  expect(posts).toHaveLength(2);
});
