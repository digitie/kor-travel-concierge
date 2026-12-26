import { expect, test, type Locator, type Page } from "@playwright/test";
import {
  expectAdminDrawerClosed,
  expectAdminDrawerLeft,
  expectAdminShellHeader,
  expectAdminShellNavigation,
  expectAdminShellWidth,
  expectCallTimeline,
  expectInboundCall,
} from "../vendor/common-ui/ops-browser-test";
import { candidates, envelope, login, mockApi, places } from "./common-ui-fixtures";

test("공통 로그인은 외부 redirect를 정규화하고 Pretendard를 적용한다", async ({ page }) => {
  await mockApi(page);
  await page.goto("/login?next=https%3A%2F%2Fexample.invalid");
  const fonts = await page.locator("[data-slot=login-username]").evaluate(el => getComputedStyle(el).fontFamily);
  expect(fonts).toContain("Pretendard");
  await page.locator("[data-slot=login-password]").fill(process.env.KTC_COMMON_UI_TEST_PASSWORD!);
  await page.locator("[data-slot=login-username]").fill("test-operator");
  const response = page.waitForResponse(response => response.url().endsWith("/api/auth/login"));
  await page.getByRole("button", { name: "로그인", exact: true }).click();
  expect((await response).status()).toBe(200);
  await expect(page).toHaveURL("http://127.0.0.1:13119/");
});

test("장소 삭제가 실패하면 요청 번호를 보이고 초점은 누른 단추로 돌아온다", async ({ page }) => {
  await mockApi(page);
  let deletes = 0;
  await page.route(/\/v1\/destinations\/11\/detail$/, route => route.fulfill({ json: {
    place: { ...places[0], place_id: 11, description: null, detailed_research_content: null },
    stats: { mention_count: 1, video_count: 1, channel_count: 1 }, source_videos: [],
  } }));
  await page.route(/\/v1\/destinations\/11(\?.*)?$/, async route => {
    if (route.request().method() !== "DELETE") return route.fallback();
    deletes += 1;
    await route.fulfill({ status: 503, headers: { "X-Request-ID": "req-delete-1" }, json: { detail: "지금은 지울 수 없습니다." } });
  });
  await login(page, "/place/11");
  const trigger = page.getByRole("button", { name: "장소 삭제" });
  const dialog = page.getByRole("alertdialog");
  await trigger.click();
  await dialog.getByRole("button", { name: "취소" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(trigger).toBeFocused();
  await trigger.click();
  await dialog.getByRole("button", { name: "삭제", exact: true }).click();
  const error = page.getByRole("alert").filter({ hasText: "지금은 지울 수 없습니다." });
  await expect(error.getByText("req-delete-1", { exact: true })).toBeVisible();
  await expect(error.getByRole("button", { name: "요청 번호 복사" })).toBeVisible();
  await expect(trigger).toBeFocused();
  expect(deletes).toBe(1);
  await page.goto("/jobs");
  await expect(page).toHaveTitle("수집 파이프라인 - 작업");
});

test("읽지 못한 오류는 요청 번호를 나눠 보이고 상자에 스크롤이 생기지 않는다", async ({ page }) => {
  await mockApi(page);
  await page.route(/\/v1\/destinations\/11\/detail$/, route => route.fulfill({ status: 503, headers: { "X-Request-ID": "req-place-1" }, json: { detail: "장소를 읽지 못했습니다." } }));
  await page.route(/\/v1\/runs\/missing-run(\?.*)?$/, route => route.fulfill({ status: 503, headers: { "X-Request-ID": "req-run-1" }, json: { detail: "작업을 읽지 못했습니다." } }));
  await login(page, "/place/11");
  await expect(page.getByRole("alert").getByText("req-place-1", { exact: true })).toBeVisible({ timeout: 20_000 });
  await page.goto("/jobs/missing-run");
  const id = page.getByRole("alert").getByText("req-run-1", { exact: true }).first();
  await expect(id).toBeVisible({ timeout: 20_000 });
  const extra = await id.evaluate(node => {
    const box = node.closest(".overflow-auto")!;
    return box.scrollHeight - box.clientHeight;
  });
  expect(extra).toBe(0);
});

test("설정과 로그를 읽지 못하면 요청 번호와 복사 단추를 보인다", async ({ page }) => {
  await mockApi(page);
  const failed = (id: string) => ({ status: 503, headers: { "X-Request-ID": id }, json: { detail: "잠시 뒤 다시 시도하세요." } });
  const expectRequestId = async (message: string, id: string) => {
    const alert = page.getByRole("alert").filter({ hasText: message });
    await expect(alert.getByText(id, { exact: true })).toBeVisible({ timeout: 20_000 });
    await expect(alert.getByRole("button", { name: "요청 번호 복사" })).toBeVisible();
    await expect(alert).not.toContainText("(요청 번호");
  };
  await page.route(/\/v1\/(settings(\/.*)?|admin\/login-events.*)$/, route => route.fulfill(failed("req-settings-1")));
  await login(page, "/settings");
  await expectRequestId("설정을 불러오지 못했습니다.", "req-settings-1");

  const meta = { request_id: "sample", duration_ms: 1 };
  let logs = true;
  await page.route("**/api/v1/admin/ops/capabilities", route => route.fulfill({ json: { data: { capabilities: ["logs"], actions: [], topics: [] }, meta } }));
  await page.route(/\/admin\/ops\/logs\?/, route => route.fulfill(logs ? { json: {
    data: { items: [{ log_id: "row-1", at: new Date().toISOString(), source: "system", level: "INFO", app: "concierge", message: "예시 기록", request_id: "77777777-2222-4333-8444-555555555555" }], first_cursor: "first" },
    meta: { ...meta, page: { next_cursor: null, page_size: 50 } },
  } } : failed("req-logs-1")));
  await page.route("**/api/v1/admin/ops/timeline/**", route => route.fulfill(failed("req-timeline-1")));
  await page.goto("/ops");
  await expectRequestId("요청 기록을 불러오지 못했습니다.", "req-timeline-1");
  logs = false;
  await page.reload();
  await expectRequestId("로그를 불러오지 못했습니다.", "req-logs-1");
});

for (const width of [390, 1440]) {
  test("처리 모드는 요청 전에 멈춘 이유를 누른 자리에서 알린다 " + width, async ({ page }, info) => {
    await page.setViewportSize({ width, height: width < 768 ? 844 : 1000 });
    await mockApi(page);
    const linked = { ...candidates[0], id: 9, ai_place_name: "목록 밖 후보" };
    const detail = (list_item: object) => ({ json: { list_item, candidate: list_item, video: null, source_run: null, provider_evidence: null, sibling_candidates: [] } });
    let mode: "ok" | "down" | "changed" = "ok";
    let resolves = 0;
    await page.route(/\/destinations\/(candidates|unmatched)\/9\//, route => {
      if (route.request().method() !== "GET") {
        resolves += 1;
        return route.fulfill({ status: 500, json: { detail: "보내면 안 되는 요청" } });
      }
      if (mode === "down") return route.fulfill({ status: 503, headers: { "X-Request-ID": "req-review-1" }, json: { detail: "후보를 읽지 못했습니다." } });
      return route.fulfill(detail(mode === "changed" ? { ...linked, review_state: "ignored", state_revision: 2 } : linked));
    });
    await login(page, "/review");
    await page.goto("/review?candidate=9");
    const exclude = page.getByRole("button", { name: "제외", exact: true });
    await expect(exclude).toBeEnabled({ timeout: 20_000 });
    mode = "down";
    await exclude.click();
    const alert = page.getByRole("alert").filter({ hasText: "목록 밖 후보" });
    await expect(alert).toContainText("최신 상태를 확인하지 못해 처리하지 않았습니다", { timeout: 20_000 });
    await expect(alert.getByText("req-review-1", { exact: true })).toBeVisible();
    await expect(alert).toBeInViewport();
    await page.screenshot({ path: info.outputPath("down.png") });
    mode = "ok";
    await page.goto("/review?candidate=9");
    await expect(exclude).toBeEnabled({ timeout: 20_000 });
    mode = "changed";
    await exclude.click();
    await expect(alert).toContainText("변경되어 처리하지 않았습니다", { timeout: 20_000 });
    await expect(alert).toHaveCount(1);
    await expect(alert).toBeInViewport();
    await page.screenshot({ path: info.outputPath("changed.png") });
    // 직접 다음 후보로 옮기면 앞 후보의 이유가 따라가지 않는다.
    await page.keyboard.press("j");
    await expect(page.getByPlaceholder("장소명으로 검색 (Google·Kakao·Naver·Gemini)")).toHaveValue(/검증 장소/);
    await expect(alert).toHaveCount(0);
    // 목록/관리에서 난 오류도 처리 모드로 따라오지 않는다.
    mode = "ok";
    await page.goto("/review?candidate=9&mode=table");
    await expect(exclude).toBeEnabled({ timeout: 20_000 });
    mode = "down";
    await exclude.click();
    await expect(alert).toHaveCount(1, { timeout: 20_000 });
    await page.getByRole("button", { name: "처리 모드", exact: true }).click();
    await expect(page.getByText("처리 진행", { exact: true })).toBeVisible();
    await expect(alert).toHaveCount(0);
    expect(resolves).toBe(0);
  });
}

test("작업 공통 표는 셀·자막 확장·확인 취소 포커스·재실행을 보존한다", async ({ page }) => {
  const calls = await mockApi(page);
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  await login(page, "/jobs/common-ui-run");
  const table = page.getByRole("table").filter({ hasText: "공통 검증 영상" });
  await expect(table.getByRole("columnheader", { name: "POI", exact: true })).toBeVisible();
  await table.getByRole("button", { name: "자막", exact: true }).click();
  await expect(table.getByText("공통 확장행 자막입니다.")).toBeVisible();
  await table.getByRole("button", { name: "자막 닫기" }).click();
  await expect(table.getByText("공통 확장행 자막입니다.")).toHaveCount(0);
  const trigger = table.getByRole("button", { name: "재실행", exact: true });
  await trigger.click();
  const dialog = page.getByRole("alertdialog");
  await expect(dialog).toBeVisible();
  await dialog.getByRole("button", { name: "취소" }).click();
  await expect(trigger).toBeFocused();
  expect(calls.filter(call => call.startsWith("POST "))).toEqual([]);
  await trigger.click();
  await dialog.getByRole("button", { name: "재실행", exact: true }).click();
  await expect(table.getByText("재처리 작업 등록됨")).toBeVisible();
  expect(calls.filter(call => call === "POST /api/v1/destinations/reprocess")).toHaveLength(1);
  expect(errors).toEqual([]);
});

test("검수 공통 표는 체크박스·부분 선택·행 키보드를 구분한다", async ({ page }) => {
  await mockApi(page);
  await login(page, "/review");
  await page.getByRole("button", { name: "목록/관리", exact: true }).click();
  const table = page.getByRole("table").filter({ hasText: "검증 장소 1" });
  await expect(table).toBeVisible();
  const rowCheckbox = table.getByRole("checkbox", { name: "검증 장소 1 후보 선택" });
  const originalRowCheckbox = await rowCheckbox.elementHandle();
  await rowCheckbox.focus();
  await rowCheckbox.press("Space");
  await expect(rowCheckbox).toBeChecked();
  expect(await originalRowCheckbox!.evaluate(node => node.isConnected && document.activeElement === node)).toBe(true);
  expect(await rowCheckbox.evaluate((node, original) => node === original, originalRowCheckbox)).toBe(true);
  await expect(table.getByRole("checkbox", { name: "불러온 후보 전체 선택" })).toHaveAttribute("data-state", "indeterminate");
  const headerCheckbox = table.getByRole("checkbox", { name: "불러온 후보 전체 선택" });
  const originalHeaderCheckbox = await headerCheckbox.elementHandle();
  await headerCheckbox.focus();
  for (const checked of [true, false]) {
    await headerCheckbox.press("Space");
    await expect(headerCheckbox).toBeChecked({ checked });
    expect(await originalHeaderCheckbox!.evaluate(node => node.isConnected && document.activeElement === node)).toBe(true);
    expect(await headerCheckbox.evaluate((node, original) => node === original, originalHeaderCheckbox)).toBe(true);
  }
  const row = table.getByRole("row").filter({ hasText: "검증 장소 2" });
  await row.focus();
  await row.press("Enter");
  await expect(row).toHaveAttribute("aria-selected", "true");
  await expect(table.getByRole("checkbox", { name: "검증 장소 2 후보 선택" })).not.toBeChecked();
  const search = page.getByRole("textbox", { name: "검수 후보 검색" });
  await search.fill("검증");
  await expect.poll(() => new URL(page.url()).searchParams.get("q")).toBe("검증");
  await expect(search).toHaveValue("검증");
});

test("데스크톱 Radix Select는 필터와 Escape 포커스를 보존한다", async ({ page }) => {
  await mockApi(page);
  // 작업 이력 필터는 Common FilterBar(native select)로 옮겼다. Radix Select는 수집 폼에서 본다.
  await login(page, "/collect");
  const select = page.locator("#harvest-content-filter");
  await expect(select).toBeVisible();
  await select.click();
  await expect(page.getByRole("listbox")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(select).toBeFocused();
  await select.click();
  await page.getByRole("option").first().click();
  await expect(page.getByRole("listbox")).toHaveCount(0);
});

test("작업 이력은 Common 필터 줄·상태 배지로 서버 질의와 URL을 바꾼다", async ({ page }) => {
  await mockApi(page);
  const runs: URL[] = [];
  page.on("request", request => {
    const url = new URL(request.url());
    if (url.pathname === "/api/v1/runs") runs.push(url);
  });
  await login(page, "/jobs");
  const row = page.getByRole("row", { name: /공통 검증 검색/ }).first();
  const status = row.locator('[data-slot="ops-status-badge"]').first();
  await expect(status).toHaveText("성공");
  await expect(status).toHaveAttribute("data-tone", "success");
  const filters = page.getByRole("group", { name: "작업 이력 필터" });
  await filters.getByLabel("작업 상태").selectOption("failed");
  await expect.poll(() => runs.at(-1)?.searchParams.get("state")).toBe("failed");
  await filters.getByLabel("작업 유형").selectOption("harvest");
  await expect.poll(() => runs.at(-1)?.searchParams.get("job_types")).toBe("harvest");
  const attention = filters.getByRole("switch", { name: "확인 필요만" });
  await attention.click();
  await expect(page).toHaveURL(/\/jobs\?attention=open$/);
  await expect(attention).toHaveAttribute("aria-checked", "true");
  await expect.poll(() => runs.at(-1)?.searchParams.get("attention")).toBe("open");
  await filters.getByRole("button", { name: "초기화", exact: true }).click();
  await expect(page).toHaveURL(/\/jobs$/);
  await expect(filters.getByLabel("작업 상태")).toHaveValue("");
  await expect(attention).toHaveAttribute("aria-checked", "false");
});

test("터치 Select는 OS picker와 기존 필드 id를 보존한다", async ({ browser }) => {
  const context = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  const page = await context.newPage();
  await mockApi(page);
  await login(page, "/collect");
  const select = page.locator("select#harvest-content-filter");
  await expect(page.locator("select[data-slot=select-native]").first()).toBeVisible();
  await expect(select).toBeVisible();
  const native = page.locator("select[data-slot=select-native]").first();
  await native.selectOption({ index: 1 });
  await expect(native).toHaveValue("keyword");
  await context.close();
});

test("수집의 두 표와 상세 수집영상·장소 표가 공통 경로로 열린다", async ({ page }) => {
  await mockApi(page);
  await login(page, "/collect");
  await expect(page.getByRole("table").filter({ hasText: "공통 검증 검색" })).toBeVisible();
  const recurring = page.getByRole("table").filter({ hasText: "공통 반복 대상" });
  await expect(recurring).toBeVisible();
  await recurring.getByRole("button", { name: /공통 반복 대상/ }).first().click();
  const detail = page.getByRole("dialog");
  await expect(detail.getByRole("table").filter({ hasText: "공통 수집 영상" })).toBeVisible();
  // C10 FocusScope: 패널 자체에서 역방향 Tab을 시작해도 모달의 마지막 항목으로 순환한다.
  await detail.focus();
  await expect(detail).toBeFocused();
  await page.keyboard.press("Shift+Tab");
  await expect(detail.getByRole("button", { name: "닫기", exact: true }).last()).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(detail).toHaveCount(0);
  await page.goto("/jobs/common-ui-run");
  await expect(page.getByRole("table").filter({ hasText: "검증 추출 장소" })).toBeVisible();
});


test("후보 전환은 이전 후보의 편집 초안과 확정 가능 상태를 함께 초기화한다", async ({ page }) => {
  await mockApi(page);
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  await login(page, "/review");
  await page.getByRole("button", { name: "목록/관리", exact: true }).click();
  const name = page.getByRole("textbox", { name: "확정 장소명", exact: true });
  const latitude = page.getByRole("textbox", { name: "위도", exact: true });
  await expect(name).toBeVisible();
  await name.fill("첫 후보의 미저장 초안");
  await latitude.fill("37.5");
  await page.getByRole("textbox", { name: "경도", exact: true }).fill("127");
  const second = page.getByRole("row").filter({ hasText: "검증 장소 2" });
  await second.focus();
  await second.press("Enter");
  await expect(second).toHaveAttribute("aria-selected", "true");
  await expect(name).toHaveValue("");
  await expect(latitude).toHaveValue("");
  const first = page.getByRole("row").filter({ hasText: "검증 장소 1" });
  await first.focus();
  await first.press("Enter");
  await expect(name).toHaveValue("");
  expect(errors).toEqual([]);
});

test("장소 deep link는 데스크톱 모달과 모바일 상세 경로를 구분한다", async ({ page, browser }) => {
  await mockApi(page);
  await login(page, "/");
  await page.goto("/?place=7");
  await expect(page.getByRole("dialog", { name: "장소 상세" })).toBeVisible();
  await expect(page).toHaveURL(/\/?\?place=7$/);
  await page.keyboard.press("Escape");
  await expect.poll(() => new URL(page.url()).searchParams.has("place")).toBe(false);
  const context = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  const mobile = await context.newPage();
  await mockApi(mobile);
  await login(mobile, "/");
  await mobile.goto("/?place=7");
  await expect(mobile).toHaveURL(/\/place\/7$/);
  await context.close();
});

// 공통 Radix Dialog는 DialogTrigger로만 focus를 돌려준다. trigger 없이 state로 여는 대화상자도
// 닫힌 뒤 연 버튼으로 돌아와야 키보드 사용자가 위치를 잃지 않는다.
test("trigger 없는 장소 상세·검수 단축키 대화상자는 닫힌 뒤 연 버튼으로 focus를 돌려준다", async ({ page }) => {
  await mockApi(page);
  await login(page, "/");
  const list = page.getByRole("region", { name: "장소 목록", exact: true });
  const detail = list.getByRole("button", { name: "키 없는 지도 검증 장소 2 상세", exact: true });
  await detail.click();
  await expect(page.getByRole("dialog", { name: "장소 상세" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(detail).toBeFocused();

  await page.goto("/review");
  const help = page.getByRole("button", { name: "검수 단축키 도움말", exact: true });
  await help.click();
  await expect(page.getByRole("dialog", { name: "검수 단축키", exact: true })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(help).toBeFocused();

  // 행의 첫 button은 내보내기 체크박스다 — 장소 선택 버튼(aria-pressed)과 구분되는지 함께 고정한다.
  await page.goto("/");
  const row = list.locator("div[data-selected]").nth(1);
  await expect(row).toHaveAttribute("data-selected", "false");
  await row.locator("button[aria-pressed]").click();
  await expect(row).toHaveAttribute("data-selected", "true");
  await expect(row.getByRole("checkbox")).not.toBeChecked();
});

test("기존 사이드바 숫자 저장값을 복원하고 토글·재로드를 구독한다", async ({ page }) => {
  await mockApi(page);
  await login(page, "/jobs");
  await page.evaluate(() => localStorage.setItem("kor-travel-concierge:sidebar-collapsed", "1"));
  await page.reload();
  const toggle = page.getByRole("button", { name: /좌측 메뉴 (펼치기|접기)/ });
  await expect(toggle).toHaveAttribute("aria-expanded", "false");
  await page.getByRole("button", { name: "좌측 메뉴 펼치기" }).click();
  await expect(toggle).toHaveAttribute("aria-expanded", "true");
  await expect.poll(() => page.evaluate(() => localStorage.getItem("kor-travel-concierge:sidebar-collapsed"))).toBe("0");
  await page.reload();
  await expect(toggle).toHaveAttribute("aria-expanded", "true");
});

test("viewport 고정은 lg 이상에만 적용하고 모바일 하단 입력은 문서 스크롤로 도달한다", async ({ browser }) => {
  for (const width of [375, 768, 1023, 1024]) {
    const context = await browser.newContext({ viewport: { width, height: 600 } });
    try {
      const page = await context.newPage();
      await mockApi(page);
      await login(page, "/");
      const main = page.locator("#main-content");
      // 로그인 직후 URL만 바뀌고 셸이 아직 숨겨져 있을 수 있어 실제 결과 마커를 기다린다.
      await expect(main.getByRole("button", { name: "2번 키 없는 지도 검증 장소 2 선택", exact: true })).toBeVisible();
      // 실제 셸/CSS에서 지도·목록의 두 22rem 모바일 스택과 하단 입력 높이를 재현한다.
      await main.evaluate(element => {
        const fixture = document.createElement("div");
        for (const label of ["지도 높이", "목록 높이"]) {
          const section = document.createElement("section");
          section.style.minHeight = "22rem";
          section.textContent = label;
          fixture.append(section);
        }
        const input = document.createElement("input");
        input.setAttribute("aria-label", "하단 회귀 입력");
        fixture.append(input);
        element.replaceChildren(fixture);
      });
      const geometry = await main.evaluate(element => ({
        documentHeight: document.scrollingElement!.scrollHeight,
        viewportHeight: window.innerHeight,
        mainOverflow: getComputedStyle(element).overflowY,
        shellHeight: element.closest('[data-slot="admin-shell"]')!.getBoundingClientRect().height,
      }));
      if (width < 1024) {
        expect(geometry.documentHeight).toBeGreaterThan(geometry.viewportHeight);
        expect(geometry.mainOverflow).toBe("visible");
        const input = page.getByRole("textbox", { name: "하단 회귀 입력" });
        await input.scrollIntoViewIfNeeded();
        await expect(input).toBeInViewport();
        await input.click();
        await input.fill("하단 입력 가능");
        await expect(input).toBeFocused();
        await expect(input).toHaveValue("하단 입력 가능");
        expect(await page.evaluate(() => window.scrollY)).toBeGreaterThan(0);
      } else {
        expect(geometry.shellHeight).toBe(geometry.viewportHeight);
        expect(geometry.documentHeight).toBeLessThanOrEqual(geometry.viewportHeight);
        expect(geometry.mainOverflow).toBe("hidden");
      }
    } finally {
      await context.close();
    }
  }
});

const SHELL_PAGES = [
  { path: "/", heading: "홈", description: "수집해 확정한 장소 목록과 지도" },
  { path: "/collect", heading: "수집 파이프라인 - 수집" },
  { path: "/jobs", heading: "수집 파이프라인 - 작업" },
  { path: "/jobs/common-ui-run", heading: "수집 파이프라인 - 작업 상세", description: "작업 ID common-ui-run" },
  { path: "/review", heading: "검수 - 검수 큐", description: "2/2개 불러옴" },
  { path: "/place/7", heading: "운영 - 장소 상세" },
] as const;

for (const width of [1280, 390]) {
  test(`상단 바는 한 줄 "영역 - 페이지" 제목과 작은 설명만 둔다 ${width}`, async ({ browser }) => {
    const context = await browser.newContext({ viewport: { width, height: 844 } });
    const page = await context.newPage();
    const errors: string[] = [];
    page.on("pageerror", error => errors.push(error.message));
    await mockApi(page);
    await login(page, "/jobs");
    for (const entry of SHELL_PAGES) {
      await page.goto(entry.path);
      const header = page.locator('[data-slot="admin-shell-header"]');
      const h1 = page.getByRole("heading", { level: 1 });
      await expect(h1, `${entry.path} h1 (pageerror: ${errors.join(" / ")})`).toHaveCount(1);
      await expect(h1).toHaveAccessibleName(entry.heading);
      await expect(h1).toHaveAttribute("title", entry.heading);
      // 앱 설명 문구(예: Admin UI)와 별도 영역 줄을 두지 않는다.
      await expect(header).not.toContainText("Admin UI");
      await expect(header).not.toContainText("Travel Concierge");
      await expect(header).not.toContainText("tca");
      if ("description" in entry) {
        const description = header.locator('[data-slot="admin-shell-description"]');
        await expect(description).toHaveText(entry.description);
        if (width >= 1024) expect(await description.evaluate(el => el.clientWidth)).toBeGreaterThanOrEqual(80);
        expect(await description.evaluate(el => parseFloat(getComputedStyle(el).fontSize))).toBeLessThan(
          await h1.evaluate(el => parseFloat(getComputedStyle(el).fontSize)),
        );
      }
      const box = await expectAdminShellHeader(header);
      expect(box.y).toBe(0);
      await expectAdminShellWidth(page, { tolerance: 1 });
    }
    // 로그인 화면에는 셸이 없다. 로그인한 채로 열면 첫 화면으로 보내므로 쿠키를 지우고 연다.
    await context.clearCookies();
    await page.goto("/login");
    await expect(page.locator('[data-slot="admin-shell"]')).toHaveCount(0);
    await context.close();
  });
}

for (const width of [390, 1100, 1440]) {
  test("로그인 화면과 메뉴가 같은 색을 쓰고 첫 메뉴는 홈이다 " + width, async ({ page }, info) => {
    await page.setViewportSize({ width, height: 900 });
    await page.emulateMedia({ reducedMotion: "reduce" });
    await mockApi(page);
    const color = (target: ReturnType<Page["locator"]>) => target.evaluate(el => getComputedStyle(el).backgroundColor);
    await page.goto("/login");
    const submit = page.getByRole("button", { name: "로그인", exact: true });
    await expect(submit).toHaveAttribute("data-kt-service", "concierge");
    await expect(page.getByText("Travel Concierge", { exact: true }).filter({ visible: true })).toBeVisible();
    const loginColor = await color(submit);
    await expectAdminShellWidth(page, { tolerance: 1 });
    await page.screenshot({ path: info.outputPath(`login-${width}.png`) });

    await login(page, "/");
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("홈");
    const description = page.locator('[data-slot="admin-shell-description"]');
    await expect(description).toHaveText("수집해 확정한 장소 목록과 지도");
    // 가장 좁은 화면에서도 설명이 잘리지 않는다.
    expect(await description.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(0);
    await page.screenshot({ path: info.outputPath(`home-${width}.png`) });
    if (width < 1024) await page.locator('[data-slot="admin-shell-menu-button"]').click();
    const menu = width < 1024 ? page.getByRole("dialog", { name: "주요 메뉴" }) : page.locator('[data-slot="admin-shell-rail"]');
    const first = menu.locator('[data-slot="app-menu-link"]').first();
    await expect(first).toHaveText("홈");
    await expect(first).toHaveAttribute("aria-current", "page");
    // 이름이 정해진 항목까지 모두 아이콘이 있다.
    const links = menu.locator('[data-slot="app-menu-link"]');
    await expect(links.locator("svg")).toHaveCount(await links.count());
    expect(await color(menu)).toBe(loginColor);
    await page.screenshot({ path: info.outputPath(`menu-${width}.png`) });
  });
}

for (const width of [390, 1024, 1100, 1280, 1440]) {
  test("홈 목록은 어느 폭에서도 장소 이름과 고르기를 다 보인다 " + width, async ({ page }, info) => {
    await page.setViewportSize({ width, height: 900 });
    await mockApi(page);
    // 운영에서 볼 만한 긴 이름, 긴 분류, 네 자리 개수. 띄어쓰기가 없는 이름도 줄을 바꿔 다 보여야 한다.
    const names = [
      "경복궁", "국립중앙박물관 어린이박물관과 상설전시관 뒤뜰 산책길",
      "아주긴이름이띄어쓰기없이이어지는전통시장먹자골목원조할머니손칼국수본점",
    ];
    const items = names.map((name, index) => ({
      ...places[0], place_id: 21 + index, name, category: index ? "문화시설·박물관·미술관" : "고궁", mention_count: 128,
      lon: 126.97 + index / 100, road_address: "서울특별시 종로구 사직로 161 (세종로)",
    }));
    await page.route(/\/api\/v1\/destinations(\?|$)/, route => route.fulfill({
      json: { ...envelope(items), total: 1234, has_more: true, next_cursor: "next" },
    }));
    await login(page, "/");
    const list = page.getByRole("region", { name: "장소 목록", exact: true });
    for (const name of names) {
      const text = list.getByText(name, { exact: true });
      await text.scrollIntoViewIfNeeded();
      // 말줄임이나 가려짐 없이 줄 안에 글자가 모두 있다.
      expect(await text.evaluate(el => {
        const row = el.closest("[data-selected]")!.getBoundingClientRect();
        const range = document.createRange();
        range.selectNodeContents(el);
        const rects = [...range.getClientRects()];
        return el.scrollWidth <= el.clientWidth || getComputedStyle(el).display === "inline"
          ? rects.length > 0 && rects.every(box => box.width > 0 && box.left >= row.left && box.right <= row.right)
          : false;
      }), name).toBe(true);
    }
    // 제목은 한 줄이고, 고르기와 단추의 글자는 잘리지 않는다.
    const title = list.getByRole("heading", { name: "장소", exact: true });
    expect(await title.evaluate(el => {
      const range = document.createRange();
      range.selectNodeContents(el);
      return new Set([...range.getClientRects()].map(box => Math.round(box.top))).size;
    })).toBe(1);
    const controls = list.locator('[data-slot="select-trigger"], [data-slot="select-value"], [data-slot="select-value"] span, button:not([data-selected] button)');
    expect(await controls.evaluateAll(nodes => nodes.filter(el => el.scrollWidth > el.clientWidth + 1 && getComputedStyle(el).display !== "inline")
      .map(el => el.textContent))).toEqual([]);
    expect(await list.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(0);
    await expectAdminShellWidth(page, { tolerance: 1 });
    await page.evaluate(() => window.scrollTo(0, 0));
    if (width < 1024) await list.scrollIntoViewIfNeeded();
    await page.screenshot({ path: info.outputPath(`home-list-${width}.png`), fullPage: width < 1024 });
  });
}

for (const width of [390, 1100]) {
  test("홈 고르기에서 고른 긴 값은 title과 펼친 목록에서 다 보인다 " + width, async ({ page }, info) => {
    await page.setViewportSize({ width, height: 900 });
    await mockApi(page);
    const category = "문화시설·박물관·미술관·전시관·기념관·공연장과 그 주변 산책길";
    const district = "경상남도 창원시 마산합포구 구산면 해양드라마세트장 주변";
    const channel = "우리나라 구석구석 시장과 골목을 천천히 걷는 여행 이야기 채널";
    await page.route("**/api/v1/destinations/facets", route => route.fulfill({ json: {
      channels: [{ id: "channel", title: channel, place_count: 12 }], playlists: [], keywords: [],
      categories: [{ value: category, place_count: 12 }], districts: [{ value: "48125", label: district, place_count: 12 }],
    } }));
    await login(page, "/");
    const list = page.getByRole("region", { name: "장소 목록", exact: true });
    const pick = async (label: string, value: string, title = value) => {
      const trigger = list.getByRole("combobox", { name: label, exact: true });
      await expect(trigger).not.toHaveAttribute("title");
      await trigger.click();
      const option = page.getByRole("option", { name: `${value} (12)`, exact: true });
      await expect(option).toBeVisible();
      // 펼친 목록에서는 글자가 화면과 목록 밖으로 나가지 않는다.
      expect(await option.evaluate(el => {
        const box = el.closest('[data-slot="select-content"]')!.getBoundingClientRect();
        const range = document.createRange();
        range.selectNodeContents(el);
        return [...range.getClientRects()].every(rect => rect.left >= Math.max(0, box.left) && rect.right <= Math.min(innerWidth, box.right));
      }), label).toBe(true);
      await page.screenshot({ path: info.outputPath(`home-pick-${width}-${label.replaceAll(" ", "-")}.png`) });
      await option.click();
      await expect(trigger).toHaveAttribute("title", title);
      // 칸보다 긴 값은 글자 중간에서 끊지 않고 말줄임표로 줄인다.
      const shown = trigger.locator('[data-slot="select-value"] span');
      await expect(shown).toHaveText(title);
      expect(await shown.evaluate(el => [getComputedStyle(el).textOverflow, el.scrollWidth > el.clientWidth])).toEqual(["ellipsis", true]);
    };
    await pick("카테고리 필터", category);
    await pick("시군구 필터", district);
    await list.getByRole("combobox", { name: "결과 그룹 기준", exact: true }).click();
    await page.getByRole("option", { name: "유튜버별", exact: true }).click();
    await pick("그룹 값 선택", channel, `${channel} (12)`);
    await page.screenshot({ path: info.outputPath(`home-picked-${width}.png`) });
    expect(await list.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(0);
    await expectAdminShellWidth(page, { tolerance: 1 });
  });
}

test("모바일 메뉴는 좌측 drawer로 열리고 Esc·이동으로 닫히며 포커스를 돌려준다", async ({ browser }) => {
  // 슬라이드 애니메이션 중간 좌표를 재지 않도록 움직임을 줄인다.
  const context = await browser.newContext({ viewport: { width: 390, height: 844 }, reducedMotion: "reduce" });
  const page = await context.newPage();
  await mockApi(page);
  await login(page, "/jobs");
  const { menuButton } = await expectAdminShellNavigation(page, "mobile");
  await expect(page.getByRole("button", { name: "메뉴 열기", exact: true })).toBeVisible();
  await expect(menuButton).toHaveAttribute("aria-expanded", "false");
  await menuButton.click();
  const drawer = page.getByRole("dialog", { name: "주요 메뉴" });
  await expect(drawer).toBeVisible();
  await expect(menuButton).toHaveAttribute("aria-expanded", "true");
  await expectAdminDrawerLeft(drawer);
  await expect(drawer.getByRole("link", { name: "작업", exact: true })).toHaveAttribute("aria-current", "page");
  await expect(drawer.getByRole("button", { name: "로그아웃", exact: true })).toBeVisible();
  await page.keyboard.press("Escape");
  await expectAdminDrawerClosed(drawer, "absent", menuButton);
  // 셸은 레이아웃에서 한 번만 그린다. 이동 뒤에도 같은 DOM 노드인지 표식으로 확인한다.
  await page.locator('[data-slot="admin-shell"]').evaluate(el => { (el as HTMLElement & { __shellMarker?: string }).__shellMarker = "persist"; });
  await page.locator("#main-content").evaluate(el => { (el as HTMLElement & { __mainMarker?: string }).__mainMarker = "persist"; });
  await menuButton.click();
  await drawer.getByRole("link", { name: "수집", exact: true }).click();
  await expect(page).toHaveURL(/\/collect$/);
  await expectAdminDrawerClosed(drawer, "absent");
  await expect(page.getByRole("heading", { level: 1 })).toHaveAccessibleName("수집 파이프라인 - 수집");
  await expect(page.locator("#main-content")).toBeFocused();
  expect(await page.locator('[data-slot="admin-shell"]').evaluate(el => (el as HTMLElement & { __shellMarker?: string }).__shellMarker)).toBe("persist");
  expect(await page.locator("#main-content").evaluate(el => (el as HTMLElement & { __mainMarker?: string }).__mainMarker)).toBe("persist");
  // 다음 drawer 이동에서도 같은 셸이 본문으로 포커스를 보낸다.
  await menuButton.click();
  await drawer.getByRole("link", { name: "작업", exact: true }).click();
  await expect(page).toHaveURL(/\/jobs$/);
  await expectAdminDrawerClosed(drawer, "absent");
  await expect(page.getByRole("heading", { level: 1 })).toHaveAccessibleName("수집 파이프라인 - 작업");
  await expect(page.locator("#main-content")).toBeFocused();
  expect(await page.locator('[data-slot="admin-shell"]').evaluate(el => (el as HTMLElement & { __shellMarker?: string }).__shellMarker)).toBe("persist");
  await page.goBack();
  await expect(page).toHaveURL(/\/collect$/);
  // 이전 경로로 돌아와도 drawer가 다시 열리지 않는다.
  await page.goBack();
  await expect(page).toHaveURL(/\/jobs$/);
  await expectAdminDrawerClosed(drawer, "absent");
  await context.close();
});

test("데스크톱은 drawer 없이 좌측 rail을 쓴다", async ({ browser }) => {
  const context = await browser.newContext({ viewport: { width: 1280, height: 800 } });
  const page = await context.newPage();
  await mockApi(page);
  await login(page, "/jobs");
  const { rail } = await expectAdminShellNavigation(page, "desktop");
  expect((await rail.boundingBox())?.x).toBe(0);
  await expect(rail.getByRole("button", { name: "로그아웃", exact: true })).toBeVisible();
  // rail을 접은 채 이동해도 셸이 다시 마운트되지 않고 접힘·표식이 유지된다.
  await rail.getByRole("button", { name: "좌측 메뉴 접기" }).click();
  await expect(rail).toHaveAttribute("data-collapsed", "true");
  await rail.evaluate(el => { (el as HTMLElement & { __railMarker?: string }).__railMarker = "persist"; });
  await rail.getByRole("link", { name: "수집" }).click();
  await expect(page).toHaveURL(/\/collect$/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveAccessibleName("수집 파이프라인 - 수집");
  await expect(rail).toHaveAttribute("data-collapsed", "true");
  expect(await rail.evaluate(el => (el as HTMLElement & { __railMarker?: string }).__railMarker)).toBe("persist");
  await context.close();
});

test("identity 응답에 roles가 없으면 셸·로그아웃은 두고 권한 확인 불가 안내를 보인다(Common AC-17)", async ({ browser }) => {
  const context = await browser.newContext({ viewport: { width: 1280, height: 800 } });
  const page = await context.newPage();
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  const calls = await mockApi(page, { identity: { actor: "test-operator" } });
  await login(page, "/jobs");
  const { rail } = await expectAdminShellNavigation(page, "desktop");
  await expect(rail.locator("[data-slot=admin-identity-roles]")).toContainText("권한 확인 불가");
  await expect(rail.getByRole("button", { name: "로그아웃", exact: true })).toBeVisible();
  const notice = page.getByTestId("concierge-admin-roles-notice");
  await expect(notice).toHaveAttribute("role", "alert");
  await expect(page.getByRole("table").filter({ hasText: "공통 검증 검색" })).toBeVisible();
  const before = calls.filter(call => call === "GET /api/v1/admin/me").length;
  await notice.getByRole("button", { name: "다시 시도" }).click();
  await expect.poll(() => calls.filter(call => call === "GET /api/v1/admin/me").length).toBeGreaterThan(before);
  expect(errors).toEqual([]);
  await context.close();
});

test("검수에서 홈으로 메뉴 이동하면 장소 목록이 로딩 중에 멈추지 않는다", async ({ browser }) => {
  const context = await browser.newContext({ viewport: { width: 1280, height: 800 } });
  const page = await context.newPage();
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  const calls = await mockApi(page);
  await login(page, "/review");
  await expect(page.getByRole("heading", { level: 1 })).toHaveAccessibleName(/검수/);
  await page.getByRole("navigation").getByRole("link", { name: "홈", exact: true }).click();
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByText("키 없는 지도 검증 장소 1").first()).toBeVisible();
  await expect(page.getByText("로딩 중", { exact: true })).toHaveCount(0);
  expect(calls.filter(call => call === "GET /api/v1/destinations").length).toBeGreaterThan(0);
  expect(errors).toEqual([]);
  await context.close();
});

type ButtonStyle = {
  border: string; shadow: string; outlineStyle: string; outlineWidth: string;
  outlineOffset: string; outlineColor: string; focusColor: string; focusVisible: boolean;
};
async function buttonStyle(target: Locator): Promise<ButtonStyle> {
  return target.evaluate(el => {
    const style = getComputedStyle(el);
    const probe = document.createElement("span");
    probe.style.color = "var(--kt-focus)";
    // 셸 안의 --kt-focus 재정의를 그대로 받도록 대상 옆에서 잰다.
    (el.parentElement ?? document.body).append(probe);
    const focusColor = getComputedStyle(probe).color;
    probe.remove();
    return {
      border: ["Top", "Right", "Bottom", "Left"].map(side => style.getPropertyValue(`border-${side.toLowerCase()}-width`)).join(" "),
      shadow: style.boxShadow, outlineStyle: style.outlineStyle, outlineWidth: style.outlineWidth,
      outlineOffset: style.outlineOffset, outlineColor: style.outlineColor, focusColor,
      focusVisible: el.matches(":focus-visible"),
    };
  });
}
async function tabTo(page: Page, target: Locator) {
  const handle = await target.elementHandle();
  // 매번 문서 처음(skip link)부터 Tab을 시작한다.
  await page.locator('[data-slot="admin-shell-skip-link"]').focus();
  for (let index = 0; index < 150; index += 1) {
    await page.keyboard.press("Tab");
    if (await handle!.evaluate(el => document.activeElement === el)) return;
  }
  throw new Error("Tab으로 대상 버튼에 도달하지 못했습니다.");
}
async function snap(page: Page, target: Locator, path: string) {
  const box = await target.boundingBox();
  if (!box) return;
  const pad = 8;
  await page.screenshot({ path, clip: { x: Math.max(0, box.x - pad), y: Math.max(0, box.y - pad), width: box.width + pad * 2, height: box.height + pad * 2 } });
}

for (const width of [1280, 390]) {
  test(`버튼 변형별 포커스 outline은 하나이고 hover·active·disabled에서 테두리가 굵어지지 않는다 ${width}`, async ({ browser }, info) => {
    test.setTimeout(180_000);
    const context = await browser.newContext({ viewport: { width, height: 900 } });
    const page = await context.newPage();
    await mockApi(page);
    await login(page, "/jobs");
    const seen = new Set<string>();
    for (const path of ["/jobs/common-ui-run", "/collect", "/review", "/jobs"]) {
      await page.goto(path);
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      // 목록 polling 때문에 networkidle은 오지 않는다. 버튼이 그려질 때까지만 기다린다.
      await expect(page.locator('main [data-slot="button"]:visible').first()).toBeVisible();
      // 작업 상세는 실행 데이터가 온 뒤 본문 첫 줄에 재실행·삭제(destructive)가 그려진다.
      if (path === "/jobs/common-ui-run") await expect(page.locator('main [data-variant="destructive"]:visible').first()).toBeVisible();
      // 확인 대화상자 트리거(asChild)는 data-slot이 바뀌므로 data-variant로 고른다.
      const buttons = page.locator('main button[data-variant]:visible:not([disabled]), header button[data-variant]:visible:not([disabled]), [role="group"][aria-label="검수 화면 모드"] > button:visible:not([disabled])');
      const variants = await buttons.evaluateAll(nodes => nodes.map(node => node.getAttribute("data-variant") ?? "toggle"));
      for (const variant of [...new Set(variants)]) {
        if (seen.has(variant)) continue;
        seen.add(variant);
        const name = `${width}-${variant}`;
        // disabled로 바꿔도 같은 요소를 가리키도록 표식으로 고정한다.
        await buttons.and(page.locator(variant === "toggle" ? '[role="group"][aria-label="검수 화면 모드"] > button' : `[data-variant="${variant}"]`)).first().evaluate((el, id) => el.setAttribute("data-e2e-probe", id), name);
        const target = page.locator(`[data-e2e-probe="${name}"]`);
        await target.scrollIntoViewIfNeeded();
        await page.mouse.move(0, 0);
        const rest = await buttonStyle(target);
        await snap(page, target, info.outputPath(`${name}-1-rest.png`));
        await target.hover();
        const hover = await buttonStyle(target);
        expect(hover.border, `${name} hover border`).toBe(rest.border);
        expect(hover.outlineStyle, `${name} hover outline`).toBe("none");
        await snap(page, target, info.outputPath(`${name}-2-hover.png`));
        await page.mouse.move(0, 0);
        await tabTo(page, target);
        const focus = await buttonStyle(target);
        expect(focus.focusVisible, `${name} :focus-visible`).toBe(true);
        expect(focus.outlineStyle, `${name} focus outline style`).toBe("solid");
        expect(focus.outlineWidth, `${name} focus outline width`).toBe("2px");
        expect(focus.outlineOffset, `${name} focus outline offset`).toBe("2px");
        expect(focus.outlineColor, `${name} focus outline color`).toBe(focus.focusColor);
        expect(focus.border, `${name} focus border`).toBe(rest.border);
        expect(focus.shadow, `${name} focus ring`).toBe(rest.shadow);
        await snap(page, target, info.outputPath(`${name}-3-focus.png`));
        const before = await target.boundingBox();
        await target.hover();
        await page.mouse.down();
        const active = await buttonStyle(target);
        const pressed = await target.boundingBox();
        await snap(page, target, info.outputPath(`${name}-4-active.png`));
        // 클릭을 일으키지 않도록 대상 밖에서 버튼을 뗀다.
        await page.mouse.move(0, 0);
        await page.mouse.up();
        expect(active.border, `${name} active border`).toBe(rest.border);
        expect(active.shadow, `${name} active ring`).toBe(rest.shadow);
        expect(Math.abs((pressed?.y ?? 0) - (before?.y ?? 0)), `${name} active 이동`).toBeLessThanOrEqual(1);
        await target.evaluate(el => { (el as HTMLButtonElement).disabled = true; });
        const disabled = await buttonStyle(target);
        expect(disabled.border, `${name} disabled border`).toBe(rest.border);
        expect(disabled.shadow, `${name} disabled ring`).toBe(rest.shadow);
        await snap(page, target, info.outputPath(`${name}-5-disabled.png`));
        await target.evaluate(el => { (el as HTMLButtonElement).disabled = false; });
      }
    }
    for (const variant of ["default", "outline", "ghost", "destructive"]) expect([...seen], `${width} 확인한 변형`).toContain(variant);
    await context.close();
  });
}

// T-212로 관리자 화면이 요청 시점 렌더링(ƒ)이 되면서, 검색 매개변수를 읽는 본문(useSearchParams)이 서버에서도
// 그려지게 됐다(정적 prerender 때는 가까운 Suspense까지 client 렌더로 넘어갔다). 그 Suspense 경계는 root commit
// 뒤 따로 hydrate되므로, 그 사이 먼저 hydrate된 헤더 JobStatusLink가 같은 queue query를 채우면 본문의 첫 client
// 렌더("불러오는 중" 대신 목록)가 서버 HTML과 달라 React #418이 난다(n150 live e2e /jobs 간헐 실패, 2026-11-26).
// 경쟁 순서는 즉시 응답하는 격리 mock에서 재현되지 않아 계약 자체를 본다: 두 본문은 서버 HTML에 없고(fallback만) hydration 뒤에만 그려진다.
test("검색 매개변수를 읽는 작업·검수 본문은 서버에서 그리지 않고 hydration 뒤에만 그린다", async ({ page }) => {
  await mockApi(page);
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(`${new URL(page.url()).pathname} ${error.message.slice(0, 80)}`));
  await login(page, "/status");
  await page.goto("/jobs", { waitUntil: "domcontentloaded" });
  await expect(page.getByText("진행 중·대기 작업과 종료된 작업 이력을 한 곳에서 관리합니다.")).toBeVisible();
  await page.goto("/review", { waitUntil: "domcontentloaded" });
  await expect(page.getByRole("button", { name: "목록/관리", exact: true })).toBeVisible();
  const jobsHtml = await (await page.context().request.get("/jobs")).text();
  expect(jobsHtml.includes("진행 중·대기 작업과 종료된 작업 이력을 한 곳에서 관리합니다."), "/jobs 서버 HTML에 본문이 있다").toBe(false);
  const reviewHtml = await (await page.context().request.get("/review")).text();
  expect(reviewHtml.includes("목록/관리"), "/review 서버 HTML에 본문이 있다").toBe(false);
  expect(reviewHtml.includes("검수 큐를 준비하는 중"), "/review 서버 HTML에는 fallback이 있다").toBe(true);
  expect(errors).toEqual([]);
});

test("키 없는 공개 mapStyle은 VWorld 요청 없이 실제 마커와 팝업을 연결한다", async ({ page }) => {
  await mockApi(page);
  const tileRequests: string[] = [];
  const errors: string[] = [];
  page.on("request", request => {
    if (new URL(request.url()).hostname.endsWith("vworld.kr")) tileRequests.push(new URL(request.url()).hostname);
  });
  page.on("pageerror", error => errors.push(error.message));
  await login(page, "/");
  const map = page.getByRole("region", { name: "VWorld 지도", exact: true });
  await expect(map).toHaveAttribute("data-status", "fallback");
  const marker = map.getByRole("button", { name: "2번 키 없는 지도 검증 장소 2 선택", exact: true });
  await expect(marker).toBeVisible();
  await marker.click();
  await expect(map.getByText("키 없는 지도 검증 장소 2", { exact: true })).toBeVisible();
  expect(tileRequests).toEqual([]);
  expect(errors).toEqual([]);
  await expect(map.getByText("VWorld 지도 키 없음", { exact: true })).toBeVisible();
});

// 같은 build를 실행 env(KTC_VWORLD_BROWSER_KEY)만 다르게 띄운 두 번째 격리 UI(playwright.common-ui.config.ts).
const MAP_KEY_UI = "http://127.0.0.1:13120";
// MapLibre가 디코드할 수 있는 1x1 투명 PNG. 실제 VWorld에는 나가지 않는다.
const BLANK_TILE = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==",
  "base64",
);

test("지도 키는 실행 env에서 로그인한 화면으로만 오고 로그인 전 응답에는 없다(T-212)", async ({ browser, playwright }) => {
  const mapKey = process.env.KTC_COMMON_UI_MAP_KEY!;
  expect(mapKey).toMatch(/^ktc-runtime-map-key-/);
  const context = await browser.newContext({ baseURL: MAP_KEY_UI });
  const page = await context.newPage();
  await mockApi(page);
  const tileUrls: string[] = [];
  await page.route("https://api.vworld.kr/**", route => {
    tileUrls.push(route.request().url());
    return route.fulfill({ status: 200, contentType: "image/png", body: BLANK_TILE });
  });
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));

  await login(page, "/");
  const map = page.getByRole("region", { name: "VWorld 지도", exact: true });
  await expect(map).toHaveAttribute("data-status", "vworld");
  await expect(map.getByText("VWorld 지도 키 없음", { exact: true })).toHaveCount(0);
  await expect.poll(() => tileUrls.length).toBeGreaterThan(0);
  // 실행 env의 키가 그대로 타일 URL에 실린다(vworld-map-core WMTS 경로).
  for (const url of tileUrls) expect(url).toContain(`/req/wmts/1.0.0/${mapKey}/Base/`);

  // 키는 인증된 HTML(RSC payload)로만 온다. 로그인 전 응답에는 없다 — 로그인 화면, 인증 redirect, 그리고
  // 동적 segment에 정적 파일 확장자를 붙인 경로(예전 proxy matcher가 인증 없이 관리자 레이아웃을 렌더하던 우회).
  const anonymous = await playwright.request.newContext({ baseURL: MAP_KEY_UI });
  try {
    const loginPage = await anonymous.get("/login");
    expect(loginPage.status()).toBe(200);
    expect((await loginPage.text()).includes(mapKey)).toBe(false);
    for (const path of ["/", "/review", "/place/x.png", "/place/1.js", "/review/1.css", "/jobs/a.map", "/review/1.svg", "/place/1.ico"]) {
      const response = await anonymous.get(path, { maxRedirects: 0 });
      expect(response.status(), `${path}는 로그인으로 보내야 한다`).toBe(307);
      expect(new URL(response.headers()["location"] ?? "", MAP_KEY_UI).pathname, path).toBe("/login");
      expect((await response.text()).includes(mapKey), `${path} 응답에 지도 키`).toBe(false);
    }
  } finally {
    await anonymous.dispose();
  }
  expect(errors).toEqual([]);
  await context.close();
});

for (const [width, touch] of [[390, false], [1440, false], [1440, true]] as const) {
  test(`인바운드 요청 JSON과 같은 요청의 타임라인 ${width}${touch ? " 터치" : ""}`, async ({ browser }) => {
    const context = await browser.newContext({ viewport: { width, height: 900 }, hasTouch: touch, isMobile: touch });
    const page = await context.newPage();
    await mockApi(page);
    const requestId = "77777777-2222-4333-8444-555555555555";
    const at = "2026-12-14T09:00:00+09:00";
    const meta = { request_id: requestId, duration_ms: 1, generated_at: at };
    const ops = "**/api/v1/admin/ops";
    await page.route(ops + "/capabilities", route => route.fulfill({
      json: { data: { capabilities: ["calls", "logs"], actions: [], topics: [] }, meta },
    }));
    await page.route(ops + "/calls/outbound", route => route.fulfill({
      json: { data: { targets: [], window_from: "2026-12-13T09:00:00+09:00", window_to: at }, meta },
    }));
    await page.route(ops + "/calls/inbound?*", route => route.fulfill({
      json: {
        data: { items: [{
          request_log_id: "request-row-1", request_id: requestId, at, method: "GET",
          route: "/api/v1/runs?key=private-query#private-fragment", status: 200, duration_ms: 12,
          actor: "private-actor", client: "private-client", body: "private-body",
        }] },
        meta: { ...meta, page: { next_cursor: null, page_size: 50 } },
      },
    }));
    await page.route(ops + "/timeline/" + requestId + "?*", route => {
      expect(new URL(route.request().url()).searchParams.get("local_only")).toBe("true");
      return route.fulfill({
        json: {
          data: { request_id: requestId, items: [
            { app: "concierge", kind: "request", ref: requestId, at, summary: "Concierge inbound trace" },
          ] },
          meta,
        },
      });
    });
    await login(page, "/");
    await page.goto("/ops?view=calls");
    await page.getByRole("tab", { name: "인바운드 요청", exact: true }).click();
    const href = "/ops?view=timeline&request=" + requestId;
    const link = await expectInboundCall(page, {
      requestId, href, expected: "/api/v1/runs", forbidden: /private-(query|fragment|actor|client|body)/,
    });
    if (touch) {
      // 넓은 터치 화면에서도 손가락으로 누를 만큼 높다.
      const json = page.getByRole("button", { name: `요청 ${requestId} JSON 보기`, exact: true });
      expect((await json.boundingBox())!.height).toBeGreaterThanOrEqual(44);
    }
    await expectCallTimeline(page, link, href, "Concierge inbound trace");
    await context.close();
  });
}

// 서버의 `OpsCollectionList`·`OpsCollectionDetail`과 같은 모양이다(backend/tests/test_collections.py). 값은 가짜다.
function recurringCollection() {
  const hour = 3_600_000;
  const now = Date.now();
  const view = { cron: "", text: "대상마다 다름", notes: ["6시간~7일마다"] };
  const started = new Date(now - 2 * hour).toISOString();
  return {
    schedule: "recurring_sources", label: "반복 수집", kind: "place", kind_label: "장소",
    provides: "등록한 검색어, 채널, 재생목록, 영상에서 새 영상과 그 안의 장소",
    current: view, default: view, recommended: { ...view, reason: "대상마다 앱에서 정합니다.", decided_by_owner: false },
    matches_recommended: true, seasonal: false, cadence: null, enabled: true, next_run_at: null, next_run_may_skip: false,
    last_run: { run_id: "77777777-2222-4333-8444-555555555555", status: "SUCCESS", started_at: started, seconds: 960 },
    last_load: {
      run_id: "77777777-2222-4333-8444-555555555555", started_at: started, seconds: 960, finished: true, cpu_seconds: 310,
      peak_rss_bytes: 734_003_200, read_bytes: 52_428_800, write_bytes: 209_715_200, db_active_seconds: 12, db_lock_seconds: 0,
      db_read_bytes: 1_048_576, db_wal_bytes: 4_194_304, together: 2, unusual: [],
    },
    crowded_runs: null, crowd: null, often: null, recent_together: 2,
    targets: {
      count: 24, due: 2, min_interval_seconds: 21_600, max_interval_seconds: 604_800,
      next_check_at: new Date(now + 5 * hour).toISOString(),
    },
    edit: { editable: [], locked_reason: "대상마다 앱에서 정하는 간격", min_interval_seconds: null, max_interval_seconds: null },
    revision: 0, applied: true, problem: null, allowed_actions: [],
  };
}

for (const width of [390, 1100, 1440]) {
  test("반복 수집은 수집 일정에서 보기만 한다 " + width, async ({ page }, info) => {
    await page.setViewportSize({ width, height: 900 });
    await mockApi(page);
    const errors: string[] = [];
    page.on("pageerror", error => errors.push(error.message));
    const meta = { request_id: "r", duration_ms: 1, generated_at: new Date().toISOString() };
    const ops = "**/api/v1/admin/ops";
    const item = recurringCollection();
    await page.route(ops + "/capabilities", route => route.fulfill({
      json: { data: { capabilities: ["dagster", "collections"], actions: [], topics: [] }, meta },
    }));
    await page.route(ops + "/collections", route => route.fulfill({ json: { data: { items: [item] }, meta } }));
    await page.route(ops + "/collections/" + item.schedule, route => route.fulfill({ json: {
      data: {
        collection: item, calls_yesterday: null, recommended_crowded_runs: null, loads: [item.last_load], usual: [], changes: [],
        about: {
          source: "YouTube", source_update: "대상마다 다름", terms: "YouTube API 서비스 약관", to_confirm: ["quota"],
          apply: { state: "url", url: "https://console.cloud.google.com/apis/library/youtube.googleapis.com" },
          docs: { state: "url", url: "https://developers.google.com/youtube/v3/getting-started" },
          quota: { state: "to_confirm", daily_limit: null, daily_share: null },
        },
      }, meta,
    } }));
    const fits = async () => {
      expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(1);
      // 표의 마지막 칸까지 가로로 밀지 않고 보인다.
      const hidden = await page.locator("main [data-slot=table-container]").evaluateAll(nodes =>
        nodes.map(node => node.scrollWidth - node.clientWidth));
      expect(hidden.filter(gap => gap > 1)).toEqual([]);
    };
    await login(page, "/ops/collections");
    const main = page.getByRole("main");
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("수집 파이프라인 - 수집 일정");
    await expect(main.getByText("6시간~7일마다").filter({ visible: true }).first()).toBeVisible();
    await expect(main.getByText(/24/).filter({ visible: true }).first()).toBeVisible();
    await expect(main.getByRole("button", { name: /바꾸기/ })).toHaveCount(0);
    await fits();
    await page.screenshot({ path: info.outputPath(`collections-list-${width}.png`), fullPage: true });
    // 좁은 화면과 메뉴가 보이는 중간 폭에서는 표 대신 카드로 보인다.
    await expect(main.getByRole("table").filter({ visible: true })).toHaveCount(width === 1440 ? 1 : 0);
    if (width >= 1024) {
      await expect(page.locator('[data-slot="app-menu-link"][aria-current="page"]')).toHaveText("수집 일정");
    }
    await main.getByRole("link", { name: "반복 수집" }).filter({ visible: true }).click();
    await expect(page).toHaveURL(/\/ops\/collections\/recurring_sources$/);
    await expect(main.getByText("YouTube API 서비스 약관")).toBeVisible();
    await expect(main.getByRole("button", { name: /바꾸기/ })).toHaveCount(0);
    await fits();
    await page.screenshot({ path: info.outputPath(`collections-detail-${width}.png`), fullPage: true });
    expect(errors).toEqual([]);
  });
}

async function openReviewSearch(page: Page) {
  await login(page, "/review");
  await page.getByRole("button", { name: "목록/관리", exact: true }).click();
  await expect(page.getByRole("table").filter({ hasText: "검증 장소 1" })).toBeVisible();
  return page.getByRole("textbox", { name: "검수 후보 검색" });
}

test("검수 검색은 한글 조합 후 한 번 제출하고 늦은 목록 응답과 새 입력을 분리한다", async ({ page }) => {
  await mockApi(page);
  const queries: string[] = [];
  const first = "검증 장소 1";
  const second = "검증 장소 2";
  let release!: () => void;
  const gate = new Promise<void>(resolve => { release = resolve; });
  await page.route("**/api/v1/destinations/unmatched?*", async route => {
    const params = new URL(route.request().url()).searchParams;
    const q = params.get("q") ?? "";
    if (q && !params.has("newer_than_id")) {
      queries.push(q);
      if (q === first) await gate;
    }
    const items = candidates.filter(item => item.ai_place_name?.includes(q));
    await route.fulfill({ json: { ...envelope(items), newest_id: items.at(-1)?.id ?? 0 } });
  });
  const input = await openReviewSearch(page);
  const node = await input.elementHandle();
  const currentQuery = () => new URL(page.url()).searchParams.get("q");
  await expect(input).toHaveAttribute("maxlength", "255");
  await input.focus();
  await input.dispatchEvent("compositionstart");
  await input.fill("검증 장");
  await page.waitForTimeout(500);
  expect(queries).toEqual([]);
  expect(currentQuery()).toBeNull();
  await input.fill("  " + first + " ");
  await input.dispatchEvent("compositionend", { data: first });
  const lateResponse = page.waitForResponse(response => {
    const url = new URL(response.url());
    return url.pathname === "/api/v1/destinations/unmatched" && url.searchParams.get("q") === first;
  });
  try {
    await expect.poll(() => queries).toEqual([first]);
    expect(currentQuery()).toBe(first);
    await input.fill(second);
    await expect.poll(() => queries).toEqual([first, second]);
    await expect(page.getByRole("table").filter({ hasText: first })).toHaveCount(0);
    await expect(page.getByRole("table").filter({ hasText: second })).toBeVisible();
    await input.dispatchEvent("compositionstart");
    await input.fill("새 초안");
  } finally {
    release();
  }
  await (await lateResponse).finished();
  await page.waitForTimeout(500);
  expect(queries).toEqual([first, second]);
  expect(currentQuery()).toBe(second);
  await expect(page.getByRole("table").filter({ hasText: second })).toBeVisible();
  await expect(input).toHaveValue("새 초안");
  expect(await node!.evaluate(el => document.activeElement === el)).toBe(true);
});

test("검수 검색은 빈 q의 필터 해제와 같은 q의 뒤로 가기에서 이전 입력을 폐기한다", async ({ page }) => {
  await mockApi(page);
  const queries: string[] = [];
  page.on("request", request => {
    const url = new URL(request.url());
    if (url.pathname === "/api/v1/destinations/unmatched" && url.searchParams.has("q"))
      queries.push(url.searchParams.get("q")!);
  });
  const input = await openReviewSearch(page);
  await page.evaluate(() => {
    const url = new URL(location.href);
    url.searchParams.set("is_domestic", "true");
    history.pushState(null, "", url);
    window.dispatchEvent(new Event("ktc:review-url-change"));
  });
  const clear = page.getByRole("button", { name: "필터 해제", exact: true });
  await expect(clear).toBeVisible();
  const old = await input.elementHandle();
  await input.dispatchEvent("compositionstart");
  await input.fill("취소할 조합");
  await clear.click();
  await expect(input).toHaveValue("");
  await old!.evaluate(el => el.dispatchEvent(new CompositionEvent("compositionend", { bubbles: true })));
  await page.waitForTimeout(500);
  await expect(input).toHaveValue("");
  await input.fill("예약한 초안");
  await page.goBack();
  await expect(input).toHaveValue("");
  await page.waitForTimeout(500);
  expect(new URL(page.url()).searchParams.has("q")).toBe(false);
  expect(queries).toEqual([]);
  await input.fill("  제주 + %  ");
  await expect.poll(() => new URL(page.url()).searchParams.get("q")).toBe("제주 + %");
  await page.goForward();
  await expect(input).toHaveValue("");
});

test("검수 검색은 잘못된 퍼센트 인코딩을 안전하게 읽고 정렬 시 조합을 보존한다", async ({ page }) => {
  await mockApi(page);
  await login(page, "/review");
  await page.getByRole("button", { name: "목록/관리", exact: true }).click();
  const input = page.getByRole("textbox", { name: "검수 후보 검색" });
  await expect(input).toBeVisible();
  await page.evaluate(() => {
    history.pushState(null, "", location.href + "&q=%20%EC%84%9C%EC%9A%B8%ZZ%20");
    window.dispatchEvent(new Event("ktc:review-url-change"));
  });
  await expect(input).toHaveValue("서울%ZZ");
  const original = await input.elementHandle();
  await input.dispatchEvent("compositionstart");
  await input.fill("제주");
  const sort = page.getByRole("combobox", { name: "검수 후보 정렬" });
  if (await sort.evaluate(el => el.tagName === "SELECT")) {
    await sort.selectOption("newest");
  } else {
    await sort.click();
    await page.getByRole("option", { name: "최신 후보 우선" }).click();
  }
  await expect.poll(() => new URL(page.url()).searchParams.get("sort")).toBe("newest");
  await expect(input).toHaveValue("제주");
  expect(await original!.evaluate(el => el.isConnected)).toBe(true);
  await input.dispatchEvent("compositionend", { data: "제주" });
  await expect.poll(() => new URL(page.url()).searchParams.get("q")).toBe("제주");
  await input.fill("   ");
  await expect.poll(() => new URL(page.url()).searchParams.has("q")).toBe(false);
  expect(new URL(page.url()).searchParams.get("sort")).toBe("newest");
});
