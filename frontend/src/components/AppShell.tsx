// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 kor-travel-concierge contributors
"use client";

import { session, subscribeRemoteLogout } from "@/lib/ops-read";
import { Toast } from "@kor-travel/toast";
import { AdminBrandLink, AdminLogoutButton, AdminShell, type AdminShellSlotState } from "@kor-travel/ui/admin-shell";
import { AppMenu, type AppMenuLinkProps } from "@kor-travel/ui/app-menu";
import { useQueryClient } from "@tanstack/react-query";
import {
  ActivityIcon, ClipboardCheckIcon, DownloadCloudIcon, ListChecksIcon,
  MapIcon, PlugIcon, SettingsIcon, type LucideIcon,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useEffectEvent, useMemo, useRef, useState, type ReactNode } from "react";

import { MenuAccessContext, useMenuAccess } from "@/lib/ops-menu-access";
import { JobStatusLink } from "@/components/JobStatusLink";
import { OpsLiveIndicator } from "@/components/OpsLive";
import { Button } from "@/components/ui/button";
import { adminRouteLayout, pickActiveNavHref } from "@/lib/nav";
import { currentOpsPage, opsGroups } from "@/lib/ops-menu";
import { cn } from "@/lib/utils";

type NavItem = {
  href: string;
  label: string;
  icon: LucideIcon;
};

type NavGroup = {
  label: string;
  items: readonly NavItem[];
};

// 최신 kor-travel-map admin의 그룹형 IA를 현재 Concierge의 실제 route에 맞춰 적용한다.
// 존재하지 않는 map route는 추가하지 않고, 기존 기능은 모두 같은 목적지로 유지한다.
const navGroups: readonly NavGroup[] = [
  {
    label: "개요",
    items: [{ href: "/", label: "결과", icon: MapIcon }],
  },
  {
    label: "수집 파이프라인",
    items: [
      { href: "/collect", label: "수집", icon: DownloadCloudIcon },
      { href: "/jobs", label: "작업", icon: ListChecksIcon },
    ],
  },
  {
    label: "검수",
    items: [{ href: "/review", label: "검수", icon: ClipboardCheckIcon }],
  },
  {
    label: "시스템",
    items: [
      { href: "/settings", label: "설정", icon: SettingsIcon },
      { href: "/status", label: "상태", icon: ActivityIcon },
      { href: "/api-test", label: "API 테스트", icon: PlugIcon },
    ],
  },
] as const;

function buildMenu(groups: ReturnType<typeof opsGroups>) {
  const pipeline = groups.find(group => group.id === "ops-pipeline");
  return [
    ...navGroups.map(group => ({
      id: group.label,
      label: group.label,
      items: [
        ...(group.label === pipeline?.label ? pipeline.items : []),
        ...group.items.map(item => ({
          id: item.href, href: item.href, label: item.label, exact: item.href === "/",
          icon: <item.icon className="size-4" />,
        })),
      ],
    })),
    ...groups.filter(group => group !== pipeline),
  ];
}

const navItems = navGroups.flatMap((group) => group.items);
const SIDEBAR_COLLAPSED_KEY = "kor-travel-concierge:sidebar-collapsed";
const MAIN_CONTENT_ID = "main-content";

const railRowClass =
  "relative flex h-control-sm shrink-0 items-center gap-2.5 rounded-control px-3 text-xs font-medium whitespace-nowrap text-[var(--shell-rail-muted)] no-underline transition-[color,background-color] duration-fast ease-out hover:bg-white/10 hover:text-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-white active:bg-white/15";
const railRowActiveClass =
  "bg-white text-[var(--shell-rail)] hover:bg-white hover:text-[var(--shell-rail)] before:absolute before:inset-y-1.5 before:left-0 before:w-0.5 before:rounded-full before:bg-brand";

function MenuLink(props: AppMenuLinkProps) {
  return (
    <Link
      {...props}
      className={cn(props.className, railRowClass, props["aria-current"] === "page" && railRowActiveClass)}
    />
  );
}

function ShellFooter({ collapsed, inDrawer, logout }: AdminShellSlotState & { logout: () => Promise<void> }) {
  return (
    <div className={cn("flex flex-col gap-2", collapsed ? "items-center" : "p-2")}>
      {/* 작업 큐 observer는 rail에 하나만 둔다. drawer는 기존 메뉴로 작업 화면에 접근한다. */}
      {!collapsed && !inDrawer ? (
        <JobStatusLink
          className="border-white/15 bg-transparent text-[var(--shell-rail-muted)] hover:border-white/25 hover:bg-white/10 hover:text-white"
          variant="menu"
        />
      ) : null}
      {/* 운영 콘솔 실시간 연결 상태(T-221). 실시간 채널이 꺼져 있으면 그리지 않는다. */}
      {!collapsed ? <OpsLiveIndicator className="px-1 text-[var(--shell-rail-muted)]" /> : null}
      <AdminLogoutButton
        collapsed={collapsed}
        onLogout={logout}
        className="text-[var(--shell-rail-muted)] hover:bg-white/10 hover:text-white active:bg-white/15 focus-visible:outline-white"
      />
    </div>
  );
}

/**
 * 관리자 화면 공통 셸. `app/(admin)/layout.tsx`에서 한 번만 그려 경로 이동에도 유지한다.
 * 셸이 페이지마다 다시 마운트되면 drawer 이동 뒤 본문 포커스(navigationKey)와 rail 상태가 끊긴다.
 * 제목·본문 배치는 경로(adminRouteLayout)에서, 설명·동작은 페이지의 AdminPageTitle에서 받는다.
 */
export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const queryClient = useQueryClient();
  const search = useSearchParams();
  const completed = useRef(false);
  const [logoutState, setLogoutState] = useState<"pending" | "failed" | "confirmed" | null>(null);
  const { capabilities, publish } = useMenuAccess(pathname, logoutState !== null);
  const groups = useMemo(() => opsGroups(capabilities), [capabilities]);
  const menuGroups = useMemo(() => buildMenu(groups), [groups]);
  const ops = currentOpsPage(pathname + "?" + search.toString(), groups);
  const activeHref = pickActiveNavHref(pathname === "/ops/x/jobs" ? "/jobs" : pathname, navItems.map((item) => item.href));
  const activeGroup = navGroups.find((group) => group.items.some((item) => item.href === activeHref));
  const route = adminRouteLayout(pathname);

  function finishLogout(source: "local" | "remote") {
    if (completed.current) return;
    completed.current = true;
    setLogoutState("confirmed");
    if (source === "remote") queryClient.clear();
    else session.logout();
    router.replace("/login");
    router.refresh();
  }

  const onRemoteLogout = useEffectEvent(() => finishLogout("remote"));
  useEffect(() => subscribeRemoteLogout(() => onRemoteLogout()), []);

  async function logout() {
    if (logoutState === "pending") return;
    setLogoutState("pending");
    // 이 탭은 즉시 잠근다. 다른 탭에는 서버가 폐기를 확인한 뒤에만 완료를 알린다.
    session.invalidate();
    queryClient.clear();
    try {
      const response = await fetch("/api/auth/logout", {
        method: "POST", redirect: "error", cache: "no-store", signal: AbortSignal.timeout(10_000),
      });
      if (response.ok && (await response.json())?.ok === true) {
        finishLogout("local");
        return;
      }
    } catch { /* 응답을 확인하지 못하면 잠금 상태에서 재시도한다. */ }
    if (!completed.current) setLogoutState("failed");
  }

  if (logoutState) {
    return (
      <main className="grid min-h-dvh place-content-center justify-items-center gap-4 px-6 text-center">
        {logoutState === "failed" ? <>
          <p role="alert">로그아웃을 확인하지 못했습니다. 세션이 남아 있을 수 있습니다.</p>
          <Button type="button" onClick={logout}>로그아웃 다시 시도</Button>
        </> : <p role="status">{logoutState === "confirmed" ? "로그인 화면으로 이동합니다." : "로그아웃을 확인하고 있습니다."}</p>}
      </main>
    );
  }

  return (
    <AdminShell
      area={ops.group?.label ?? activeGroup?.label ?? "운영"}
      title={ops.title ?? route.title}
      brand={({ collapsed }) => (
        <AdminBrandLink
          linkComponent={Link}
          href="/"
          brand="Travel Concierge"
          compact="tca"
          collapsed={collapsed}
          ariaLabel="Travel Concierge Admin UI"
          className="text-[var(--shell-rail-text)] hover:bg-white/10 active:bg-white/15 focus-visible:outline-white"
        />
      )}
      railFooter={(slot) => <ShellFooter {...slot} logout={logout} />}
      navigationKey={ops.id ?? pathname}
      collapsedStorageKey={SIDEBAR_COLLAPSED_KEY}
      mainId={MAIN_CONTENT_ID}
      labels={{ collapseRail: "좌측 메뉴 접기", expandRail: "좌측 메뉴 펼치기", menu: "주요 메뉴" }}
      className={cn("concierge-admin-shell", route.viewportLocked && "concierge-viewport-locked")}
      railClassName="concierge-common-rail"
      drawerClassName="concierge-common-drawer"
      mainClassName={route.viewportLocked ? "flex min-h-0 flex-1 flex-col p-0" : "px-4 py-5 lg:px-6 lg:py-6"}
      menu={
        <div className="concierge-common-menu">
          <AppMenu
            label="주요 메뉴"
            pathname={pathname}
            activeItemId={ops.id ?? activeHref}
            selection="solid"
            linkComponent={MenuLink}
            testId="concierge-common-menu"
            groups={menuGroups}
          />
        </div>
      }
    >
      {/* 알림(공통 Toast)은 셸에서 한 번만 제공한다. 페이지는 Toast.Root만 그리고 이 viewport에 쌓인다. */}
      <Toast.Provider label="알림">
        <MenuAccessContext.Provider value={publish}>{children}</MenuAccessContext.Provider>
        <Toast.Viewport
          label="알림 ({hotkey})"
          className="fixed right-4 bottom-4 z-50 m-0 flex w-[min(28rem,calc(100vw-2rem))] list-none flex-col gap-2 p-0 outline-none"
        />
      </Toast.Provider>
    </AdminShell>
  );
}
