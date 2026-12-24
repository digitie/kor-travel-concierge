// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 kor-travel-concierge contributors
"use client";

import { useEffect, useState } from "react";

import { useAdminIdentity } from "@/lib/admin-identity";

/** 보통은 바로 끝나므로 이 시간이 지나야 보인다. 화면을 열 때마다 깜빡이지 않게 한다. */
const SHOW_AFTER_MS = 500;

/**
 * 계정의 권한을 받는 중이라는 안내. 받기 전에는 관리자만 쓰는 단추를 그리지 않으므로, 이 안내가 없으면 권한이 없는
 * 계정과 똑같이 보인다. 메뉴 아래의 "확인 중"은 메뉴를 접거나 좁은 화면이면 보이지 않는다.
 */
export function RolesPending() {
  const { roles, unavailable } = useAdminIdentity();
  return roles.status === "pending" && !unavailable ? <PendingNotice /> : null;
}

function PendingNotice() {
  const [shown, setShown] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => setShown(true), SHOW_AFTER_MS);
    return () => clearTimeout(timer);
  }, []);
  // 영역을 먼저 두고 글을 나중에 넣어야 스크린리더가 읽는다. 글이 없으면 높이가 0이라 화면이 밀리지 않는다.
  return (
    <p role="status" data-testid="concierge-roles-pending" className="m-0">
      {shown ? <span className="block px-4 py-2 text-sm text-text-secondary">권한을 확인하고 있습니다.</span> : null}
    </p>
  );
}
