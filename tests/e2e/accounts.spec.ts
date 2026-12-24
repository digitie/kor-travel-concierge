import { randomBytes } from "node:crypto";
import { mkdirSync } from "node:fs";
import { join } from "node:path";

import { expect, type Page, test } from "@playwright/test";

import { login, mockApi } from "./common-ui-fixtures";

// 사람이 볼 캡처를 남길 폴더. 없으면 찍지 않는다. 값은 모두 시험용이다.
const shots = process.env.KTC_ACCOUNTS_SHOTS;
async function shoot(page: Page, name: string) {
  if (!shots) return;
  mkdirSync(shots, { recursive: true });
  await page.screenshot({ animations: "disabled", path: join(shots, `accounts-${page.viewportSize()!.width}-${name}.png`) });
}

/** 설정 화면이 읽는 값까지 준다. */
async function mock(page: Page, options?: Parameters<typeof mockApi>[1]) {
  await mockApi(page, options);
  await page.route("**/api/v1/settings**", route => route.fulfill({ json: {
    gemini_engine_version: "demo", gemini_engine_options: ["demo"], gemini_engine_default: "demo", ai_preprompt: "",
  } }));
  await page.route("**/api/v1/settings/provider-keys", route => route.fulfill({ json: { writable: true, provider_keys: [] } }));
  await page.route(/\/api\/v1\/settings\/.*search/, route => route.fulfill({ json: {
    model: "default", can_edit: true, models: [{ id: "default", label: "기본 엔진", available: true }],
  } }));
}

for (const [width, height] of [[1440, 1000], [390, 844]] as const) {
  test(`계정을 더하고 임시 비밀번호로 로그인해 새 비밀번호를 정한다 (${width}px)`, async ({ page, browser }) => {
    const password = process.env.KTC_COMMON_UI_TEST_PASSWORD!;
    const username = `reviewer-${width}`;
    await page.setViewportSize({ width, height });
    await mock(page);
    await login(page, "/settings/credentials");
    const accounts = page.locator("[data-slot=admin-accounts]");
    await expect(accounts.getByRole("list", { name: "관리자 계정 목록" })).toContainText("test-operator");
    await shoot(page, "1-list");

    await accounts.getByRole("button", { name: "계정 추가" }).click();
    const create = page.getByRole("dialog", { name: "계정 추가" });
    await create.getByLabel("아이디").fill(username);
    await expect(create.getByRole("checkbox", { name: "운영자" })).toBeChecked();
    await expect(create).toContainText("조회, 수집, 검수, 작업 실행");
    await shoot(page, "2-create");
    await create.getByLabel("내 비밀번호").fill(password);
    await create.getByRole("button", { name: "계정 추가" }).click();
    const issued = page.getByRole("dialog", { name: `${username}의 임시 비밀번호` });
    const temporary = await issued.getByLabel("임시 비밀번호", { exact: true }).inputValue();
    // 다른 창에 다녀와 권한을 다시 읽어도 임시 비밀번호가 남아 있어야 한다.
    await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent("pageshow", { persisted: true })));
    await expect(issued.getByLabel("임시 비밀번호", { exact: true })).toHaveValue(temporary);
    await issued.getByRole("button", { name: "전달했습니다" }).click();
    await expect(accounts).toContainText("비밀번호 변경 대기");
    await shoot(page, "3-added");
    expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);

    const other = await browser.newContext({ viewport: { width, height }, baseURL: new URL(page.url()).origin });
    try {
      const second = await other.newPage();
      await mock(second, { identity: { actor: username, roles: ["viewer", "operator"] } });
      const next = randomBytes(12).toString("hex");
      await second.goto("/login?next=/jobs");
      await second.locator("[data-slot=login-username]").fill(username);
      await second.locator("[data-slot=login-password]").fill(temporary);
      await second.getByRole("button", { name: "로그인", exact: true }).click();
      await expect(second.getByRole("heading", { name: "새 비밀번호를 정하세요" })).toBeVisible();
      await shoot(second, "4-first-password");
      await second.goto("/jobs");
      await expect(second).toHaveURL(/\/password$/);
      await second.getByLabel("임시 비밀번호", { exact: true }).fill(temporary);
      await second.getByLabel("새 비밀번호", { exact: true }).fill(next);
      await second.getByLabel("새 비밀번호 확인", { exact: true }).fill(next);
      await second.locator("[data-slot=admin-first-password] button[type=submit]").click();
      await expect(second).toHaveURL(/\/$/);

      // 관리자만 읽는 기록은 운영자 화면에서 부르지 않는다. 새로 고침 단추도 같다.
      const adminReads: string[] = [];
      second.on("request", request => {
        if (/\/(audit-logs|auth-events)(\?|$)/.test(request.url())) adminReads.push(request.url());
      });
      await second.goto("/status");
      await expect(second.getByRole("heading", { name: "데이터" })).toBeVisible();
      await second.getByRole("button", { name: "새로고침" }).click();
      await second.goto("/settings/credentials");
      await expect(second.getByRole("heading", { name: "내 비밀번호" })).toBeVisible();
      expect(adminReads).toEqual([]);
      await expect(second.locator("[data-slot=admin-accounts]")).toHaveCount(0);
      await shoot(second, "5-operator");
      await second.goto("/collect");
      await expect(second.getByText("공통 반복 대상").first()).toBeVisible();
      await expect(second.getByRole("button", { name: /삭제$/ })).toHaveCount(0);
      await second.goto("/review");
      await second.getByRole("button", { name: "목록/관리" }).click();
      await expect(second.getByRole("button", { name: "선택 제외" })).toBeVisible();
      await expect(second.getByRole("button", { name: /삭제$/ })).toHaveCount(0);

      await accounts.getByRole("button", { name: `${username} 관리` }).click();
      await page.getByRole("dialog", { name: username }).getByRole("button", { name: "사용 중지" }).click();
      const confirm = page.getByRole("dialog", { name: `${username} 계정을 사용 중지할까요?` });
      await shoot(page, "6-disable");
      await confirm.getByLabel("내 비밀번호").fill(password);
      await confirm.getByRole("button", { name: "사용 중지" }).click();
      await expect(confirm).toHaveCount(0);
      await second.goto("/jobs");
      await expect(second).toHaveURL(/\/login/);

      await page.goto("/review");
      await page.getByRole("button", { name: "목록/관리" }).click();
      await expect(page.getByRole("button", { name: "선택 삭제" })).toBeVisible();
      await page.route("**/api/v1/audit-logs?*", route => route.fulfill({ json: [
        { id: 2, actor_type: "web", action: "run.stop", target_type: "crawl_run", target_id: "7", payload: { actor: username }, created_at: "2026-12-24T00:00:00Z" },
        { id: 1, actor_type: "scheduler", action: "run.stop", target_type: "crawl_run", target_id: "6", payload: null, created_at: "2026-12-24T00:00:00Z" },
      ] }));
      await page.goto("/status");
      await expect(page.getByRole("heading", { name: "보안" })).toBeVisible();
      await expect(page.getByText(`${username} · crawl run #7`)).toBeVisible();
      await page.goto("/settings/audit");
      await expect(page.getByText(`${username} · crawl run #7`)).toBeVisible();
      await expect(page.getByText("scheduler · crawl run #6")).toBeVisible();
    } finally {
      await other.close();
    }
  });
}
