// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 kor-travel-concierge contributors
"use client";

import { hasAdminRole } from "@kor-travel/ui/admin-identity";
import type { ReactNode } from "react";

import { useAdminIdentity } from "@/lib/admin-identity";

/** 관리자만 할 수 있는 동작(삭제)의 단추. 운영자에게는 그리지 않는다. 실제 거절은 백엔드가 한다. */
export function AdminOnly({ children }: { children: ReactNode }) {
  const { roles } = useAdminIdentity();
  if (roles.status === "pending") return null;
  return hasAdminRole(roles, "admin") ? children : null;
}
