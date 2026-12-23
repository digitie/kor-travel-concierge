// scripts/n150-live-ui-e2e.sh의 자격 파일 검사·값 비노출·인자 제한 계약.
// sudo·stat·docker·gate는 가짜로 바꿔 root 없이 돈다(실제 브라우저·운영 접속 없음).
import { afterEach, test } from 'node:test';
import assert from 'node:assert/strict';
import { spawn, spawnSync } from 'node:child_process';
import { chmodSync, copyFileSync, cpSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, symlinkSync, writeFileSync, existsSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const script = fileURLToPath(new URL('../../scripts/n150-live-ui-e2e.sh', import.meta.url));
const PASSWORD = 'pw-Zq8!value with space';

// 시험마다 만든 임시 폴더는 결과와 관계없이 그 시험이 끝날 때 지운다.
const roots = [];
afterEach(() => { for (const root of roots.splice(0)) rmSync(root, { recursive: true, force: true }); });

function sandbox() {
  const root = mkdtempSync(join(tmpdir(), 'ktc-live-e2e-'));
  roots.push(root);
  const bin = join(root, 'bin');
  mkdirSync(bin);
  const exe = (name, body) => {
    writeFileSync(join(bin, name), `#!/bin/bash\n${body}\n`);
    chmodSync(join(bin, name), 0o755);
  };
  // sudo: 권한 상승 없이 인자만 실행한다(가짜 stat이 PATH 앞에 남는다).
  exe('sudo', 'while [[ "$1" == -n || "$1" == -- ]]; do shift; done\n[[ "$1" == true ]] && exit 0\nexec "$@"');
  exe('stat', 'if [[ -d "${@: -1}" ]]; then echo "${FAKE_DIR_META:-0 700}"; else echo "${FAKE_FILE_META:-0 600}"; fi');
  exe('docker', 'printf "%s\\n" "$@" > "$FAKE_DOCKER_ARGS"\nprintf "%s\\n" "E2E_BASE_URL=$E2E_BASE_URL" "E2E_ADMIN_USERNAME=$E2E_ADMIN_USERNAME" "E2E_ADMIN_PASSWORD=$E2E_ADMIN_PASSWORD" "KTC_LIVE_E2E_WRITE=${KTC_LIVE_E2E_WRITE:-}" > "$FAKE_DOCKER_ENV"');
  exe('gate', 'exec "$@"');
  const credDir = join(root, 'secret');
  mkdirSync(credDir);
  const cred = join(credDir, 'concierge-e2e.env');
  return { root, bin, cred, args: join(root, 'docker-args'), env: join(root, 'docker-env') };
}

function run(box, { args = [], env = {}, bashFlags = [] } = {}) {
  const result = spawnSync('bash', [...bashFlags, box.script ?? script, ...args], {
    encoding: 'utf8',
    env: {
      PATH: `${box.bin}:/usr/bin:/bin`, HOME: box.root,
      KTC_LIVE_E2E_CREDENTIALS: box.cred, KTC_LIVE_E2E_GATE: join(box.bin, 'gate'),
      KTC_LIVE_E2E_DOCKER: join(box.bin, 'docker'),
      FAKE_DOCKER_ARGS: box.args, FAKE_DOCKER_ENV: box.env, ...env,
    },
  });
  const output = result.stdout + result.stderr;
  assert.ok(!output.includes(PASSWORD), '자격 값이 출력에 나왔습니다');
  return { ...result, output };
}

const validFile = `# e2e 전용\nE2E_ADMIN_USERNAME=admin\nE2E_ADMIN_PASSWORD="${PASSWORD}"\n`;

test('xtrace(bash -x) 실행은 자격 파일을 읽기 전에 거부한다', () => {
  const box = sandbox();
  writeFileSync(box.cred, validFile);
  const result = run(box, { bashFlags: ['-x'] });
  assert.equal(result.status, 2);
  assert.match(result.output, /xtrace/);
  assert.equal(existsSync(box.args), false);
});

test('설정·reporter를 바꾸는 인자는 거부한다', () => {
  const box = sandbox();
  writeFileSync(box.cred, validFile);
  for (const arg of ['--config', '-c', '--reporter=line', '--workers=4', 'live-forms-actions.spec.ts']) {
    const result = run(box, { args: [arg, 'x'] });
    assert.equal(result.status, 2, arg);
    assert.match(result.output, /허용하지 않는 인자/);
  }
  assert.equal(existsSync(box.args), false);
});

test('root 소유 0600이 아닌 자격 파일·디렉터리·심볼릭 링크는 거부한다', () => {
  const box = sandbox();
  writeFileSync(box.cred, validFile);
  for (const [env, pattern] of [
    [{ FAKE_FILE_META: '0 644' }, /root 소유·0600/],
    [{ FAKE_FILE_META: '1000 600' }, /root 소유·0600/],
    [{ FAKE_DIR_META: '1000 700' }, /디렉터리는 root 소유/],
    [{ FAKE_DIR_META: '0 777' }, /group·other 쓰기/],
  ]) {
    const result = run(box, { env });
    assert.equal(result.status, 4, JSON.stringify(env));
    assert.match(result.output, pattern);
  }
  const link = join(box.root, 'secret', 'link.env');
  symlinkSync(box.cred, link);
  const linked = run(box, { env: { KTC_LIVE_E2E_CREDENTIALS: link } });
  assert.equal(linked.status, 3);
  assert.match(linked.output, /일반 파일이 아닙니다/);
  const missing = run(box, { env: { KTC_LIVE_E2E_CREDENTIALS: join(box.root, 'secret', 'none.env') } });
  assert.equal(missing.status, 3);
  assert.equal(existsSync(box.args), false);
});

test('허용하지 않는 키·형식 오류·중복 키는 값 없이 행 번호만 알린다', () => {
  const box = sandbox();
  for (const [content, pattern] of [
    [`${validFile}KTC_ADMIN_PASSWORD_HASH=${PASSWORD}\n`, /4행의 키 KTC_ADMIN_PASSWORD_HASH는 허용하지 않습니다/],
    [`${validFile}${PASSWORD}\n`, /4행이 KEY=VALUE 형식이 아닙니다/],
    [`${validFile}E2E_ADMIN_PASSWORD=${PASSWORD}\n`, /E2E_ADMIN_PASSWORD가 두 번/],
    ['E2E_ADMIN_USERNAME=admin\n', /E2E_ADMIN_PASSWORD가 없습니다/],
    [`${validFile}E2E_BASE_URL=https://example.test/login\n`, /경로 없이/],
    [`${validFile}E2E_BASE_URL=http://concierge.example.test\n`, /loopback이 아니면 https/],
  ]) {
    writeFileSync(box.cred, content);
    const result = run(box);
    assert.equal(result.status, 2, content);
    assert.match(result.output, pattern);
  }
  assert.equal(existsSync(box.args), false);
});

test('정상 자격은 이름만 docker argv에 싣고 값은 환경변수로 넘기며, 읽기 전용 설정만 돈다', () => {
  const box = sandbox();
  writeFileSync(box.cred, `${validFile}export E2E_BASE_URL='https://concierge.example.test/'\n`);
  const result = run(box, { args: ['--grep', '로그인'] });
  assert.equal(result.status, 0, result.output);
  const argv = readFileSync(box.args, 'utf8');
  assert.ok(!argv.includes(PASSWORD));
  assert.match(argv, /^--env\nE2E_ADMIN_PASSWORD$/m);
  assert.match(argv, /^LIVE_E2E_CONFIG=playwright\.live-ui\.config\.ts$/m);
  assert.match(argv, /^LIVE_E2E_REDACT=E2E_ADMIN_PASSWORD$/m);
  assert.match(argv, /^mcr\.microsoft\.com\/playwright:v[0-9.]+-noble$/m);
  assert.match(argv, /^--grep\n로그인$/m);
  assert.doesNotMatch(argv, /KTC_LIVE_E2E_WRITE/);
  assert.match(argv, /^PLAYWRIGHT_NO_COPY_PROMPT=1$/m);
  assert.match(argv, /^LIVE_E2E_SECRET_VARS=E2E_ADMIN_PASSWORD,E2E_ADMIN_USERNAME$/m);
  assert.match(argv, /^--shm-size=1g$/m);
  assert.doesNotMatch(argv, /--ipc=host/);
  // 컨테이너에는 tests/만 싣는다.
  assert.match(argv, /\/tests:\/work$/m);
  const env = readFileSync(box.env, 'utf8');
  assert.match(env, /^E2E_BASE_URL=https:\/\/concierge\.example\.test$/m);
  assert.match(env, /^E2E_ADMIN_USERNAME=admin$/m);
  assert.ok(env.includes(`E2E_ADMIN_PASSWORD=${PASSWORD}\n`));
  assert.match(env, /^KTC_LIVE_E2E_WRITE=$/m);
  assert.match(result.output, /값은 출력하지 않습니다/);
});

test('대상 URL 기본값은 loopback UI이고, 쓰기 스펙은 KTC_LIVE_E2E_WRITE=1일 때만 넘긴다', () => {
  const box = sandbox();
  writeFileSync(box.cred, validFile);
  const result = run(box, { env: { KTC_LIVE_E2E_WRITE: '1' } });
  assert.equal(result.status, 0, result.output);
  assert.match(readFileSync(box.args, 'utf8'), /^--env\nKTC_LIVE_E2E_WRITE$/m);
  const env = readFileSync(box.env, 'utf8');
  assert.match(env, /^E2E_BASE_URL=http:\/\/127\.0\.0\.1:12605$/m);
  assert.match(env, /^KTC_LIVE_E2E_WRITE=1$/m);
  assert.equal(run(box, { env: { KTC_LIVE_E2E_WRITE: 'yes' } }).status, 2);
});

test('test gate가 없으면 실행하지 않는다', () => {
  const box = sandbox();
  writeFileSync(box.cred, validFile);
  const result = run(box, { env: { KTC_LIVE_E2E_GATE: join(box.root, 'missing-gate.sh') } });
  assert.equal(result.status, 2);
  assert.match(result.output, /test gate/);
  assert.equal(existsSync(box.args), false);
});

test('경로 중간의 심볼릭 링크와 없는 docker 실행 파일은 거부한다', () => {
  const box = sandbox();
  writeFileSync(box.cred, validFile);
  const linkedDir = join(box.root, 'linked');
  symlinkSync(join(box.root, 'secret'), linkedDir);
  const viaLink = run(box, { env: { KTC_LIVE_E2E_CREDENTIALS: join(linkedDir, 'concierge-e2e.env') } });
  assert.equal(viaLink.status, 3);
  assert.match(viaLink.output, /심볼릭 링크/);
  const noDocker = run(box, { env: { KTC_LIVE_E2E_DOCKER: join(box.root, 'no-docker') } });
  assert.equal(noDocker.status, 2);
  assert.match(noDocker.output, /docker 실행 파일이 없습니다/);
  assert.equal(existsSync(box.args), false);
});

test('live 설정의 모든 시험 파일은 운영 write 차단을 건다', () => {
  const testsDir = fileURLToPath(new URL('..', import.meta.url));
  const config = readFileSync(join(testsDir, 'playwright.live-ui.config.ts'), 'utf8');
  assert.match(config, /globalSetup: '\.\/e2e\/live-login-preflight\.ts'/);
  assert.match(config, /trace: 'off'/);
  const files = [...config.matchAll(/'([\w-]+\.spec\.ts)'/g)].map(match => match[1]);
  assert.equal(files.length, 6);
  for (const file of files) {
    const source = readFileSync(join(testsDir, 'e2e', file), 'utf8');
    assert.ok(source.includes("from './live-ui-fixtures'") || source.includes('live-write-guard'), file);
  }
  assert.ok(readFileSync(join(testsDir, 'playwright.config.ts'), 'utf8').includes("testIgnore: ['**/*.write.live.spec.ts']"));
});

test('설치 키는 lockfile·Node/npm·이미지 해시로 docker에 넘기고, 같은 입력이면 같다', () => {
  const box = sandbox();
  writeFileSync(box.cred, validFile);
  const keyOf = (env = {}) => {
    const result = run(box, { env });
    assert.equal(result.status, 0, result.output);
    const match = readFileSync(box.args, 'utf8').match(/^LIVE_E2E_INSTALL_KEY=([0-9a-f]{64})$/m);
    assert.ok(match, 'LIVE_E2E_INSTALL_KEY가 없습니다');
    return match[1];
  };
  const key = keyOf();
  assert.equal(keyOf(), key);
  assert.notEqual(keyOf({ KTC_LIVE_E2E_IMAGE: 'mcr.microsoft.com/playwright:v0.0.0-noble' }), key);
  assert.match(readFileSync(box.args, 'utf8'), /^LIVE_E2E_FORCE_NPM_CI=0$/m);
  keyOf({ KTC_LIVE_E2E_FORCE_NPM_CI: '1' });
  assert.match(readFileSync(box.args, 'utf8'), /^LIVE_E2E_FORCE_NPM_CI=1$/m);
  assert.equal(run(box, { env: { KTC_LIVE_E2E_FORCE_NPM_CI: 'yes' } }).status, 2);
});

test('강제 재설치와 검사 생략을 함께 쓰거나 잠금 대기 시간이 숫자가 아니면 거부한다', () => {
  const box = sandbox();
  writeFileSync(box.cred, validFile);
  const both = run(box, { env: { KTC_LIVE_E2E_FORCE_NPM_CI: '1', KTC_LIVE_E2E_SKIP_NPM_CI: '1' } });
  assert.equal(both.status, 2);
  assert.match(both.output, /함께 쓸 수 없습니다/);
  for (const wait of ['0', '-1', '1m', '100000'])
    assert.equal(run(box, { env: { KTC_LIVE_E2E_LOCK_WAIT: wait } }).status, 2, wait);
  assert.equal(existsSync(box.args), false);
  assert.equal(run(box).status, 0);
  assert.match(readFileSync(box.args, 'utf8'), /^LIVE_E2E_LOCK_WAIT=900$/m);
});

// 여기부터는 컨테이너 안 설치 단계를 실제로 실행한다. 러너를 작은 가짜 저장소에 복사하고, docker 대신 fake-container-docker.mjs가
// 컨테이너 스크립트를 돌린다. 가짜 npm이 부른 횟수와 인자를 남긴다.
const helper = name => fileURLToPath(new URL(`./${name}`, import.meta.url));
const LOCK = {
  lockfileVersion: 3,
  packages: {
    '': { name: 'fixture' },
    'node_modules/@playwright/test': { version: '1.65.0', integrity: 'sha512-a' },
    'node_modules/playwright': { version: '1.65.0', integrity: 'sha512-p' },
    'node_modules/typescript': { version: '5.9.3', integrity: 'sha512-b' },
  },
};

function installSandbox() {
  const box = sandbox();
  writeFileSync(box.cred, validFile);
  const repo = join(box.root, 'repo');
  const tests = join(repo, 'tests');
  mkdirSync(join(repo, 'scripts'), { recursive: true });
  mkdirSync(join(tests, 'scripts'), { recursive: true });
  const runner = join(repo, 'scripts', 'n150-live-ui-e2e.sh');
  copyFileSync(script, runner);
  cpSync(helper('install-probe'), join(tests, 'scripts', 'install-probe'), { recursive: true });
  copyFileSync(helper('verify-node-modules-lock.mjs'), join(tests, 'scripts', 'verify-node-modules-lock.mjs'));
  writeFileSync(join(tests, 'playwright.live-ui.config.ts'), '');
  writeFileSync(join(tests, 'package.json'), JSON.stringify({ devDependencies: { '@playwright/test': '1.65.0' } }, null, 2));
  writeFileSync(join(tests, 'package-lock.json'), JSON.stringify(LOCK));
  writeFileSync(join(tests, '.npmrc'), 'engine-strict=true\n');
  writeFileSync(join(box.bin, 'docker'), `#!/bin/bash\nexec "${process.execPath}" "${helper('fake-container-docker.mjs')}" "$@"\n`);
  const volumes = join(box.root, 'volumes');
  mkdirSync(volumes);
  const log = join(box.root, 'container-log');
  const modules = join(volumes, 'ktc-live-e2e-node-modules');
  const stamp = join(modules, '.live-e2e-install-key');
  // 한 번 돌리고 그 실행에서 npm ci와 Playwright가 몇 번 불렸는지 돌려준다.
  const live = (env = {}) => {
    rmSync(log, { force: true });
    const result = run({ ...box, script: runner }, {
      env: { FAKE_VOLUMES: volumes, FAKE_CONTAINER_LOG: log, ...env },
    });
    const lines = existsSync(log) ? readFileSync(log, 'utf8').trim().split('\n') : [];
    assert.deepEqual(lines.filter(line => line.startsWith('network ')), [], '시험이 네트워크를 쓰려 했습니다');
    // 자격 값은 운영 시험을 돌리는 Playwright와 그 출력을 가리는 단계에만 보인다.
    const forTests = line => /^(playwright|node playwright) test /.test(line) && !line.includes(' --list')
      || /^node -e (filter|scrub|summary) /.test(line);
    const playwright = lines.filter(line => line.startsWith('playwright test --config playwright.live-ui.config.ts'));
    assert.deepEqual(lines.filter(line => line.endsWith('secrets=1') && !forTests(line)), [], '준비 단계에 자격 값이 보입니다');
    assert.deepEqual(playwright.filter(line => !line.endsWith('secrets=1')), [], 'Playwright에 자격 값이 없습니다');
    return {
      status: result.status, output: result.output,
      installs: lines.filter(line => line.startsWith('npm ci ')),
      nodeBuilds: lines.filter(line => line.startsWith('npm install --global ')).length,
      downloads: lines.filter(line => line.startsWith('download ')).length,
      playwright: playwright.length,
      mode: result.output.match(/^live_e2e_npm=(\S+)/m)?.[1],
    };
  };
  const expectRun = (env, mode) => {
    const seen = live(env);
    assert.equal(seen.status, 0, seen.output);
    assert.equal(seen.mode, mode, seen.output);
    assert.equal(seen.installs.length, mode === 'install' ? 1 : 0, seen.installs.join('\n'));
    assert.equal(seen.playwright, 1);
    return seen;
  };
  const npmCache = join(volumes, 'ktc-live-e2e-npm-cache');
  const nodeCache = join(npmCache, '_live-e2e-node');
  const nodeRoot = () => join(nodeCache, readdirSync(nodeCache).find(name => /-npm[0-9.]+$/.test(name)));
  const nodeBin = () => join(nodeRoot(), 'bin');
  const tarball = () => join(nodeCache, readdirSync(nodeCache).find(name => name.endsWith('.tar.gz')));
  const editRunner = (from, to) => {
    const text = readFileSync(runner, 'utf8');
    assert.equal(text.split(from).length, 2, `러너에서 한 번만 나와야 합니다: ${from}`);
    writeFileSync(runner, text.replace(from, to));
  };
  return {
    root: box.root, bin: box.bin, tests, modules, stamp, volumes, lock: join(npmCache, '.live-e2e.lock'),
    nodeRoot, nodeBin, tarball, editRunner, live, expectRun,
  };
}

test('설치 단계: 첫 실행만 npm ci를 하고, 같은 입력의 다음 실행은 건너뛴다', () => {
  const box = installSandbox();
  const first = box.expectRun({}, 'install');
  // 우선순위를 낮추고, cache를 먼저 보고, 자격 값을 넘기지 않는다.
  assert.equal(first.installs[0], 'npm ci --no-audit --no-fund --engine-strict --strict-peer-deps --ignore-scripts --prefer-offline cpu=1 io=1 secrets=0');
  assert.match(readFileSync(box.stamp, 'utf8'), /^[0-9a-f]{64}\n$/);
  assert.equal(first.nodeBuilds, 1);
  assert.equal(box.expectRun({}, 'reuse').nodeBuilds, 0);
});

test('설치 단계: 키가 같아도 트리가 lockfile과 다르면 다시 설치한다', () => {
  const box = installSandbox();
  box.expectRun({}, 'install');
  writeFileSync(join(box.modules, 'typescript', 'package.json'), JSON.stringify({ version: '5.0.0' }));
  box.expectRun({}, 'install');
  assert.equal(JSON.parse(readFileSync(join(box.modules, 'typescript', 'package.json'), 'utf8')).version, '5.9.3');
  box.expectRun({}, 'reuse');
});

test('설치 단계: 설치가 실패하거나 결과가 lockfile과 다르면 멈추고 키를 남기지 않는다', () => {
  for (const mode of ['fail', 'fail-early', 'wrong-tree', 'broken-cli', 'list-exit-1']) {
    const box = installSandbox();
    const seen = box.live({ FAKE_NPM_MODE: mode });
    assert.equal(seen.installs.length, 1, mode);
    assert.notEqual(seen.status, 0, mode);
    assert.equal(seen.playwright, 0, mode);
    assert.equal(existsSync(box.stamp), false, mode);
    box.expectRun({}, 'install');
  }
});

test('설치 단계: KTC_LIVE_E2E_FORCE_NPM_CI=1은 재사용할 수 있어도 다시 설치한다', () => {
  const box = installSandbox();
  box.expectRun({}, 'install');
  // npm이 버전만 답하고 설치는 못 하게 망가져도, 볼륨을 지우지 않고 강제 옵션으로 풀린다.
  writeFileSync(join(box.nodeBin(), 'npm'), '#!/bin/bash\n[[ "$1" == --version ]] && { echo 12.2.3; exit 0; }\nexit 95\n');
  assert.equal(box.expectRun({ KTC_LIVE_E2E_FORCE_NPM_CI: '1' }, 'install').nodeBuilds, 1);
  assert.equal(box.expectRun({}, 'reuse').nodeBuilds, 0);
});

test('설치 단계: 캐시한 node나 npm이 실행되지 않으면 스스로 다시 만든다', () => {
  for (const name of ['node', 'npm']) {
    const box = installSandbox();
    box.expectRun({}, 'install');
    writeFileSync(join(box.nodeBin(), name), '');
    assert.equal(box.expectRun({}, 'reuse').nodeBuilds, 1, name);
    assert.equal(box.expectRun({}, 'reuse').nodeBuilds, 0, name);
  }
});

test('설치 단계: .bin이 없거나 Playwright 파일이 비면 다시 설치한다', () => {
  for (const damage of [
    box => rmSync(join(box.modules, '.bin'), { recursive: true }),
    box => writeFileSync(join(box.modules, '@playwright', 'test', 'cli.js'), ''),
    // --version은 통과하지만 시험을 읽지 못한다.
    box => writeFileSync(join(box.modules, 'playwright', 'lib', 'index.js'), ''),
  ]) {
    const box = installSandbox();
    box.expectRun({}, 'install');
    damage(box);
    box.expectRun({}, 'install');
    box.expectRun({}, 'reuse');
  }
});

test('설치 단계: lockfile·package.json·.npmrc·이미지가 바뀌면 트리가 맞아도 다시 설치한다', () => {
  const box = installSandbox();
  box.expectRun({}, 'install');
  // 모두 트리 검사는 그대로 통과하는 변경이다 — 재설치를 정하는 것은 설치 키뿐이다.
  const changed = structuredClone(LOCK);
  changed.packages['node_modules/typescript'].integrity = 'sha512-c';
  for (const [file, content] of [
    ['package-lock.json', JSON.stringify(changed)],
    ['package.json', JSON.stringify({ private: true, devDependencies: { '@playwright/test': '1.65.0' } }, null, 2)],
    ['.npmrc', 'engine-strict=true\nfund=false\n'],
  ]) {
    writeFileSync(join(box.tests, file), content);
    box.expectRun({}, 'install');
    box.expectRun({}, 'reuse');
  }
  box.expectRun({ KTC_LIVE_E2E_IMAGE: 'mcr.microsoft.com/playwright:v0.0.0-noble' }, 'install');
});

test('설치 단계: Node·npm 버전, npm ci 옵션, 아키텍처가 바뀌면 설치 키가 달라진다', () => {
  // 컨테이너 단계까지 가지 않고 docker에 넘긴 키만 본다. 아키텍처는 가짜 uname으로 바꾼다.
  const box = installSandbox();
  const args = join(box.root, 'key-args');
  writeFileSync(join(box.bin, 'docker'), '#!/bin/bash\nprintf "%s\\n" "$@" > "$FAKE_DOCKER_ARGS"\n');
  const uname = machine => {
    writeFileSync(join(box.bin, 'uname'), `#!/bin/bash\necho ${machine}\n`);
    chmodSync(join(box.bin, 'uname'), 0o755);
  };
  const keyOf = () => {
    const seen = box.live({ FAKE_DOCKER_ARGS: args });
    assert.equal(seen.status, 0, seen.output);
    return readFileSync(args, 'utf8').match(/^LIVE_E2E_INSTALL_KEY=([0-9a-f]{64})$/m)[1];
  };
  uname('x86_64');
  const keys = [keyOf()];
  uname('aarch64');
  keys.push(keyOf());
  for (const [from, to] of [
    ['node_version="26.15.1"', 'node_version="26.15.2"'],
    ['npm_version="12.2.3"', 'npm_version="12.2.4"'],
    [' --ignore-scripts --prefer-offline"', ' --prefer-offline"'],
  ]) {
    box.editRunner(from, to);
    keys.push(keyOf());
  }
  assert.equal(new Set(keys).size, 5, keys.join('\n'));
});

test('설치 단계: 재설치가 시작하자마자 실패해도 이전 설치 키를 남기지 않는다', () => {
  const box = installSandbox();
  box.expectRun({}, 'install');
  const seen = box.live({ KTC_LIVE_E2E_FORCE_NPM_CI: '1', FAKE_NPM_MODE: 'fail-early' });
  assert.notEqual(seen.status, 0);
  assert.equal(seen.playwright, 0);
  assert.equal(existsSync(box.stamp), false);
  box.expectRun({}, 'install');
});

test('설치 단계: Node ready 표식이 없거나 다르면 다시 만든다', () => {
  const box = installSandbox();
  box.expectRun({}, 'install');
  const ready = () => join(box.nodeRoot(), '.live-e2e-node-ready');
  for (const damage of [() => rmSync(ready()), () => writeFileSync(ready(), '이전 tarball의 표식\n')]) {
    damage();
    assert.equal(box.expectRun({}, 'reuse').nodeBuilds, 1);
    assert.equal(box.expectRun({}, 'reuse').nodeBuilds, 0);
  }
});

test('설치 단계: 캐시한 Node tarball이 바뀌었으면 다시 받고, 받은 파일도 다르면 멈춘다', () => {
  const box = installSandbox();
  assert.equal(box.expectRun({}, 'install').downloads, 0);
  const tampered = readFileSync(join(box.volumes, 'stage', 'tampered.tar.gz'));
  const original = readFileSync(join(box.volumes, 'stage', 'original.tar.gz'));
  writeFileSync(box.tarball(), tampered);
  const force = { KTC_LIVE_E2E_FORCE_NPM_CI: '1' };
  const bad = box.live({ ...force, FAKE_DOWNLOAD: 'bad' });
  assert.equal(bad.downloads, 1);
  assert.equal(bad.status, 1, bad.output);
  assert.match(bad.output, /SHA-256 불일치/);
  assert.equal(bad.nodeBuilds, 0);
  assert.equal(bad.playwright, 0);
  assert.equal(box.expectRun({ ...force, FAKE_DOWNLOAD: 'good' }, 'install').downloads, 1);
  assert.deepEqual(readFileSync(box.tarball()), original);
  assert.equal(existsSync(join(box.nodeRoot(), 'tampered')), false);
});

test('설치 단계: 다른 러너가 잠그고 있으면 안내하고 기다리며, 제한 시간이 지나면 멈춘다', async () => {
  const box = installSandbox();
  box.expectRun({}, 'install');
  const hold = async seconds => {
    const holder = spawn('bash', ['-c', 'exec 9>"$1"; flock 9; echo ready; exec sleep "$2"', 'hold', box.lock, String(seconds)], { stdio: ['ignore', 'pipe', 'inherit'] });
    await new Promise((resolve, reject) => { holder.stdout.once('data', resolve); holder.once('error', reject); });
    return holder;
  };
  const holder = await hold(90);
  try {
    const started = Date.now();
    const blocked = box.live({ KTC_LIVE_E2E_LOCK_WAIT: '1' });
    assert.ok(Date.now() - started < 30_000, '정한 시간보다 오래 기다렸습니다');
    assert.equal(blocked.status, 1, blocked.output);
    assert.match(blocked.output, /live_e2e_lock=wait .*최대 1초/);
    assert.match(blocked.output, /1초 안에 끝나지 않았습니다/);
    assert.equal(blocked.playwright, 0);
    assert.equal(blocked.mode, undefined);
  } finally { holder.kill('SIGKILL'); }
  await hold(2);
  assert.match(box.expectRun({ KTC_LIVE_E2E_LOCK_WAIT: '120' }, 'reuse').output, /live_e2e_lock=wait/);
  assert.doesNotMatch(box.expectRun({}, 'reuse').output, /live_e2e_lock/);
});

test('설치 단계: KTC_LIVE_E2E_SKIP_NPM_CI=1은 검사와 설치를 모두 건너뛴다', () => {
  const box = installSandbox();
  box.expectRun({}, 'install');
  writeFileSync(join(box.modules, 'typescript', 'package.json'), JSON.stringify({ version: '5.0.0' }));
  box.expectRun({ KTC_LIVE_E2E_SKIP_NPM_CI: '1' }, 'reuse-unchecked');
  // 설치된 Playwright가 없으면 npx로 최신 버전을 받지 않고 멈춘다.
  for (const damage of [
    () => rmSync(join(box.modules, '.bin', 'playwright')),
    () => { for (const name of readdirSync(box.modules)) rmSync(join(box.modules, name), { recursive: true }); },
  ]) {
    damage();
    const seen = box.live({ KTC_LIVE_E2E_SKIP_NPM_CI: '1' });
    assert.equal(seen.status, 1, seen.output);
    assert.match(seen.output, /설치된 Playwright가 없습니다/);
    assert.equal(seen.playwright, 0);
  }
});
