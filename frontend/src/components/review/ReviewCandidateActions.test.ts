// @vitest-environment jsdom

import { act, createElement } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";

import { ReviewCandidateActions } from "./ReviewCandidateActions";

vi.mock("./ConfirmForm", () => ({
  ConfirmForm: ({ resolutionError }: { resolutionError: string | null }) => createElement("p", { role: "alert" }, resolutionError),
}));
vi.mock("./SearchResultsPanel", () => ({ SearchResultsPanel: () => null }));

type Model = Parameters<typeof ReviewCandidateActions>[0];
const reason = "검증 후보의 상태가 바뀌어 처리하지 않았습니다.";
const detail = { isFetching: false, isError: false, isRefetchError: false, data: null, error: null };
const base = {
  isTriage: true, candidateActionError: reason, selectedActionable: true, queueScope: "a", form: {}, query: "",
  selected: { id: 1, review_state: "needs_review", ai_place_name: "검증 후보" }, authoritativeRecoveryCandidate: null,
  recoveryDetailQuery: detail, reopenMutation: { isPending: false }, resolveMutation: { error: null },
  searchQuery: detail, opinionQuery: detail, categoriesQuery: { data: [] }, opinionHits: [], selectableHits: [],
};

afterEach(() => vi.unstubAllGlobals());

async function alerts(change: object) {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  const host = document.createElement("div");
  const root = createRoot(host);
  await act(async () => root.render(createElement(ReviewCandidateActions, { ...base, ...change } as unknown as Model)));
  const texts = [...host.querySelectorAll('[role="alert"]')].map((node) => node.textContent);
  await act(async () => root.unmount());
  return texts.filter((text) => text === reason);
}

it.each([
  ["저장 폼이 있을 때", {}],
  ["후보 상태가 바뀌어 복구 안내만 있을 때", { selected: { ...base.selected, review_state: "ignored" } }],
  ["최신 상태를 확인하지 못했을 때", { selectedActionable: false }],
])("처리 모드는 요청 전에 멈춘 이유를 한 번 알린다: %s", async (_, change) => {
  expect(await alerts(change)).toEqual([reason]);
});

it("목록/관리에서는 후보 목록이 알리므로 여기서 되풀이하지 않는다", async () => {
  for (const change of [{}, { selected: { ...base.selected, review_state: "ignored" } }, { selectedActionable: false }]) {
    expect(await alerts({ ...change, isTriage: false })).toEqual([]);
  }
});
