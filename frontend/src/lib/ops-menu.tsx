import { activeOpsMenuId, OPS_COLLECTIONS_LABEL, opsMenuGroups, opsNavLabel, type OpsMenuRoutes } from "@kor-travel/ui/ops";

export const routes = {
  overview: "/ops/overview",
  dagster: "/ops?view=dagster",
  failures: "/ops?view=failures",
  schedules: "/ops?view=schedules",
  resources: "/ops/resources",
  calls: "/ops?view=calls",
  logs: "/ops",
} satisfies OpsMenuRoutes;

export const collectionsHref = "/ops/collections";

export function opsGroups(capabilities: readonly string[]) {
  const enabled = new Set(capabilities);
  // 개요는 실행과 실패 두 목록을 함께 읽는다. 스케줄은 Common이 dagster로 판정한다.
  if (enabled.has("dagster") && enabled.has("failures")) enabled.add("overview");
  else enabled.delete("overview");
  return opsMenuGroups({
    capabilities: [...enabled], routes,
    collections: enabled.has("collections") ? collectionsHref : undefined,
    // 앱 전용 링크 그룹(id `ops-extensions`, Common 기본 이름 "운영 도구")의 이름. 지금은 넘기는 링크가 없어
    // 그룹이 그려지지 않는다 — 수집 화면 성격에 맞춘 이름만 미리 정해 둔다(Common consumers §11).
    extensionsLabel: "수집 도구",
  });
}

export function currentOpsPage(address: string, groups: ReturnType<typeof opsGroups>) {
  // 쿼리가 없는데 "?"만 남은 주소는 Common이 받지 않아 메뉴를 찾지 못한다.
  const location = address.replace(/\?$/, "");
  // 작업 큐는 /jobs와 같은 화면이므로 기존 별칭을 유지하되 링크는 하나만 노출한다.
  const id = activeOpsMenuId(groups, location.split("?")[0] === "/ops/x/jobs" ? "/jobs" : location, {
    calls: ["/ops?view=call"], logs: ["/ops?view=timeline"],
  });
  const view = (Object.keys(routes) as (keyof typeof routes)[]).find(key => id === "ops-" + key);
  const title = id === "ops-collections" ? OPS_COLLECTIONS_LABEL : view && opsNavLabel(view);
  return { id, title, group: groups.find(g => g.items.some(item => item.id === id)) };
}
