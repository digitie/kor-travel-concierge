import { expect, it } from "vitest";

import { currentOpsPage, opsGroups } from "./ops-menu";

const groups = opsGroups(["dagster", "failures", "resources", "calls", "logs"]);

it("로그·지표와 두 원천이 필요한 개요는 해당 권한을 확인해야 표시한다", () => {
  const viewer = opsGroups(["dagster", "calls", "overview"]);
  expect(viewer.flatMap(g => g.items.map(item => item.id))).toEqual(["ops-dagster", "ops-schedules", "ops-calls"]);
  expect(currentOpsPage("/ops?view=timeline", viewer).id).toBeNull();
  expect(currentOpsPage("/ops/resources", viewer).id).toBeNull();
});

it("수집 일정은 서버가 제공할 때만 스케줄 다음에 보이고 상세에서도 같은 메뉴를 가리킨다", () => {
  const shown = opsGroups(["dagster", "collections"]);
  expect(shown.flatMap(g => g.items.map(item => item.label))).toEqual(["Dagster 카탈로그", "스케줄·센서", "수집 일정"]);
  for (const url of ["/ops/collections", "/ops/collections/load", "/ops/collections/recurring_sources"]) {
    expect(currentOpsPage(url, shown)).toMatchObject({ id: "ops-collections", title: "수집 일정" });
  }
});

it("제공하는 운영 메뉴만 공용 순서로 표시한다", () => {
  expect(groups.flatMap(g => g.items.map(item => item.label))).toEqual([
    "운영 개요", "Dagster 카탈로그", "실패 알림", "스케줄·센서", "자원·실시간 지표",
    "API 호출", "로그·요청 타임라인",
  ]);
});

it.each([
  ["/ops", "ops-logs"], ["/ops?", "ops-logs"], ["/ops/overview?", "ops-overview"], ["/ops?view=timeline&request=a", "ops-logs"],
  ["/ops?call=b&view=call", "ops-calls"], ["/ops?view=dagster&run=a", "ops-dagster"],
  ["/ops?view=failures&signature=a", "ops-failures"], ["/ops/overview", "ops-overview"],
  ["/ops/resources", "ops-resources"], ["/ops/x/jobs", null], ["/jobs", null],
])("%s의 상위 메뉴를 찾는다", (url, id) => {
  expect(currentOpsPage(url, groups).id).toBe(id);
});
