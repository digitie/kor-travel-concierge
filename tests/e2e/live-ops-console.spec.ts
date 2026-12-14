// n150 시험 컨테이너에는 tests만 마운트하므로 공용 패키지의 시험 진입점만 함께 둔다.
import { captureLogSearchPosition, expectLogControls, expectMobileLogDetail } from '../vendor/common-ui/ops-browser-test';
import { test, expect, login, fault } from './live-ui-fixtures';

const socketPath = '/api/v1/admin/ops/live';
const capabilitiesPath = '/api/v1/admin/ops/capabilities';
const ticketPath = '/api/ops/live-ticket';
const topic = 'x.concierge.crawl_run';

type Subscribe = { sub_id: string; topic: string; since: string };
type Frame = {
  type: string;
  subs?: Subscribe[];
  sub_ids?: string[];
  seq?: string;
  delivered_through?: Record<string, string>;
};

test('운영 WebSocket이 연결되고 마지막 커서부터 재연결한다', async ({ page }, info) => {
  fault(info);
  type Connection = {
    url: string;
    disconnect: () => Promise<void>;
    subscription?: Subscribe;
    ack: boolean;
    cursor?: string;
  };
  const connections: Connection[] = [];
  await page.routeWebSocket(url => url.pathname === socketPath, browser => {
    const server = browser.connectToServer();
    const connection: Connection = {
      url: browser.url(), ack: false,
      disconnect: async () => {
        // 운영 서버의 실제 구독 뒤 브라우저에 서버의 재연결 종료 코드를 전달한다.
        await browser.close({ code: 4000, reason: 'reauth' });
        await server.close({ code: 1000 });
      },
    };
    connections.push(connection);
    browser.onMessage(payload => {
      const frame = JSON.parse(payload.toString()) as Frame;
      const subscription = frame.subs?.find(sub => sub.topic === topic);
      if (frame.type === 'subscribe' && subscription) {
        connection.subscription = subscription;
        connection.cursor = subscription.since;
      }
      server.send(payload);
    });
    server.onMessage(payload => {
      const frame = JSON.parse(payload.toString()) as Frame;
      const subId = connection.subscription?.sub_id;
      if (subId) {
        if (frame.type === 'subscribed') connection.ack = true;
        const seq = frame.type === 'hb' ? frame.delivered_through?.[subId]
          : frame.type === 'event' && frame.sub_ids?.includes(subId) ? frame.seq : undefined;
        if (seq && connection.cursor && BigInt(seq) > BigInt(connection.cursor)) connection.cursor = seq;
      }
      browser.send(payload);
    });
  });

  await login(page, '/jobs');
  await expect(page.locator('[data-slot="ops-live-badge"][data-state="live"]').first()).toBeVisible();
  await expect.poll(() => connections[0]?.ack).toBe(true);
  await connections[0].disconnect();
  await expect.poll(() => connections[1]?.ack).toBe(true);
  expect(connections[1].subscription?.since).toMatch(/^\d+$/);
  expect(connections[1].subscription?.since).toBe(connections[0].cursor);

  const rejected = await page.request.post(ticketPath, {
    headers: { Origin: 'https://foreign-origin.invalid', 'Sec-Fetch-Site': 'cross-site' },
  });
  expect(rejected.status()).toBe(403);
  expect(await rejected.json()).toEqual({ error: "INVALID_ORIGIN" });

  const codes = await page.evaluate(async ({ path, url }) => {
    const response = await fetch(path, { method: 'POST', cache: 'no-store' });
    if (response.status !== 200) return { ticketStatus: response.status };
    const { data: { ticket } } = await response.json() as { data: { ticket: string } };
    const open = (acceptOnHello: boolean) => new Promise<number | "hello">(resolve => {
      const socket = new WebSocket(url, ['kt-ops-live.v1', ticket]);
      const timeout = setTimeout(() => { socket.close(); resolve(-1); }, 8_000);
      socket.addEventListener('message', ({ data }) => {
        if (acceptOnHello && JSON.parse(data).type === 'hello') {
          clearTimeout(timeout);
          resolve('hello');
          socket.close(1000);
        }
      });
      socket.addEventListener('close', ({ code }) => {
        clearTimeout(timeout);
        resolve(code);
      }, { once: true });
    });
    return { first: await open(true), reused: await open(false) };
  }, { path: ticketPath, url: connections[1].url });
  expect(codes).toEqual({ first: 'hello', reused: 4401 });
});

test('원장 식별자가 바뀌면 실제 시작점을 다시 읽고 구독을 복구한다', async ({ page }, info) => {
  fault(info);
  let refreshedCursor: string | undefined;
  await page.route(`**${capabilitiesPath}`, async route => {
    const response = await route.fetch();
    const body = await response.json();
    await route.fulfill({ response, json: {
      ...body, meta: { ...body.meta, ledger_id: 'e2e-stale-ledger' },
    } });
  }, { times: 1 });
  const cursorBySubscription: string[] = [];
  let acknowledged = false;
  page.on('websocket', socket => {
    if (new URL(socket.url()).pathname !== socketPath) return;
    socket.on('framesent', ({ payload }) => {
      const frame = JSON.parse(payload.toString()) as Frame;
      const sub = frame.subs?.find(item => item.topic === topic);
      if (frame.type === 'subscribe' && sub) cursorBySubscription.push(sub.since);
    });
    socket.on('framereceived', ({ payload }) => {
      if ((JSON.parse(payload.toString()) as Frame).type === 'subscribed') acknowledged = true;
    });
  });
  const capabilities = page.waitForResponse(async response => {
    if (new URL(response.url()).pathname !== capabilitiesPath || response.status() !== 200) return false;
    const { meta } = await response.json();
    if (!meta?.ledger_id || meta.ledger_id === 'e2e-stale-ledger') return false;
    refreshedCursor = meta.live_cursor;
    return true;
  });
  await login(page, '/jobs');
  await capabilities;
  await expect.poll(() => acknowledged).toBe(true);
  expect(refreshedCursor).toMatch(/^\d+$/);
  expect(cursorBySubscription).toEqual([refreshedCursor]);
});

test('WebSocket을 사용할 수 없으면 운영 이벤트 조회로 전환한다', async ({ page }, info) => {
  fault(info);
  await page.routeWebSocket(url => url.pathname === socketPath, socket => socket.close({ code: 1011 }));
  const events = page.waitForResponse(response => new URL(response.url()).pathname === `${socketPath}/events`);
  await login(page, '/jobs');
  const response = await events;
  expect(response.status()).toBe(200);
  const { data } = await response.json();
  expect(data.ledger_id).toEqual(expect.any(String));
  const subs = new URL(response.url()).searchParams.get('subs');
  expect(subs).toBeTruthy();
  const subscriptions = JSON.parse(Buffer.from(subs!, 'base64url').toString()) as Subscribe[];
  expect(subscriptions.map(sub => sub.topic).sort()).toEqual(['failure.signature', topic]);
  for (const sub of subscriptions) expect(sub.since).toMatch(/^\d+$/);
  await expect(page.locator('[data-slot="ops-live-badge"][data-state="polling"]').first()).toBeVisible();
});

test('운영 실패 알림 목록과 취소 필터가 실제 서버에 연결된다', async ({ page }) => {
  const path = '/api/v1/admin/ops/failures';
  await login(page, '/ops?view=failures');
  const inbox = page.locator('[data-slot="failure-inbox"]');
  await expect(inbox).toBeVisible();
  const response = page.waitForResponse(res => {
    const url = new URL(res.url());
    return url.pathname === path && url.searchParams.get('include_canceled') === 'true';
  });
  await inbox.getByRole('switch', { name: /취소/ }).click();
  const result = await response;
  expect(result.status()).toBe(200);
  expect(Array.isArray((await result.json()).data.items)).toBe(true);
});

test('운영 자원 화면이 호스트 압력과 디스크, DB 및 실행 대기열을 표시한다', async ({ page }) => {
  await login(page, '/ops');
  const current = page.locator('a[aria-current="page"]:visible').filter({ hasText: "로그·요청 타임라인" }).first();
  await current.hover();
  await page.waitForTimeout(350);
  const colors = await current.evaluate(el => [getComputedStyle(el).color, getComputedStyle(el).backgroundColor]);
  expect(colors[0]).not.toBe(colors[1]);
  const pending = page.waitForResponse(res => new URL(res.url()).pathname === '/api/v1/admin/ops/resources');
  await page.locator('a[href="/ops/resources"][data-slot="app-menu-link"]:visible').click();
  const result = await pending;
  expect(result.status()).toBe(200);
  const { data, meta } = await result.json();
  const board = page.locator('[data-slot="resource-board"]');
  const prom = meta.sources.find((source: { name: string }) => source.name === 'prometheus');
  expect(data.hosts.map((row: { host: string }) => row.host).sort()).toEqual(['n150', 'odroid']);
  await expect(board.locator('[data-slot="resource-host"]')).toHaveCount(2);
  for (const host of data.hosts) {
    const section = board.locator('[data-slot="resource-host"]').filter({ hasText: host.host });
    if (host.psi?.io_full_pct_2m == null) {
      if (host.host !== "odroid") expect(prom).toMatchObject({ status: 'stale', reason: 'INCOMPLETE_SAMPLES' });
      await expect(section.getByText('자원 대기율(PSI) 확인 불가')).toBeVisible();
    } else {
      expect(host.psi.io_full_pct_2m).toBeGreaterThanOrEqual(0);
      expect(host.psi.io_full_pct_2m).toBeLessThanOrEqual(100);
    }
    expect(host.disks[0].total_bytes).toBeGreaterThan(0);
  }
  expect(data.containers).toHaveLength(6);
  if (data.containers.every((item: { sampled: boolean }) => !item.sampled)) {
    expect(prom).toMatchObject({ status: 'stale', reason: 'INCOMPLETE_SAMPLES' });
    await expect(board.getByText('앱별 표본 확인 불가')).toBeVisible();
  }
  expect(data.db.size_bytes).toBeGreaterThan(0);
  expect(data.run_queue).toMatchObject({ counts_scope: 'instance', limit_scope: 'instance' });
  await expect(board.getByRole('heading', { name: 'PostgreSQL' })).toBeVisible();
  await expect(board.getByRole('heading', { name: 'Dagster 실행 대기열' })).toBeVisible();
});

for (const width of [320, 390, 1440]) {
  test("Concierge 운영 개요 실데이터와 상세 메뉴 " + width, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    const responses = ['/dagster/runs', '/failures'].map(path => page.waitForResponse(
      res => new URL(res.url()).pathname === '/api/v1/admin/ops' + path,
    ));
    await login(page, '/ops/overview');
    for (const response of await Promise.all(responses)) expect(response.status()).toBe(200);
    await expect(page.getByTestId('concierge-overview')).toBeVisible();
    // 새 문서에서 실시간 배지가 셸보다 먼저 렌더링되면 공통 오류 감시가 실패한다.
    await page.reload();
    await expect(page.locator('[data-slot="ops-dashboard"]')).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    await page.goto('/ops?view=timeline');
    if (width < 1024) await page.locator('[data-slot="admin-shell-menu-button"]').click();
    const current = page.locator('[data-slot="app-menu-link"][aria-current="page"]:visible');
    await expect(current).toHaveCount(1);
    await expect(current).toHaveAttribute('href', '/ops');
    await page.locator('[data-slot="app-menu-link"][href="/ops?view=schedules"]:visible').click();
    await expect(page.getByRole('dialog', { name: '주요 메뉴' })).toHaveCount(0);
    await expect(page).toHaveURL(/view=schedules$/);
    await page.goto("/ops?view=dagster");
    await expect(page.getByTestId("concierge-common-dagster")).toBeVisible();
    await expect(page.locator('[data-slot="dagster-catalog-location"]').first()).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  });
}

for (const width of [320, 390, 1440]) {
  test(`공용 로그 탐색과 요청 상세 ${width}px`, async ({ page, observations }, info) => {
    await page.setViewportSize({ width, height: 844 });
    const path = '/api/v1/admin/ops/logs';
    const initial = page.waitForResponse(r => new URL(r.url()).pathname === path);
    await login(page, '/ops');
    const response = await initial;
    expect(response.status()).toBe(200);
    const envelope = await response.json();
    const panel = page.locator('[data-slot="ops-log-console"]');
    await expect(panel).toBeVisible();
    await expect(panel.getByRole('group', { name: '로그 원천' }).getByRole('button')).toHaveCount(5);
    const row = panel.locator('[data-slot="ops-log-row"]').first();
    if (!envelope.data.items.length) await panel.getByLabel('조회 기간').selectOption('1440');
    await expect(row).toBeVisible();
    await row.click();
    const sheet = page.getByRole('dialog', { name: '선택 로그 상세' });
    if (width < 1100) {
      await expectMobileLogDetail(page);
      await page.keyboard.press('Escape');
      await expect(sheet).toHaveCount(0);
      await expect(row).toBeFocused();
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    const id = envelope.data.items.find((r: { request_id?: string }) => r.request_id)?.request_id
      ?? envelope.meta.request_id;
    const timeline = page.waitForResponse(r => new URL(r.url()).pathname === '/api/v1/admin/ops/timeline/' + id);
    await page.goto('/ops?view=timeline&request=' + encodeURIComponent(id));
    const result = await timeline;
    expect(result.status()).toBe(200);
    expect(new URL(result.url()).searchParams.get('local_only')).toBe('true');
    const body = await result.json();
    expect(body.meta.sources.map((s: { name: string }) => s.name)).toEqual(['concierge']);
    expect(body.data.request_id).toBe(id);
    if (width < 1100) {
      await expectMobileLogDetail(page);
      await page.keyboard.press('Escape');
      await expect(sheet).toHaveCount(0);
    }
    if (width !== 1440) return;
    fault(info);
    observations.allowed.add('503:' + path);
    let state = 'empty';
    await page.route('**' + path + '?*', route => {
      if (state === 'failure') return route.fulfill({ status: 503, body: '' });
      const sources = [{
        name: 'concierge', status: state === 'partial' ? 'stale' : 'ok', checked_at: new Date().toISOString(),
      }];
      return route.fulfill({ json: {
        data: { items: [], first_cursor: 'empty' },
        meta: { ...envelope.meta, page: { page_size: 9, next_cursor: null }, sources },
      } });
    });
    await panel.getByLabel('필터 초기화').click();
    await expect(panel.getByText('조건에 맞는 기록이 없습니다.', { exact: false })).toBeVisible();
    state = 'partial';
    await panel.getByLabel('조회 기간').selectOption('15');
    await expect(panel.getByText(/현재 받은 기록에서/)).toBeVisible();
    state = 'failure';
    await panel.getByLabel('조회 기간').selectOption('60');
    await expect(panel.getByRole('alert')).toContainText('로그를 불러오지 못했습니다.');
  });
}

test.describe('공용 로그 터치', () => {
  test.use({ hasTouch: true });
  test('공용 로그 검색의 클릭 영역과 스크롤 위치를 유지한다', async ({ page }, info) => {
    fault(info);
    // 운영 데이터 양과 무관하게 긴 목록에서 짧은 검색 결과로 전환한다.
    const at = new Date().toISOString();
    const items = Array.from({ length: 9 }, (_, i) => ({
      at, source: 'system', level: 'INFO', app: 'concierge', log_id: String(i),
      message: i === 0 ? '검색 대상' : '일반 기록',
    }));
    const pending = Promise.withResolvers<void>();
    await page.route('**/api/v1/admin/ops/logs?*', async route => {
      const query = new URL(route.request().url()).searchParams;
      if (query.has('q')) await pending.promise;
      return route.fulfill({ json: {
        data: { first_cursor: 'start', items: query.has('q') ? items.slice(0, 1) : items },
        meta: { request_id: 'test', duration_ms: 1, generated_at: at, sources: [{ name: 'concierge', status: 'ok', checked_at: at }] },
      } });
    });
    await login(page, '/ops');
    const panel = page.locator('[data-slot="ops-log-console"]');
    const rows = panel.locator('[data-slot="ops-log-row"]');
    const input = panel.getByRole('textbox', { name: '로그 검색' });
    const buttons = panel.getByRole('group', { name: '로그 원천' }).getByRole('button');
    await expect(rows).toHaveCount(9);
    await expect(buttons).toHaveCount(5);
    await page.evaluate(() => document.fonts.ready.then(() => true));
    for (const width of [320, 414, 768, 1440, 390]) {
      await page.setViewportSize({ width, height: 850 });
      await expectLogControls(page);
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
      await input.click();
      await expect(input).toBeFocused();
    }

    const checkPosition = await captureLogSearchPosition(page, 100);
    await input.fill('검색');
    await expect(rows).toHaveCount(0);
    await checkPosition();
    pending.resolve();
    await expect(rows).toHaveCount(1);
    await checkPosition();
    await panel.getByLabel('검색 지우기').click();
    await expect(rows).toHaveCount(9);
    await checkPosition();
    await input.fill('검색');
    await expect(rows).toHaveCount(1);
    await panel.getByLabel('필터 초기화').click();
    await expect(rows).toHaveCount(9);
    await checkPosition();
  });
});

test('공용 API 호출 화면이 좁은 폭에서 열리고 권한 거부 시 기록을 지운다', async ({ page, observations }, info) => {
  await page.setViewportSize({ width: 390, height: 850 });
  const outbound = page.waitForResponse(r => new URL(r.url()).pathname === '/api/v1/admin/ops/calls/outbound');
  await login(page, '/ops?view=calls');
  expect((await outbound).status()).toBe(200);
  const explorer = page.locator('[data-slot="ops-call-explorer"]');
  await expect(explorer).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  fault(info);
  const path = '/api/v1/admin/ops/capabilities';
  observations.allowed.add('403:' + path);
  await page.route('**' + path, route => route.fulfill({ status: 403, json: {} }));
  await page.evaluate(() => window.dispatchEvent(new Event('focus')));
  await expect(explorer).toHaveCount(0);
  await expect(page.getByText(/세션 또는 권한을 확인할 수 없습니다/)).toBeVisible();
});

for (const width of [320, 390, 1440]) {
  test(`개별 호출 첫 오류와 재시도 결과를 구분한다 (${width}px)`, async ({ page, observations }, info) => {
    await page.setViewportSize({ width, height: 850 });
    // REST 회귀 시험의 새로고침마다 운영 WebSocket 티켓을 발급하지 않는다.
    // 인증과 조회 권한은 실제 응답을 유지하고 이 브라우저에서만 실시간 구독을 끈다.
    fault(info);
    await page.route(`**${capabilitiesPath}`, async route => {
      const response = await route.fetch();
      if (!response.ok()) return route.fulfill({ response });
      const body = await response.json();
      body.data.capabilities = body.data.capabilities.filter((name: string) => name !== 'live');
      await route.fulfill({ response, json: body });
    });
    const path = '/api/v1/admin/ops/calls/outbound/records';
    const tab = page.getByRole('tab', { name: '아웃바운드 호출', exact: true });
    await login(page, '/ops?view=calls');
    const live = page.waitForResponse(r => new URL(r.url()).pathname === path);
    await tab.click();
    expect((await live).status()).toBe(200);

    observations.allowed.add('503:' + path);
    let attempts = 0;
    const call = {
      call_id: 'sample-25', target: 'sample', method: 'GET', status: 200, duration_ms: 10,
      url: 'https://example.invalid/', started_at: '2026-12-14T00:00:00Z', ended_at: '2026-12-14T00:00:00.010Z',
    };
    await page.route(url => url.pathname === path, route => {
      if (++attempts === 1) return route.fulfill({ status: 503, json: {} });
      return route.fulfill({ json: { data: { items: attempts === 2 ? [] : [call] }, meta: {} } });
    });
    await page.reload({ waitUntil: 'domcontentloaded' });
    await tab.click();
    const error = page.locator('[data-slot="ops-list-error"]:visible');
    const empty = page.getByText('조건에 맞는 호출이 없습니다.', { exact: true });
    await expect(error).toContainText('호출 목록을 불러오지 못했습니다.');
    await expect(empty).toHaveCount(0);
    await error.getByRole('button').click();
    await expect(empty).toBeVisible();
    await expect(error).toHaveCount(0);
    expect(attempts).toBe(2);
    await page.reload({ waitUntil: 'domcontentloaded' });
    await tab.click();
    const detail = page.getByRole('link', { name: '호출 sample-25 상세' });
    await expect(detail).toHaveAttribute('href', '/ops?view=call&call=sample-25');
    await page.getByRole('tab', { name: '인바운드 요청', exact: true }).click();
    await tab.click();
    await expect(detail).toBeVisible();
    expect(attempts).toBe(3);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    await page.route('**/api/v1/admin/ops/calls/sample-25', route => route.fulfill({ json: { data: call, meta: {} } }));
    await detail.click();
    await expect(page.locator('dd').filter({ hasText: /^GET 200$/ })).toBeVisible();
  });
}
