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

test('운영 WebSocket이 연결되고 마지막 커서부터 재연결한다', async ({ page }) => {
  await page.addInitScript(path => {
    const NativeSocket = window.WebSocket;
    window.WebSocket = class extends NativeSocket {
      constructor(url: string | URL, protocols?: string | string[]) {
        super(url, protocols);
        if (new URL(String(url)).pathname === path) {
          window.addEventListener('ktc-e2e-disconnect', () => {
            if (this.readyState === NativeSocket.OPEN) this.close(4000);
          }, { once: true });
        }
      }
    };
  }, socketPath);

  const connections: { url: string; subscription?: Subscribe; ack: boolean; cursor?: string }[] = [];
  page.on('websocket', socket => {
    if (new URL(socket.url()).pathname !== socketPath) return;
    const connection: (typeof connections)[number] = { url: socket.url(), ack: false };
    connections.push(connection);
    socket.on('framesent', ({ payload }) => {
      const frame = JSON.parse(payload.toString()) as Frame;
      const subscription = frame.subs?.find(sub => sub.topic === topic);
      if (frame.type === 'subscribe' && subscription) {
        connection.subscription = subscription;
        connection.cursor = subscription.since;
      }
    });
    socket.on('framereceived', ({ payload }) => {
      const frame = JSON.parse(payload.toString()) as Frame;
      const subId = connection.subscription?.sub_id;
      if (!subId) return;
      if (frame.type === 'subscribed') connection.ack = true;
      const seq = frame.type === 'hb' ? frame.delivered_through?.[subId]
        : frame.type === 'event' && frame.sub_ids?.includes(subId) ? frame.seq : undefined;
      if (seq && connection.cursor && BigInt(seq) > BigInt(connection.cursor)) connection.cursor = seq;
    });
  });

  await login(page, '/jobs');
  await expect(page.locator('[data-slot="ops-live-badge"][data-state="live"]').first()).toBeVisible();
  await expect.poll(() => connections[0]?.ack).toBe(true);
  await page.evaluate(() => window.dispatchEvent(new Event('ktc-e2e-disconnect')));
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
    const open = (closeOnHello: boolean) => new Promise<number>(resolve => {
      const socket = new WebSocket(url, ['kt-ops-live.v1', ticket]);
      const timeout = setTimeout(() => { socket.close(); resolve(-1); }, 8_000);
      socket.addEventListener('message', ({ data }) => {
        if (closeOnHello && JSON.parse(data).type === 'hello') socket.close(1000);
      });
      socket.addEventListener('close', ({ code }) => {
        clearTimeout(timeout);
        resolve(code);
      }, { once: true });
    });
    return { first: await open(true), reused: await open(false) };
  }, { path: ticketPath, url: connections[1].url });
  expect(codes).toEqual({ first: 1000, reused: 4401 });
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
  expect(subscriptions).toEqual([expect.objectContaining({ topic, since: expect.stringMatching(/^\d+$/) })]);
  await expect(page.locator('[data-slot="ops-live-badge"][data-state="polling"]').first()).toBeVisible();
});
