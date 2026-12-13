import { activeOpsMenuId, opsMenuGroups, opsNavLabel, type OpsMenuRoutes } from "@kor-travel/ui/ops";

import { Activity, Bell, CalendarClock, ChartNoAxesCombined, FileText, Network, Workflow } from "lucide-react";

export const routes = {
  overview: "/ops/overview",
  dagster: "/ops?view=dagster",
  failures: "/ops?view=failures",
  schedules: "/ops?view=schedules",
  resources: "/ops/resources",
  calls: "/ops?view=calls",
  logs: "/ops",
} satisfies OpsMenuRoutes;

export const opsGroups = opsMenuGroups({
  capabilities: Object.keys(routes), routes,
  icons: {
    overview: <ChartNoAxesCombined size={16} />, dagster: <Workflow size={16} />,
    failures: <Bell size={16} />, schedules: <CalendarClock size={16} />,
    resources: <Activity size={16} />, calls: <Network size={16} />, logs: <FileText size={16} />,
  },
});

export function currentOpsPage(location: string) {
  // 작업 큐는 /jobs와 같은 화면이므로 기존 별칭을 유지하되 링크는 하나만 노출한다.
  const id = activeOpsMenuId(opsGroups, location.split("?")[0] === "/ops/x/jobs" ? "/jobs" : location, {
    calls: ["/ops?view=call"], logs: ["/ops?view=timeline"],
  });
  const view = (Object.keys(routes) as (keyof typeof routes)[]).find(key => id === "ops-" + key);
  return { id, title: view && opsNavLabel(view), group: opsGroups.find(g => g.items.some(item => item.id === id)) };
}
