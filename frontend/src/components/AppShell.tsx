// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 kor-travel-concierge contributors
"use client";

import { session, subscribeRemoteLogout } from "@/lib/ops-read";
import { Toast } from "@kor-travel/toast";
import { AdminIdentity, adminIdentityRoles } from "@kor-travel/ui/admin-identity";
import { AdminRolesNotice } from "@kor-travel/ui/admin-roles-notice";
import { ADMIN_HOME_MENU_LABEL, adminHomeItem, buildAdminMenu } from "@kor-travel/ui/admin-menu";
import { AdminBrandLink, AdminLogoutButton, AdminShell, type AdminShellSlotState } from "@kor-travel/ui/admin-shell";
import { AppMenu, type AppMenuGroup, type AppMenuLinkProps } from "@kor-travel/ui/app-menu";
import { useQueryClient } from "@tanstack/react-query";
import {
  ClipboardCheckIcon, DownloadCloudIcon, ListChecksIcon, type LucideIcon,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useEffectEvent, useMemo, useRef, useState, type ReactNode } from "react";

import { MenuAccessContext, useMenuAccess } from "@/lib/ops-menu-access";
import { JobStatusLink } from "@/components/JobStatusLink";
import { OpsLiveIndicator } from "@/components/OpsLive";
import { RolesPending } from "@/components/RolesPending";
import { Button } from "@/components/ui/button";
import { ADMIN_BRAND } from "@/lib/admin-brand";
import { useAdminIdentity } from "@/lib/admin-identity";
import { adminRouteLayout, pickActiveNavHref } from "@/lib/nav";
import { currentOpsPage, opsGroups } from "@/lib/ops-menu";
import { cn } from "@/lib/utils";

type NavItem = {
  href: string;
  label: string;
  icon: LucideIcon;
};

// 공용 관리자 메뉴 순서(홈 → 도메인 → 수집 파이프라인 → 모니터링 → 앱 전용 링크(운영 도구) → 시스템, 공용 AC-1)를
// Concierge의 실제 route에 맞춘다. 존재하지 않는 route는 추가하지 않는다.
// 이름이 정해진 항목(홈, 시스템, 보안·감사)의 이름과 아이콘은 공용이 채우므로 경로만 둔다.
const HOME = "/";
const REVIEW: NavItem = { href: "/review", label: "검수", icon: ClipboardCheckIcon };
const PIPELINE: readonly NavItem[] = [
  { href: "/collect", label: "수집", icon: DownloadCloudIcon },
  { href: "/jobs", label: "작업", icon: ListChecksIcon },
];
const AUDIT = "/settings/audit";
const CREDENTIALS = "/settings/credentials";
const SETTINGS = "/settings";
const API_CHECK = "/api-test";
const STATUS = "/status";
/** identity 응답을 기다리는 동안의 표시(역할이 아니다 — 권한 판단에는 쓰지 않는다). */
const ROLES_PENDING = { key: "pending", label: "확인 중" } as const;
const PIPELINE_LABEL = "수집 파이프라인";

function menuItem(item: NavItem) {
  return {
    id: item.href, href: item.href, label: item.label, exact: false,
    icon: <item.icon className="size-4" />,
  };
}

function standardItem(href: string) {
  return { id: href, href, exact: false };
}

function buildMenu(groups: ReturnType<typeof opsGroups>): AppMenuGroup[] {
  const pipeline = groups.find(group => group.id === "ops-pipeline");
  // 수집·작업은 운영 권한과 무관하게 늘 보인다. 운영 파이프라인 항목이 없으면 같은 그룹만 만든다.
  const merged: AppMenuGroup = {
    id: "ops-pipeline",
    label: pipeline?.label ?? PIPELINE_LABEL,
    items: [...(pipeline?.items ?? []), ...PIPELINE.map(menuItem)],
  };
  return buildAdminMenu({
    home: [adminHomeItem({ id: HOME, href: HOME })],
    domains: [{ id: "review", label: REVIEW.label, items: [menuItem(REVIEW)] }],
    ops: [merged, ...groups.filter(group => group !== pipeline)],
    system: { settings: standardItem(SETTINGS), apiCheck: standardItem(API_CHECK), status: standardItem(STATUS) },
    security: { audit: standardItem(AUDIT), credentials: standardItem(CREDENTIALS) },
  });
}

const navHrefs = [HOME, REVIEW.href, ...PIPELINE.map(item => item.href), SETTINGS, API_CHECK, STATUS, AUDIT, CREDENTIALS];
const SIDEBAR_COLLAPSED_KEY = "kor-travel-concierge:sidebar-collapsed";
const MAIN_CONTENT_ID = "main-content";

function MenuLink(props: AppMenuLinkProps) {
  return <Link {...props} />;
}

function ShellFooter({ collapsed, inDrawer, logout }: AdminShellSlotState & { logout: () => Promise<void> }) {
  const identity = useAdminIdentity();
  // 응답을 기다리는 동안 관리자 역할을 미리 보이지 않는다(Common AC-17). 실제 권한 판단은 백엔드가 한다.
  const { roles, unavailable } = identity;
  // 응답 대기 중에는 "권한 없음" 대신 "확인 중"을, 받지 못했으면 "권한 확인 불가"를 보인다.
  const shownRoles = roles.status !== "pending" ? adminIdentityRoles(roles) : unavailable ? [] : [ROLES_PENDING];
  const shownStatus = unavailable ? "malformed" : roles.status === "pending" ? undefined : roles.status;
  return (
    <div className={cn("flex flex-col gap-2", collapsed ? "items-center" : "p-2")}>
      {/* 작업 큐 observer는 rail에 하나만 둔다. drawer는 기존 메뉴로 작업 화면에 접근한다. */}
      {!collapsed && !inDrawer ? <JobStatusLink variant="menu" /> : null}
      {/* 운영 콘솔 실시간 연결 상태(T-221). 실시간 채널이 꺼져 있으면 그리지 않는다. */}
      {!collapsed ? <OpsLiveIndicator className="px-1 text-kt-text-secondary" /> : null}
      <AdminIdentity
        name={identity.actor}
        roles={shownRoles}
        rolesStatus={shownStatus}
        collapsed={collapsed}
        testId="concierge-admin-identity"
      />
      <AdminLogoutButton collapsed={collapsed} onLogout={logout} />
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
  const identity = useAdminIdentity();
  const groups = useMemo(() => opsGroups(capabilities), [capabilities]);
  const menuGroups = useMemo(() => buildMenu(groups), [groups]);
  const ops = currentOpsPage(pathname + "?" + search.toString(), groups);
  const activeHref = pickActiveNavHref(pathname === "/ops/x/jobs" ? "/jobs" : pathname, navHrefs);
  const activeGroup = menuGroups.find((group) => group.items.some((item) => item.id === activeHref));
  const activeArea = activeGroup?.id === "home" ? ADMIN_HOME_MENU_LABEL : activeGroup?.label;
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
      area={ops.group?.label ?? activeArea ?? "운영"}
      title={ops.title ?? route.title}
      description={route.description}
      brand={({ collapsed }) => (
        <AdminBrandLink
          linkComponent={Link}
          href="/"
          brand={ADMIN_BRAND.brand}
          compact="tca"
          collapsed={collapsed}
          ariaLabel="Travel Concierge Admin UI"
        />
      )}
      railFooter={(slot) => <ShellFooter {...slot} logout={logout} />}
      navigationKey={ops.id ?? pathname}
      collapsedStorageKey={SIDEBAR_COLLAPSED_KEY}
      mainId={MAIN_CONTENT_ID}
      labels={{ collapseRail: "좌측 메뉴 접기", expandRail: "좌측 메뉴 펼치기", menu: "주요 메뉴" }}
      className={cn("concierge-admin-shell", route.viewportLocked && "concierge-viewport-locked")}
      railTone="brand"
      railService={ADMIN_BRAND.railService}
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
        {/* identity 응답의 역할 형식이 틀리면 셸은 두고 본문 위에 안내한다(Common AC-17). */}
        <AdminRolesNotice
          status={identity.unavailable ? "malformed" : identity.roles.status}
          onRetry={identity.refetch}
          retrying={identity.isFetching}
          testId="concierge-admin-roles-notice"
        />
        <RolesPending />
        <MenuAccessContext.Provider value={publish}>{children}</MenuAccessContext.Provider>
        <Toast.Viewport
          label="알림 ({hotkey})"
          className="fixed right-4 bottom-4 z-50 m-0 flex w-[min(28rem,calc(100vw-2rem))] list-none flex-col gap-2 p-0 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
        />
      </Toast.Provider>
    </AdminShell>
  );
}
