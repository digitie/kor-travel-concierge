import { activeOpsMenuId, opsMenuGroups, opsNavLabel, type OpsMenuRoutes } from "@kor-travel/ui/ops";

import { Activity, Bell, CalendarClock, ChartNoAxesCombined, FileText, ListChecks, Network, Workflow } from "lucide-react";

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
  extensions: [{ icon: <ListChecks size={16} />, id: "collection-queue", label: "수집 작업 큐", href: "/ops/x/jobs" }],
});

export function currentOpsPage(location: string) {
  const id = activeOpsMenuId(opsGroups, location, {
    calls: ["/ops?view=call"], logs: ["/ops?view=timeline"],
  });
  const view = (Object.keys(routes) as (keyof typeof routes)[]).find(key => id === "ops-" + key);
  return { id, title: view && opsNavLabel(view), group: opsGroups.find(g => g.items.some(item => item.id === id)) };
}
