// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
// Common의 smoke/admin-shell-browser.spec.ts에서 분리한 Playwright 전용 단언.
import { expect } from "@playwright/test";
/** 제목 문구와 설명은 앱이 검사한다. 본문 위치를 비교할 수 있도록 상단 바의 영역을 돌려준다. */
export async function expectAdminShellHeader(header) {
    await expect(header).toBeVisible();
    const box = await header.boundingBox();
    if (!box)
        throw new Error("관리자 상단 바의 영역을 측정할 수 없습니다.");
    expect(box.height, "관리자 상단 바 높이").toBeLessThanOrEqual(56);
    return box;
}
/** 메뉴가 닫힌 상태에서 검사한다. 화면 전환 기준과 버튼의 접근성 이름은 앱이 정한다. */
export async function expectAdminShellNavigation(page, mode, menuButton = page.locator('[data-slot="admin-shell-menu-button"]')) {
    const rail = page.locator('[data-slot="admin-shell-rail"]');
    if (mode === "desktop") {
        await expect(rail).toBeVisible();
        await expect(menuButton).toBeHidden();
    }
    else {
        await expect(rail).toBeHidden();
        await expect(menuButton).toBeVisible();
    }
    return { rail, menuButton };
}
/** 문서 폭을 한 번에 측정한다. 스크롤바를 제외하는 검사와 고정 폭 검사도 원래 기준을 유지한다. */
export async function expectAdminShellWidth(page, { width = "innerWidth", tolerance = 0 } = {}) {
    const { actual, limit } = await page.evaluate(basis => {
        const root = document.documentElement;
        const limit = typeof basis === "number" ? basis : basis === "clientWidth" ? root.clientWidth : window.innerWidth;
        return { actual: root.scrollWidth, limit };
    }, width);
    expect(actual, "관리자 문서 너비 (" + limit + "px 기준)").toBeLessThanOrEqual(limit + tolerance);
}
/** 왼쪽에서 들어오는 애니메이션이 끝난 뒤 너비를 확인한다. */
export async function expectAdminDrawerLeft(drawer, maxWidth = 280) {
    await expect.poll(async () => (await drawer.boundingBox())?.x).toBe(0);
    expect((await drawer.boundingBox())?.width, "좌측 메뉴 너비").toBeLessThanOrEqual(maxWidth);
}
/** 닫는 동작과 라우팅 대기는 호출자가 맡는다. 숨김과 선택 결과 0건을 구분한다. */
export async function expectAdminDrawerClosed(drawer, state, focusTarget) {
    if (state === "absent")
        await expect(drawer).toHaveCount(0);
    else
        await expect(drawer).toBeHidden();
    if (focusTarget)
        await expect(focusTarget).toBeFocused();
}
