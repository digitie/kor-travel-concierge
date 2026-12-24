// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 kor-travel-concierge contributors
"use client";

import { useQueryClient } from "@tanstack/react-query";
import { AdminLoginPage } from "@kor-travel/ui/login-form";

import { ADMIN_BRAND, ADMIN_SURFACE_CLASS } from "@/lib/admin-brand";

export function LoginForm({ nextPath = "/" }: { nextPath?: string }) {
  const queryClient = useQueryClient();
  return (
    <AdminLoginPage
      {...ADMIN_BRAND}
      surfaceClassName={ADMIN_SURFACE_CLASS}
      defaultUsername="admin"
      nextPath={nextPath}
      timeoutMs={10_000}
      onAuthenticated={(safeNext) => {
        queryClient.clear();
        window.location.replace(safeNext);
      }}
      testId="concierge-common-login"
    />
  );
}
