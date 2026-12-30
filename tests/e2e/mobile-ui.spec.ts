import { expect, test, type Browser, type BrowserContext, type Locator, type Page, type TestInfo } from "@playwright/test";
import { candidates, envelope, login, mockApi, run } from "./common-ui-fixtures";

// 2026-11-23 prod 이미지 0956fa6b 격리 점검(390/320/1440)에서 나온 결함의 회귀 검사:
// 입력·탭 포커스 이중화, /status 요약값 말줄임, 모바일 44px 미만 터치 표적, 지도 worker 콘솔 오류,
// 잘못된 상세 응답의 셸 전체 붕괴.
const WIDTHS = [390, 320, 1440] as const;
const MOBILE = (width: number) => width < 768;

async function openContext(browser: Browser, width: number): Promise<BrowserContext> {
  return browser.newContext(MOBILE(width)
    ? { viewport: { width, height: 844 }, isMobile: true, hasTouch: true, reducedMotion: "reduce" }
    : { viewport: { width, height: 900 }, reducedMotion: "reduce" });
}

function shot(info: TestInfo, name: string) {
  return info.outputPath(`${name}.png`);
}

const candidateDetail = {
  list_item: candidates[0],
  candidate: {
    id: 1, video_id: "sample-video-1", source_channel_id: null, source_playlist_id: null,
    ai_place_name: "검증 장소 1", location_hint: null, candidate_category: null, candidate_category_code: null,
    match_status: "needs_review", review_state: "needs_review", state_revision: 1, last_client_operation_id: null,
    video_is_excluded: false, undo: null, confidence_score: 0.8, grounding_status: "missing", is_domestic: true,
    speaker_note: null, source_kind: "transcript", feature_export_status: "pending",
    timestamp_start: null, timestamp_end: null, source_text: "검증용 자막 일부입니다.",
  },
  video: {
    video_id: "sample-video-1", title: "검증 영상 1", url: "https://www.youtube.com/watch?v=sample-video-1",
    channel_id: null, channel_title: "검증 채널", source_search_query: null, published_at: "2026-11-11T00:00:00Z",
    duration_seconds: 60, description: null,
  },
  source_run: { id: 1, run_type: "harvest", run_type_label: "수집", state: "done", model: "gemini-x", created_at: "2026-11-11T00:00:00Z" },
  provider_evidence: null,
  sibling_candidates: [{ id: 2, ai_place_name: "검증 장소 2", match_status: "needs_review", review_state: "needs_review", candidate_category: null, place_id: null }],
};

const metrics = {
  storage: { enabled: true, health: { ok: true, status_code: 200, error: null }, total_objects: 3, total_size_bytes: 1_610_612_736 },
  database: { travel_places: 1_234_567, youtube_videos: 98_765, candidates_by_status: { needs_review: 12_345, auto: 67_890, resolved: 4_321 } },
  runs: {},
};

const aiSearch = {
  model: "default",
  models: [
    { id: "default", label: "기본 (기존 AI 엔진)", available: true },
    { id: "gpt-6-luna", label: "GPT", available: true },
    { id: "claude-haiku-5-5", label: "Claude", available: false },
  ],
  can_edit: false,
};

const providerKeys = {
  writable: true,
  provider_keys: [
    { key: "youtube_api_key", label: "YouTube Data API", env_var: "YOUTUBE_API_KEY", env_visible: true, source: "db", status: { configured: true, hint: "9f3a", error: null }, updated_at: "2026-12-20T03:00:00Z", updated_by: "admin" },
    { key: "gemini_api_key", label: "Gemini API", env_var: "GEMINI_API_KEY", env_visible: true, source: "env", status: { configured: true, hint: null, error: null }, updated_at: null, updated_by: null },
    { key: "deepseek_api_key", label: "DeepSeek API", env_var: "DEEPSEEK_API_KEY", env_visible: true, source: "none", status: { configured: false, hint: null, error: null }, updated_at: null, updated_by: null },
  ],
};

async function mockDetailAndStatus(page: Page) {
  await page.route("**/api/v1/settings/ai-search", route => route.fulfill({ json: aiSearch }));
  await page.route(/\/api\/v1\/destinations\/candidates\/1\/detail$/, route => route.fulfill({ json: candidateDetail }));
  await page.route(/\/api\/v1\/runs\/queue$/, route => route.fulfill({ json: { items: [], running_count: 12_345, pending_count: 67_890, open_attention_count: 4_321, has_more: false, user_job_types: ["harvest"] } }));
  await page.route(/\/api\/v1\/settings$/, route => route.request().method() !== "GET" ? route.fallback() : route.fulfill({ json: { gemini_engine_version: "gemini-x", gemini_engine_default: "gemini-x", gemini_engine_options: ["gemini-x", "deepseek-y"], ai_preprompt: "", ai_preprompt_default: "" } }));
  await page.route(/\/api\/v1\/settings\/provider-keys$/, route => route.fulfill({ json: providerKeys }));
  await page.route(/\/api\/v1\/metrics$/, route => route.fulfill({ json: metrics }));
  await page.route(/\/api\/v1\/storage\/rustfs$/, route => route.fulfill({ json: { enabled: true, endpoint: "x", console_url: "x", retention_policy: "x", health: { ok: true, url: "x", status_code: 200, error: null }, assets: [] } }));
}

test("심층 조사 모델은 소유자만 변경하며 기존 엔진과 작업 큐에 쓰지 않는다", async ({ page }, info) => {
  const calls = await mockApi(page);
  await mockDetailAndStatus(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await login(page, "/settings");
  const model = page.getByRole("combobox", { name: "AI 검색 모델" });
  await expect(model).toHaveValue("default");
  await expect(model).toBeDisabled();
  const saves: unknown[] = [];
  await page.route("**/api/v1/settings/ai-search", async route => {
    const request = route.request();
    if (request.method() === "PUT") saves.push(request.postDataJSON());
    await route.fulfill({ json: { ...aiSearch, model: saves.length ? "gpt-6-luna" : "default", can_edit: true } });
  });
  await page.reload();
  await expect(model).toBeEnabled();
  await expect(model.locator('option[value="claude-haiku-5-5"]')).toBeDisabled();
  await model.selectOption("gpt-6-luna");
  await page.getByRole("region", { name: "AI 검색 모델" }).getByRole("button", { name: "저장" }).click();
  await expect(page.getByText("검색 모델을 저장했습니다.")).toBeVisible();
  await page.getByRole("region", { name: "AI 검색 모델" }).screenshot({ path: shot(info, "research-model") });
  expect(saves).toEqual([{ model: "gpt-6-luna" }]);
  expect(calls.filter(call => !call.startsWith("GET "))).toEqual([]);
});

test("장소 심층 조사는 직접 요청한 결과를 출처 유무와 관계없이 표시한다", async ({ page }, info) => {
  const calls = await mockApi(page);
  const jobs: unknown[] = [];
  let reads = 0;
  let details = 0;
  await page.route("**/api/v1/destinations/7/detail", route => {
    details++;
    return route.fulfill({ json: {
      place: { place_id: 7, name: "검증 장소", detailed_research_content: "이전 조사" },
      stats: { mention_count: 0, video_count: 0, channel_count: 0 }, source_videos: [],
    } });
  });
  await page.route("**/api/v1/destinations/7/deep-research", async route => {
    expect(route.request().method()).toBe("POST");
    jobs.push(route.request().postDataJSON());
    await route.fulfill({ json: { place_id: 7, state: "pending", job_id: String(jobs.length) } });
  });
  await page.route(/\/api\/v1\/runs\/[12]$/, async route => {
    const id = route.request().url().split("/").pop();
    const job = { job_id: id, job_type: "deep_research", target_type: "place", target_id: "7" };
    if (++reads === 1) {
      await route.fulfill({ json: { ...job, state: "running", result: null } });
      return;
    }
    // 새로고침 후 첫 조회와 기본 재시도가 모두 실패해도 같은 작업만 조회한다.
    if (reads <= 3) return route.fulfill({ status: 503, json: {} });
    const result = id === "1"
      ? { detailed_research_content: "조사 결과 1", citation_urls: ["https://example.invalid/place", "javascript:void(0)"] }
      : { detailed_research_content: "조사 결과 2", source_notes: ["https://example.invalid/legacy"] };
    await route.fulfill({ json: { ...job, state: "done", result } });
  });
  await login(page, "/place/7");
  const panel = page.locator('[data-slot="ai-search-panel"]');
  await expect(panel.getByText("이전 조사")).toBeVisible();
  expect(jobs).toHaveLength(0);
  const search = panel.getByRole("button", { name: "심층 조사", exact: true });
  const queueReads = () => calls.filter(call => call === "GET /api/v1/runs/queue").length;
  const initial = queueReads();
  await search.click();
  await expect(search).toBeDisabled();
  await expect.poll(queueReads).toBeGreaterThan(initial);
  await expect.poll(() => reads).toBe(1);
  await page.reload();
  await expect.poll(() => reads).toBe(3);
  await expect(search).toBeDisabled();
  await expect(panel.getByRole("status")).toContainText("진행 중");
  const beforeDone = details;
  await expect(panel.getByText("조사 결과 1")).toBeVisible({ timeout: 15_000 });
  await expect.poll(() => details).toBeGreaterThan(beforeDone);
  expect(jobs).toHaveLength(1);
  await expect(panel.getByRole("link")).toHaveCount(1);
  await expect(panel.getByRole("link")).toHaveAttribute("href", "https://example.invalid/place");
  await panel.screenshot({ path: shot(info, "research-citations") });
  await search.click();
  await expect(panel.getByText("조사 결과 2")).toBeVisible();
  await expect(panel.getByRole("link")).toHaveCount(0);
  expect(jobs).toEqual([{ max_sources: 8 }, { max_sources: 8 }]);
});

test("유료 심층 조사를 쓸 수 없는 계정에는 단추 대신 이유를 보인다", async ({ page }) => {
  await mockApi(page);
  await page.route("**/api/v1/settings/ai-search", route => route.fulfill({ json: { ...aiSearch, model: "gpt-6-luna" } }));
  await page.route("**/api/v1/destinations/7/detail", route => route.fulfill({ json: {
    place: { place_id: 7, name: "검증 장소", detailed_research_content: "이전 조사" },
    stats: { mention_count: 0, video_count: 0, channel_count: 0 }, source_videos: [],
  } }));
  await login(page, "/place/7");
  await expect(page.getByText("지금 고른 심층 조사 모델은 첫 관리자 계정만 쓸 수 있습니다.")).toBeVisible();
  await expect(page.getByText("이전 조사")).toBeVisible();
  await expect(page.getByRole("button", { name: "심층 조사", exact: true })).toHaveCount(0);
});

test("심층 조사 실패·취소·오래된 결과는 적용하지 않고 장소별로 분리한다", async ({ page }) => {
  await mockApi(page);
  await page.route(/\/api\/v1\/destinations\/[78]\/detail$/, route => {
    const id = Number(route.request().url().split("/").at(-2));
    return route.fulfill({ json: {
      place: { place_id: id, name: "검증 장소", detailed_research_content: "저장 본문 " + id },
      stats: { mention_count: 0, video_count: 0, channel_count: 0 }, source_videos: [],
    } });
  });
  let jobs = 0;
  await page.route("**/api/v1/destinations/7/deep-research", route =>
    route.fulfill({ json: { place_id: 7, job_id: String(++jobs), state: "pending" } }));
  await page.route(/\/api\/v1\/runs\/[123]$/, route => {
    const id = route.request().url().split("/").pop();
    return route.fulfill({ json: {
      job_id: id, job_type: "deep_research", target_type: "place", target_id: "7",
      state: id === "1" ? "failed" : id === "2" ? "cancelled" : "done",
      result: { stale_input: true, applied: false, detailed_research_content: "폐기 본문" },
    } });
  });
  await login(page, "/place/7");
  const panel = page.locator('[data-slot="ai-search-panel"]');
  const button = panel.getByRole("button", { name: "심층 조사" });
  for (const n of [1, 2, 3]) {
    await button.click();
    await expect.poll(() => jobs).toBe(n);
    await expect(button).toBeEnabled();
    await expect(panel).toContainText(n === 3 ? "오래되었습니다" : "실패했습니다");
    await expect(panel).not.toContainText("폐기 본문");
  }
  await page.goto("/place/8");
  await expect(panel).toContainText("저장 본문 8");
  await expect(panel).not.toContainText("오래되었습니다");
  expect(jobs).toBe(3);
});

test("심층 조사 POST 응답 유실 후 새로고침과 명시적 재시도는 같은 요청 키를 사용한다", async ({ page }) => {
  await mockApi(page);
  const keys: string[] = [];
  const runs = new Map<string, string>();
  await page.route("**/api/v1/destinations/7/detail", route => route.fulfill({ json: {
    place: { place_id: 7, name: "검증 장소", detailed_research_content: null },
    stats: { mention_count: 0, video_count: 0, channel_count: 0 }, source_videos: [],
  } }));
  await page.route("**/api/v1/destinations/7/deep-research", async route => {
    const key = route.request().headers()["idempotency-key"];
    expect(key).toMatch(/^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/);
    keys.push(key);
    if (!runs.has(key)) runs.set(key, String(runs.size + 1));
    if (keys.length === 1) return route.abort("failed");
    await route.fulfill({ json: { place_id: 7, job_id: runs.get(key), state: "pending" } });
  });
  await page.route(/\/api\/v1\/runs\/[12]$/, route => {
    const id = route.request().url().split("/").pop();
    return route.fulfill({ json: {
      job_id: id, job_type: "deep_research", target_type: "place", target_id: "7",
      state: "done", result: { detailed_research_content: "복구 결과 " + id },
    } });
  });
  await login(page, "/place/7");
  const panel = page.locator('[data-slot="ai-search-panel"]');
  const button = panel.getByRole("button", { name: "심층 조사" });
  await button.click();
  await expect(panel.getByRole("alert")).toBeVisible();
  await page.reload();
  await expect(button).toBeEnabled();
  expect(keys).toHaveLength(1);
  await button.click();
  await expect(panel.getByText("복구 결과 1")).toBeVisible();
  expect(keys[1]).toBe(keys[0]);
  expect(runs.size).toBe(1);
  await button.click();
  await expect(panel.getByText("복구 결과 2")).toBeVisible();
  expect(keys[2]).not.toBe(keys[0]);
  expect(runs.size).toBe(2);
});

test("심층 조사 작업 삭제(404)는 해당 복구만 해제하고 장소와 큐를 갱신한다", async ({ page }) => {
  const calls = await mockApi(page);
  let details = 0;
  let reads = 0;
  await page.route("**/api/v1/destinations/7/detail", route => route.fulfill({ json: {
    place: { place_id: 7, name: "검증 장소", detailed_research_content: ++details === 1 ? "이전 본문" : "저장된 최신 본문" },
    stats: { mention_count: 0, video_count: 0, channel_count: 0 }, source_videos: [],
  } }));
  await page.route("**/api/v1/runs/17", route => {
    reads++;
    return route.fulfill({ status: 404, json: { detail: "job not found" } });
  });
  await login(page, "/jobs");
  await page.evaluate(() => {
    sessionStorage.setItem("ktc.place.research.7", JSON.stringify({ jobId: "17" }));
    sessionStorage.setItem("ktc.place.research.8", JSON.stringify({ jobId: "18" }));
  });
  const queueReads = () => calls.filter(call => call === "GET /api/v1/runs/queue").length;
  const before = queueReads();
  await page.goto("/place/7");
  const panel = page.locator('[data-slot="ai-search-panel"]');
  await expect(panel.getByText("저장된 최신 본문")).toBeVisible();
  await expect(panel.getByRole("button", { name: "심층 조사" })).toBeEnabled();
  await expect.poll(queueReads).toBeGreaterThanOrEqual(before + 2);
  expect(await page.evaluate(() => JSON.parse(sessionStorage.getItem("ktc.place.research.8")!))).toEqual({ jobId: "18" });
  await page.reload();
  await expect(panel.getByRole("button", { name: "심층 조사" })).toBeEnabled();
  expect(reads).toBe(1);
  expect(calls.filter(call => call.startsWith("POST "))).toEqual([]);
});

type FocusStyle = { border: string; borderColor: string; shadow: string; outlineStyle: string; outlineWidth: string; outlineOffset: string; outlineColor: string; focusColor: string; brandColor: string; focusVisible: boolean };
async function focusStyle(target: Locator): Promise<FocusStyle> {
  return target.evaluate(el => {
    const style = getComputedStyle(el);
    const probe = document.createElement("span");
    // 셸 안 재정의를 받도록 대상 옆에서 잰다. 브랜드 포커스 색(--ktc-focus)과도 비교한다.
    probe.style.color = "var(--kt-focus)";
    const brand = document.createElement("span");
    brand.style.color = "var(--ktc-focus)";
    (el.parentElement ?? document.body).append(brand);
    const brandColor = getComputedStyle(brand).color;
    brand.remove();
    (el.parentElement ?? document.body).append(probe);
    const focusColor = getComputedStyle(probe).color;
    probe.remove();
    return {
      border: ["top", "right", "bottom", "left"].map(side => style.getPropertyValue(`border-${side}-width`)).join(" "),
      borderColor: style.borderTopColor, shadow: style.boxShadow, outlineStyle: style.outlineStyle,
      outlineWidth: style.outlineWidth, outlineOffset: style.outlineOffset, outlineColor: style.outlineColor,
      focusColor, brandColor, focusVisible: el.matches(":focus-visible"),
    };
  });
}

async function tabTo(page: Page, target: Locator) {
  const handle = await target.elementHandle();
  await page.locator('[data-slot="admin-shell-skip-link"]').focus();
  for (let index = 0; index < 200; index += 1) {
    await page.keyboard.press("Tab");
    if (await handle!.evaluate(el => document.activeElement === el)) return;
  }
  throw new Error("Tab으로 대상에 도달하지 못했습니다.");
}

async function expectSingleFocusOutline(page: Page, target: Locator, name: string, info: TestInfo) {
  await target.scrollIntoViewIfNeeded();
  await page.mouse.move(0, 0);
  // 같은 요소의 쉬는 상태를 먼저 잰다(포커스 전).
  await page.locator('[data-slot="admin-shell-skip-link"]').focus();
  await page.keyboard.press("Escape");
  const rest = await focusStyle(target);
  await tabTo(page, target);
  const focus = await focusStyle(target);
  expect(focus.focusVisible, `${name} :focus-visible`).toBe(true);
  expect(focus.outlineStyle, `${name} outline style`).toBe("solid");
  expect(focus.outlineWidth, `${name} outline width`).toBe("2px");
  expect(focus.outlineOffset, `${name} outline offset`).toBe("2px");
  expect(focus.outlineColor, `${name} outline color`).toBe(focus.focusColor);
  expect(focus.outlineColor, `${name} outline = 브랜드 포커스 색`).toBe(focus.brandColor);
  // 두 번째 표시(반투명 ring·테두리 색 변화·테두리 두께 변화)가 없다.
  expect(focus.shadow, `${name} focus ring`).toBe(rest.shadow);
  expect(focus.borderColor, `${name} focus border color`).toBe(rest.borderColor);
  expect(focus.border, `${name} focus border width`).toBe(rest.border);
  const box = await target.boundingBox();
  if (box) {
    const pad = 10;
    await page.screenshot({ path: shot(info, name.replace(/[^\w가-힣-]+/g, "_")), clip: { x: Math.max(0, box.x - pad), y: Math.max(0, box.y - pad), width: Math.min(box.width + pad * 2, page.viewportSize()!.width), height: box.height + pad * 2 } });
  }
}

for (const width of WIDTHS) {
  test(`입력·선택·여러 줄·탭 포커스는 2px outline 하나다 ${width}`, async ({ browser }, info) => {
    test.setTimeout(120_000);
    const context = await openContext(browser, width);
    const page = await context.newPage();
    await mockApi(page);
    await mockDetailAndStatus(page);
    await login(page, "/collect");
    await expectSingleFocusOutline(page, page.locator("input#harvest-target"), `${width}-input`, info);
    // 터치 환경은 OS picker(native select), 데스크톱은 공통 Radix trigger다. 둘 다 같은 레시피여야 한다.
    const select = MOBILE(width) ? page.locator("select#harvest-content-filter") : page.getByRole("combobox").first();
    await expectSingleFocusOutline(page, select, `${width}-select`, info);
    await page.goto("/settings");
    const textarea = page.locator('textarea[data-slot="textarea"]').first();
    await expect(textarea).toBeVisible();
    await expectSingleFocusOutline(page, textarea, `${width}-textarea`, info);
    await page.goto("/review/1");
    const tab = page.getByRole("tab", { name: "타임스탬프 포함" });
    await expect(tab).toBeVisible();
    await expectSingleFocusOutline(page, tab, `${width}-tab`, info);
    // 탭 목록이 모바일 44px 탭을 감싼다(탭이 목록 밖으로 넘치지 않는다).
    const list = await page.getByRole("tablist").boundingBox();
    const tabBox = await tab.boundingBox();
    expect(tabBox!.y + tabBox!.height).toBeLessThanOrEqual(list!.y + list!.height + 0.5);
    await context.close();
  });

  test(`/status 요약 숫자는 말줄임 없이 모두 보인다 ${width}`, async ({ browser }, info) => {
    const context = await openContext(browser, width);
    const page = await context.newPage();
    await mockApi(page);
    await mockDetailAndStatus(page);
    await login(page, "/status");
    const strip = page.locator('[data-slot="stat-strip"]').first();
    await expect(strip).toContainText("실행 12345 · 대기 67890 · 확인 필요 4321");
    await expect(strip).toContainText("1,234,567 장소 · 98,765 영상");
    // 숫자가 잘리지 않아도 이전 단위(GB)나 0 B가 남으면 실패해야 한다.
    await expect(strip).toContainText("· 1.5 GiB");
    const values = await strip.locator("dd > span > span:first-child").evaluateAll(nodes => nodes.map(node => {
      const el = node as HTMLElement;
      const rect = el.getBoundingClientRect();
      const style = getComputedStyle(el);
      return { text: el.textContent ?? "", clipped: el.scrollWidth > el.clientWidth + 1, ellipsis: style.textOverflow === "ellipsis" && style.overflow !== "visible", right: rect.right, viewport: window.innerWidth };
    }));
    expect(values.length).toBe(4);
    if (width < 640) {
      // 좁은 화면은 한 열로 쌓는다 — 각 항목이 띠 전체 폭을 쓴다.
      const widths = await strip.evaluate(el => Array.from(el.children).map(child => child.getBoundingClientRect().width / el.getBoundingClientRect().width));
      for (const ratio of widths) expect(ratio).toBeGreaterThan(0.9);
    }
    for (const value of values) {
      expect(value.clipped, `${value.text} clipped`).toBe(false);
      expect(value.ellipsis, `${value.text} ellipsis`).toBe(false);
      expect(value.right, `${value.text} viewport 밖`).toBeLessThanOrEqual(value.viewport);
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)).toBe(true);
    await strip.screenshot({ path: shot(info, `${width}-status-strip`) });
    await page.screenshot({ path: shot(info, `${width}-status-full`), fullPage: true });
    await context.close();
  });

  test(`지도 화면은 MapLibre worker를 정적 경로에서 받고 콘솔 오류가 없다 ${width}`, async ({ browser }, info) => {
    const context = await openContext(browser, width);
    const page = await context.newPage();
    await mockApi(page);
    await mockDetailAndStatus(page);
    await login(page, "/jobs");
    const errors: string[] = [];
    page.on("console", message => { if (message.type() === "error") errors.push(`${page.url()} ${message.text()}`); });
    page.on("pageerror", error => errors.push(`${page.url()} pageerror ${error.message}`));
    for (const path of ["/", "/review"]) {
      const worker = page.waitForResponse(response => new URL(response.url()).pathname === "/maplibre/maplibre-gl-worker.mjs");
      await page.goto(path);
      const response = await worker;
      // 같은 context의 두 번째 지도 화면은 재검증 304일 수 있다.
      expect([200, 304], `${path} worker status`).toContain(response.status());
      expect(response.headers()["content-type"] ?? "", `${path} worker type`).toMatch(/javascript/);
      await expect(page.getByRole("region", { name: "VWorld 지도", exact: true }).first()).toBeVisible();
      // worker 오류는 생성 직후 비동기로 온다. 지도 준비 신호 뒤 잠시 더 기다린다.
      await page.waitForTimeout(1_500);
      await page.screenshot({ path: shot(info, `${width}-map${path === "/" ? "-results" : "-review"}`) });
    }
    expect(errors).toEqual([]);
    await context.close();
  });
}

// 조작 요소 수집: 보이는 링크·버튼·입력·선택·탭·체크박스. 지도 안 컨트롤·마커와 inline 텍스트 링크는 제외한다.
async function smallTargets(page: Page) {
  return page.evaluate(() => {
    const selector = 'a[href], button, select, summary, textarea, input:not([type="hidden"]), [role="button"], [role="tab"], [role="checkbox"], [role="switch"]';
    const results: string[] = [];
    for (const node of Array.from(document.querySelectorAll<HTMLElement>(selector))) {
      if (node.closest(".maplibregl-map, [aria-hidden='true'], [inert]")) continue;
      if (node.matches('[data-slot="admin-shell-skip-link"]')) continue;
      const style = getComputedStyle(node);
      if (style.display === "inline" || style.visibility === "hidden" || style.opacity === "0" || style.display === "none") continue;
      const rect = node.getBoundingClientRect();
      if (rect.width === 0 || rect.height === 0) continue;
      let width = rect.width;
      let height = rect.height;
      const after = getComputedStyle(node, "::after");
      if (after.content !== "none" && after.position === "absolute") {
        const px = (value: string) => (value.endsWith("px") ? parseFloat(value) : 0);
        // absolute ::after의 기준은 테두리 안쪽(padding box)이다.
        width = Math.max(width, node.clientWidth - px(after.left) - px(after.right));
        height = Math.max(height, node.clientHeight - px(after.top) - px(after.bottom));
      }
      const name = (node.getAttribute("aria-label") || node.textContent || node.id || node.tagName).trim().slice(0, 40);
      if (Math.min(width, height) < 43.5) {
        results.push(`${node.tagName.toLowerCase()}[${node.dataset.slot ?? node.getAttribute("role") ?? ""}] "${name}" ${Math.round(width)}x${Math.round(height)}`);
        continue;
      }
      // 확장한 터치 영역이 실제로 눌리는지(이웃·잘림에 가려지지 않는지) 가장자리 안쪽 네 점을 찍는다.
      if (width > rect.width || height > rect.height) {
        node.scrollIntoView({ block: "center", inline: "center" });
        const r = node.getBoundingClientRect();
        const cx = r.left + r.width / 2;
        const cy = r.top + r.height / 2;
        for (const [dx, dy] of [[-20, 0], [20, 0], [0, -20], [0, 20]]) {
          const x = cx + dx;
          const y = cy + dy;
          if (x < 0 || y < 0 || x > window.innerWidth || y > window.innerHeight) continue;
          const hit = document.elementFromPoint(x, y);
          if (!hit || !(hit === node || node.contains(hit))) {
            const hr = hit?.getBoundingClientRect();
            results.push(`${node.tagName.toLowerCase()}[${node.dataset.slot ?? node.getAttribute("role") ?? ""}] "${name}" 터치 영역 (${dx},${dy})이 ${hit?.tagName.toLowerCase()}.${(hit?.getAttribute("class") ?? "").slice(0, 60)}에 가려짐 node=${Math.round(r.left)},${Math.round(r.top)} ${Math.round(r.width)}x${Math.round(r.height)} hit=${hr ? `${Math.round(hr.left)},${Math.round(hr.top)} ${Math.round(hr.width)}x${Math.round(hr.height)}` : "-"} vw=${window.innerWidth}`);
            break;
          }
        }
      }
    }
    return results;
  });
}

const MOBILE_PAGES = ["/", "/collect", "/jobs", "/jobs/common-ui-run", "/review", "/review/1", "/status", "/settings", "/ops?view=dagster", "/api-test"] as const;

test("검수 목록에서만 하단 안전 영역을 일괄 도구 여백에 더한다", async ({ browser, browserName }) => {
  test.skip(browserName !== "chromium", "안전 영역 모의는 Chromium CDP에서 지원한다.");
  const context = await openContext(browser, 390);
  try {
    const page = await context.newPage();
    await mockApi(page);
    await mockDetailAndStatus(page);
    await login(page, "/jobs");
    const viewport = page.locator('meta[name="viewport"]');
    await expect(viewport).toHaveCount(1);
    await expect(viewport).not.toHaveAttribute("content", /viewport-fit=cover/);
    await page.goto("/review");
    await expect(viewport).toHaveAttribute("content", /viewport-fit=cover/);
    await page.getByRole("button", { name: "목록/관리", exact: true }).click();
    const bar = page.locator('[aria-label="일괄 검수 도구"] > .sticky');
    await expect(bar).toBeVisible();
    const padding = () => bar.evaluate((node) => parseFloat(getComputedStyle(node).paddingBottom));
    const initial = await padding();
    expect(initial).toBeGreaterThan(0);
    const client = await context.newCDPSession(page);
    await client.send("Emulation.setSafeAreaInsetsOverride", { insets: { bottom: 32 } });
    await expect.poll(padding).toBeCloseTo(initial + 32, 0);
    await client.send("Emulation.setSafeAreaInsetsOverride", { insets: { bottom: 0 } });
    await expect.poll(padding).toBe(initial);
  } finally {
    await context.close();
  }
});

for (const width of [390, 320] as const) {
  test(`모바일 조작 요소는 44px 이상이다 ${width}`, async ({ browser }, info) => {
    test.setTimeout(180_000);
    const context = await openContext(browser, width);
    const page = await context.newPage();
    await mockApi(page);
    await mockDetailAndStatus(page);
    await login(page, "/jobs");
    const failures: string[] = [];
    for (const path of MOBILE_PAGES) {
      await page.goto(path);
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      await page.waitForLoadState("domcontentloaded");
      await expect(page.locator("main").getByRole("button").first()).toBeVisible();
      if (path === "/review") {
        await page.getByRole("button", { name: "목록/관리", exact: true }).click();
        await expect(page.getByRole("checkbox").first()).toBeVisible();
        await expect(page.locator("[data-slot=table-container]").getByText("검증 장소 1", { exact: true })).toBeInViewport({ ratio: 1 });
      }
      if (path === "/") await expect(page.getByRole("checkbox").first()).toBeVisible();
      // 목록 polling으로 표가 다시 그려지는 순간을 재지 않도록 안정될 때까지 다시 잰다(크기 결함은 계속 남는다).
      let last: string[] = [];
      await expect.poll(async () => (last = await smallTargets(page)), { timeout: 8_000, intervals: [250, 500, 1_000] }).toEqual([]).catch(() => undefined);
      failures.push(...last.map(item => `${path} ${item}`));
      // 44px 하한이 좁은 화면에서 가로 넘침을 만들지 않는다.
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      if (overflow > 1) failures.push(`${path} 가로 넘침 ${overflow}px`);
      await page.screenshot({ path: shot(info, `${width}-${path === "/" ? "results" : path.slice(1).replaceAll("/", "_")}`), fullPage: true });
    }
    // drawer 메뉴 링크·로그아웃
    await page.goto("/jobs");
    await page.getByRole("button", { name: "메뉴 열기", exact: true }).click();
    const drawer = page.getByRole("dialog", { name: "주요 메뉴" });
    await expect(drawer).toBeVisible();
    for (const target of [drawer.getByRole("link", { name: "수집", exact: true }), drawer.getByRole("button", { name: "로그아웃", exact: true })]) {
      const box = await target.boundingBox();
      if (!box || Math.min(box.width, box.height) < 43.5) failures.push(`drawer "${await target.textContent()}" ${box?.width}x${box?.height}`);
    }
    await page.screenshot({ path: shot(info, `${width}-drawer`) });
    expect(failures).toEqual([]);
    await context.close();
  });
}

// 태블릿처럼 손가락으로 쓰는 넓은 화면에서는 공용 단추와 입력 칸이 44px이 된다. 커진 만큼 표와 도구 줄이 넘치지 않아야 한다.
for (const width of [820, 1100, 1280, 1440] as const) {
  test(`넓은 터치 화면에서도 넘치지 않는다 ${width}`, async ({ browser }, info) => {
    test.setTimeout(120_000);
    const context = await browser.newContext({ viewport: { width, height: 900 }, hasTouch: true, isMobile: true });
    const page = await context.newPage();
    await mockApi(page);
    await mockDetailAndStatus(page);
    // 실패한 작업의 줄이 가장 넓다. 배지가 둘이고 시각 셋과 띄어쓰기 없는 긴 주소가 든 오류가 있다.
    const failed = {
      ...run, state: "failed", attention: "open", progress: 0.35, restart_of_run_id: "common-ui-run", retry_count: 3,
      current_message: "검증 영상의 자막을 찾지 못했고 설명도 짧아 건너뜁니다. 자막 사유: 시간 초과.",
      last_error: "HTTPSConnectionPool: https://video.example.test/" + "very-long-path-segment/".repeat(8),
      started_at: "2026-11-11T00:01:00Z", finished_at: "2026-11-11T05:59:00Z",
    };
    await page.route(url => url.pathname === "/api/v1/runs", route => route.fulfill({ json: envelope([failed]) }));
    await login(page, "/jobs");
    const failures: string[] = [];
    for (const path of MOBILE_PAGES) {
      await page.goto(path);
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      await expect(page.locator("main").getByRole("button").first()).toBeVisible();
      if (path === "/review") {
        await page.getByRole("button", { name: "목록/관리", exact: true }).click();
        const detail = page.getByRole("button", { name: "검증 장소 1 상세", exact: true });
        const remove = page.getByRole("button", { name: "검증 장소 1 후보 삭제", exact: true });
        await expect(remove).toBeVisible();
        // 고르기가 커져도 첫 후보가 스크롤 없이 보인다.
        await expect(page.locator("[data-slot=table-container]").getByText("검증 장소 1", { exact: true })).toBeInViewport({ ratio: 1 });
        // 한 칸에 나란한 두 단추가 겹치거나 줄이 나뉘지 않는다.
        const [a, b] = [(await detail.boundingBox())!, (await remove.boundingBox())!];
        if (Math.min(a.height, b.height) < 43.5 || Math.abs(a.y - b.y) > 1 || a.x + a.width > b.x) failures.push(`검수 표 단추 ${JSON.stringify([a, b])}`);
      }
      if (path === "/jobs") {
        // 표를 옆으로 밀지 않아도 상세·다시 시작·삭제가 모두 보인다. 문서 폭으로는 표 안의 넘침을 알 수 없다.
        const table = page.locator("[data-slot=table-container]").filter({ has: page.getByRole("button", { name: /다시 시작/ }) });
        await expect(table).toHaveCount(1);
        await expect(table.getByText(/^HTTPSConnectionPool/)).toBeVisible();
        const hidden = await table.evaluate(el => {
          let box: HTMLElement | null = el as HTMLElement, most = 0;
          for (let i = 0; box && i < 3; i++, box = box.parentElement) most = Math.max(most, box.scrollWidth - box.clientWidth);
          return most;
        });
        if (hidden > 1) failures.push(`작업 이력 표가 ${hidden}px 가려짐`);
      }
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      if (overflow > 1) failures.push(`${path} 가로 넘침 ${overflow}px`);
      // 문서 폭은 그대로여도 좁은 칸의 단추에서 글자만 삐져나올 수 있다. 보이는 글자의 자리를 단추와 견준다.
      const spilled = await page.locator("main").getByRole("button").filter({ visible: true }).evaluateAll(els =>
        els.filter(el => {
          const box = el.getBoundingClientRect();
          const texts = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
          while (texts.nextNode()) {
            // 화면 낭독기용 글자(1px)와 말줄임으로 잘린 글자는 보이지 않으므로 뺀다.
            const parent = texts.currentNode.parentElement!;
            if (parent !== el && getComputedStyle(parent).overflowX !== "visible") continue;
            const range = document.createRange();
            range.selectNodeContents(texts.currentNode);
            const text = range.getBoundingClientRect();
            if (text.width > 0 && (text.left < box.left - 1 || text.right > box.right + 1)) return true;
          }
          return false;
        }).map(el => el.textContent?.trim()));
      if (spilled.length) failures.push(`${path} 단추 밖으로 나온 글자 ${JSON.stringify(spilled)}`);
      await page.screenshot({ path: shot(info, `touch-${width}-${path === "/" ? "home" : path.slice(1).replace(/[^a-z0-9-]/g, "_")}`), fullPage: true });
    }
    expect(failures).toEqual([]);
    await context.close();
  });
}

test("데스크톱 밀도는 유지한다 1440", async ({ browser }) => {
  const context = await openContext(browser, 1440);
  const page = await context.newPage();
  await mockApi(page);
  await login(page, "/collect");
  // URL이 바뀐 뒤에도 수집 화면이 그려지는 중일 수 있다. 보이는 요소만 찾아 높이는 한 번씩 판정한다.
  const visibleHeight = (target: Locator) =>
    target.filter({ visible: true }).evaluate(el => el.getBoundingClientRect().height);
  const inputHeight = await visibleHeight(page.locator("input#harvest-target"));
  expect(inputHeight).toBeGreaterThan(0);
  expect(inputHeight).toBeLessThan(40);
  // rail 메뉴 링크는 공용 brand rail 기본 높이(min-h-11, 44px)를 따른다. 앱의 40px 재정의는 지웠다(ADR-55, Common AC-7).
  const link = page.locator('[data-slot="admin-shell-rail"] [data-slot="app-menu-link"]').first();
  expect(Math.round(await visibleHeight(link))).toBe(44);
  await context.close();
});

for (const width of [390, 1440] as const) {
  test(`잘못된 상세 응답은 셸과 메뉴를 남긴 채 본문에서만 오류를 보인다 ${width}`, async ({ browser }, info) => {
    const context = await openContext(browser, width);
    const page = await context.newPage();
    await mockApi(page);
    const errors: string[] = [];
    page.on("pageerror", error => errors.push(error.message));
    // 후보 상세가 계약 모양이 아닌 `[]`: 응답 모양 가드가 오류 상태로 바꾼다.
    await page.route(/\/api\/v1\/destinations\/candidates\/1\/detail$/, route => route.fulfill({ json: [] }));
    // 장소 상세는 가드를 지나지만 렌더 중 TypeError가 나는 모양: (admin) 오류 경계가 셸 안에서 받는다.
    await page.route(/\/api\/v1\/destinations\/11\/detail$/, route => route.fulfill({ json: { place: { place_id: 11, name: "검증" }, stats: {}, source_videos: [] } }));
    await login(page, "/review/1");
    await expect(page.getByRole("heading", { level: 1 })).toHaveAccessibleName("검수 - 검수 후보 상세");
    await expect(page.getByRole("alert").filter({ hasText: "응답 형식이 올바르지 않습니다" })).toBeVisible();
    await page.screenshot({ path: shot(info, `${width}-malformed-candidate`) });
    await page.goto("/place/11");
    await expect(page.locator('[data-slot="admin-shell-header"]')).toBeVisible();
    await expect(page.getByRole("heading", { level: 2, name: "페이지를 다시 불러오지 못했습니다" })).toBeVisible();
    await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
    await page.screenshot({ path: shot(info, `${width}-render-error-in-shell`) });
    // 메뉴로 다른 화면에 갈 수 있다.
    if (MOBILE(width)) {
      await page.getByRole("button", { name: "메뉴 열기", exact: true }).click();
      await page.getByRole("dialog", { name: "주요 메뉴" }).getByRole("link", { name: "작업", exact: true }).click();
    } else {
      await page.locator('[data-slot="admin-shell-rail"]').getByRole("link", { name: "작업", exact: true }).click();
    }
    await expect(page).toHaveURL(/\/jobs$/);
    await expect(page.getByRole("heading", { level: 1 })).toHaveAccessibleName("수집 파이프라인 - 작업");
    // 의도적으로 일으킨 렌더 오류(stats.mention_count 없음)만 허용한다.
    expect(errors.filter(message => !/mention_count/.test(message))).toEqual([]);
    await context.close();
  });
}

// 공통 ui 0.2.6 DialogTitle: 공통 닫기 버튼(우상단 absolute)을 그리는 Dialog에서는 제목이 오른쪽 여백을 비우고
// `wrap-anywhere`로 줄바꿈한다. 데스크톱은 공통 pr-7(28px), md 미만은 44px 터치 하한으로 커진 닫기 버튼에 맞춰
// globals.css가 44px로 늘린다. 띄어쓰기 없는 긴 제목도 가로로 넘치지 않고, 제목 글자 영역이 닫기 버튼
// 상자+포커스 outline(4px)과 겹치지 않아야 한다.
async function expectDialogTitleClearsClose(page: Page, paddingRight: string) {
  const dialog = page.locator('[role="dialog"][data-slot="dialog-content"]');
  const title = dialog.locator('[data-slot="dialog-title"]');
  // 우상단 공통 닫기 버튼은 DialogContent의 직계 자식이다(푸터의 DialogClose asChild "취소"도 같은 data-slot).
  const close = dialog.locator(':scope > [data-slot="dialog-close"]');
  await expect(title).toBeVisible();
  await expect(close).toBeVisible();
  const style = await title.evaluate(el => {
    const s = getComputedStyle(el);
    return { wrap: s.overflowWrap, paddingRight: s.paddingRight };
  });
  expect(style).toEqual({ wrap: "anywhere", paddingRight });
  await title.evaluate(el => { el.textContent = "아주긴장소상세제목".repeat(30); });
  const g = await dialog.evaluate(el => {
    const t = el.querySelector('[data-slot="dialog-title"]') as HTMLElement;
    const c = el.querySelector(':scope > [data-slot="dialog-close"]') as HTMLElement;
    const tr = t.getBoundingClientRect();
    const cr = c.getBoundingClientRect();
    const dr = el.getBoundingClientRect();
    const ts = getComputedStyle(t);
    return {
      overflow: t.scrollWidth - t.clientWidth,
      lines: tr.height / parseFloat(ts.fontSize),
      textRight: tr.right - parseFloat(ts.paddingRight),
      titleRight: tr.right,
      titleTop: tr.top,
      titleBottom: tr.bottom,
      closeLeft: cr.left - 4,
      closeTop: cr.top - 4,
      closeBottom: cr.bottom + 4,
      dialogRight: dr.right,
    };
  });
  // 제목은 닫기 버튼 왼쪽에서 시작하므로, 글자 오른쪽 끝이 버튼(+outline) 왼쪽 끝을 넘고 세로로 겹치면 겹침이다.
  const overlaps = g.textRight > g.closeLeft && g.titleBottom > g.closeTop && g.closeBottom > g.titleTop;
  expect(g.overflow, JSON.stringify(g)).toBeLessThanOrEqual(0);
  expect(g.lines, JSON.stringify(g)).toBeGreaterThan(1.8);
  expect(overlaps, JSON.stringify(g)).toBe(false);
  expect(g.titleRight, JSON.stringify(g)).toBeLessThanOrEqual(g.dialogRight + 0.5);
}

test("장소 상세 모달 긴 제목은 닫기 버튼과 겹치지 않게 줄바꿈한다 1440", async ({ browser }, info) => {
  const context = await openContext(browser, 1440);
  const page = await context.newPage();
  await mockApi(page);
  await login(page, "/");
  await page.goto("/?place=7");
  await expect(page.getByRole("dialog", { name: "장소 상세" })).toBeVisible();
  await expectDialogTitleClearsClose(page, "28px");
  await page.screenshot({ path: shot(info, "1440-dialog-long-title") });
  await context.close();
});

for (const width of [390, 320] as const) {
  test(`지금 실행 모달 긴 제목은 닫기 버튼과 겹치지 않게 줄바꿈한다 ${width}`, async ({ browser }, info) => {
    const context = await openContext(browser, width);
    const page = await context.newPage();
    await mockApi(page);
    await login(page, "/collect");
    const recurring = page.getByRole("table").filter({ hasText: "공통 반복 대상" });
    await expect(recurring).toBeVisible();
    // 반복 대상 상세 모달은 md 미만에서 본문 표 때문에 grid 칸이 모달보다 넓어(기존 상태, 0.2.6 무관)
    // 제목 상자도 함께 넓어진다. 제목 계약은 본문이 넘치지 않는 "지금 실행" 모달로 잰다.
    await recurring.getByRole("button", { name: "실행", exact: true }).first().click();
    await expect(page.getByRole("dialog", { name: "지금 실행" })).toBeVisible();
    await expectDialogTitleClearsClose(page, "44px");
    await page.screenshot({ path: shot(info, `${width}-dialog-long-title`) });
    await context.close();
  });
}

function storageReadings(page: Page) {
  const strip = page.locator('[data-slot="stat-strip"]').filter({ hasText: "RustFS" });
  const summary = strip.locator("dd").nth(2);
  const total = page.getByText("총 용량", { exact: true }).locator("..");
  return {
    summary,
    async expectSize(label: string) {
      await expect(summary).toContainText("· " + label);
      await expect(total.getByText(label, { exact: true })).toBeVisible();
    },
  };
}

test("저장소 재조회에서 미측정·빈 저장소와 이진 단위 경계를 요약·상세에 같이 반영한다", async ({ page }) => {
  await mockApi(page);
  await mockDetailAndStatus(page);
  let bytes: number | null | undefined;
  await page.route("**/api/v1/metrics", route => route.fulfill({
    json: { ...metrics, storage: { ...metrics.storage, total_size_bytes: bytes } },
  }));
  await login(page, "/status");
  const storage = storageReadings(page);
  await storage.expectSize("—");
  const refresh = page.getByRole("button", { name: "새로고침", exact: true });
  for (const [next, label] of [
    [0, "0 B"], [1023, "1,023 B"], [1024, "1.0 KiB"], [1048575, "1.0 MiB"], [null, "—"],
  ] as const) {
    bytes = next;
    await refresh.click();
    await storage.expectSize(label);
  }
  await expect(storage.summary).not.toContainText("0 B");
});

test("모바일 저장소 지표 오류와 복구에서 큐·자산 출처와 표시 단위를 구분한다", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 844 });
  await mockApi(page);
  await mockDetailAndStatus(page);
  let phase: "fallback" | "failed" | "recovered" = "fallback";
  await page.route("**/api/v1/storage/rustfs", route => route.fulfill({ json: {
    enabled: true, health: metrics.storage.health, retention_policy: "검증 정책",
    assets: [{ asset_type: "transcript", count: 1, size_bytes: 1023 }],
  } }));
  await page.route("**/api/v1/metrics", route => {
    if (phase === "failed") return route.fulfill({ status: 503, json: { detail: "합성 지표 일시 장애" } });
    const storage = phase === "fallback" ? metrics.storage : {
      ...metrics.storage, total_size_bytes: 1024,
      assets: [
        { asset_type: "subtitle", count: 1, size_bytes: 1024 },
        { asset_type: "subtitles", count: 2, size_bytes: 0 },
      ],
    };
    return route.fulfill({ json: { ...metrics, storage } });
  });
  await login(page, "/status");
  const storage = storageReadings(page);
  await storage.expectSize("1.5 GiB");
  const fallback = page.getByText("1개 · 1,023 B", { exact: true });
  await expect(fallback).toBeVisible();

  phase = "failed";
  await page.getByRole("button", { name: "새로고침", exact: true }).click();
  const alert = page.getByRole("alert").filter({ hasText: "운영 지표를 불러오지 못했습니다." });
  await expect(alert).toBeVisible();
  await expect(storage.summary).toHaveText("확인 필요");
  await expect(fallback).toHaveCount(0);
  await expect(page.getByText("총 용량", { exact: true })).toHaveCount(0);
  await expect(page.locator('[data-slot="stat-strip"]').first()).toContainText("실행 12345 · 대기 67890 · 확인 필요 4321");
  // @theme 전환 후 오류 카드의 모서리와 작은 본문 글자 크기를 실제 CSS로 확인한다.
  const styles = await alert.evaluate(node => ({
    radius: parseFloat(getComputedStyle(node).borderTopLeftRadius),
    ratio: parseFloat(getComputedStyle(node.querySelector(".text-xs")!).fontSize)
      / parseFloat(getComputedStyle(document.documentElement).fontSize),
  }));
  expect(styles.radius).toBeGreaterThan(0);
  expect(styles.ratio).toBeCloseTo(0.8125, 3);

  phase = "recovered";
  await alert.getByRole("button", { name: "다시 시도" }).click();
  await expect(alert).toHaveCount(0);
  await storage.expectSize("1.0 KiB");
  await expect(fallback).toHaveCount(0);
  // 원문 종류가 다르고 표시명은 같은 두 자산을 합치거나 덮어쓰지 않는다.
  await expect(page.getByText("자막", { exact: true })).toHaveCount(2);
  await expect(page.getByText("1개 · 1.0 KiB", { exact: true })).toBeVisible();
  await expect(page.getByText("2개 · 0 B", { exact: true })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)).toBe(true);
});
