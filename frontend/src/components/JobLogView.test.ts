// @vitest-environment jsdom
import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";

import { JobLogView } from "@/components/JobLogView";

afterEach(() => vi.unstubAllGlobals());

function render(status: Parameters<typeof JobLogView>[0]["status"]) {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  const container = document.createElement("div");
  const root = createRoot(container);
  act(() => root.render(createElement(JobLogView, { status })));
  return { container, unmount: () => act(() => root.unmount()) };
}

const base = {
  job_id: "7", state: "done", current_message: null, last_error: null,
  status_logs: [
    { timestamp: "2026-12-17T03:04:05+00:00", level: "success", message: "끝", progress: 1 },
    { timestamp: "해석 불가", level: "info", message: "옛 기록", progress: null },
  ],
};

it("완료 결과의 쿼터 보류를 요약과 같은 배지로 보인다", () => {
  const { container, unmount } = render({ ...base, result: { quota_deferred: true } });
  const badge = container.querySelector('[data-slot="ops-status-badge"]');
  expect(badge?.textContent).toBe("쿼터 보류");
  expect(badge?.getAttribute("data-tone")).toBe("warning");
  unmount();
});

it("결과가 없으면 성공, 로그 시각은 KST 시각만이고 해석할 수 없으면 원문이다", () => {
  const { container, unmount } = render(base);
  expect(container.querySelector('[data-slot="ops-status-badge"]')?.textContent).toBe("성공");
  // 단계 로그는 공용 OpsStaticLog 줄 목록이다(시각·수준 라벨·메시지).
  const log = container.querySelector('[data-testid="job-status-log"]');
  expect(log?.textContent).toContain("12:04:05 [성공] 끝");
  expect(log?.textContent).toContain("해석 불가 [정보] 옛 기록");
  unmount();
});

it("오류 상세와 보고서 복사에서 토큰을 가리고 보고서에는 원래 로그 시각을 보존한다", async () => {
  const writeText = vi.fn().mockResolvedValue(undefined);
  vi.stubGlobal("navigator", { clipboard: { writeText } });
  const { container, unmount } = render({
    ...base, current_message: "진행 token=fixture-current", last_error: "오류 token=fixture-error",
    status_logs: [{ ...base.status_logs[0]!, message: "token=fixture-line" }],
  });
  try {
    expect(container.textContent).not.toContain("fixture-");
    expect(container.textContent).toContain("오류 token=[REDACTED]");
    const copy = Array.from(container.querySelectorAll("button")).find(b => b.textContent === "작업 보고 복사");
    await act(async () => { copy!.click(); });
    expect(writeText).toHaveBeenCalledOnce();
    const text = writeText.mock.calls[0]?.[0];
    expect(text).not.toContain("fixture-");
    expect(text).toContain("2026-12-17T03:04:05+00:00 [success] token=[REDACTED]");
  } finally {
    unmount();
  }
});
