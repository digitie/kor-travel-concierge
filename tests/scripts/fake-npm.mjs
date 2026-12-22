// 가짜 npm. `install --global npm@X`는 버전 파일을 바꾸고, `ci`는 package-lock.json대로 node_modules를 새로 만든다
// (진짜처럼 기존 내용과 표식을 먼저 지운다). 첫 인자는 이 npm의 버전 파일이다.
import { appendFileSync, chmodSync, mkdirSync, readFileSync, readdirSync, rmSync, symlinkSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';

const [versionFile, command, ...rest] = process.argv.slice(2);
const { FAKE_CONTAINER_LOG, FAKE_NPM_MODE, LOW_CPU, LOW_IO, E2E_ADMIN_PASSWORD, E2E_ADMIN_USERNAME } = process.env;
appendFileSync(FAKE_CONTAINER_LOG, `npm ${[command, ...rest].join(' ')} cpu=${LOW_CPU ?? 0} io=${LOW_IO ?? 0} secrets=${E2E_ADMIN_PASSWORD || E2E_ADMIN_USERNAME ? 1 : 0}\n`);
if (command === '--version') {
  console.log(readFileSync(versionFile, 'utf8'));
  process.exit(0);
}
if (command === 'install') {
  writeFileSync(versionFile, rest.at(-1).replace('npm@', ''));
  process.exit(0);
}
if (command !== 'ci') process.exit(96);
if (FAKE_NPM_MODE === 'fail-early') process.exit(1); // 기존 node_modules를 지우기 전에 실패한다.
for (const entry of readdirSync('node_modules')) rmSync(join('node_modules', entry), { recursive: true, force: true });
const { packages } = JSON.parse(readFileSync('package-lock.json', 'utf8'));
for (const [key, { version }] of Object.entries(packages)) {
  if (!key) continue;
  mkdirSync(key, { recursive: true });
  writeFileSync(join(key, 'package.json'), JSON.stringify({ version: FAKE_NPM_MODE === 'wrong-tree' ? '0.0.1' : version }));
}
const cli = 'node_modules/@playwright/test/cli.js';
// 가짜 Playwright. 부른 인자를 남기고, `--list`는 진짜처럼 시험 라이브러리와 설정을 읽어야 목록을 낸다.
writeFileSync(cli, FAKE_NPM_MODE === 'broken-cli' ? '' : `#!/usr/bin/env node
const { appendFileSync, existsSync } = require('node:fs');
const args = process.argv.slice(2);
const { FAKE_CONTAINER_LOG, E2E_ADMIN_PASSWORD, E2E_ADMIN_USERNAME } = process.env;
appendFileSync(FAKE_CONTAINER_LOG, 'playwright ' + args.join(' ') + ' secrets=' + (E2E_ADMIN_PASSWORD || E2E_ADMIN_USERNAME ? 1 : 0) + '\\n');
const { test, defineConfig } = require(process.cwd() + '/node_modules/@playwright/test/index.js');
if (typeof test !== 'function' || typeof defineConfig !== 'function') process.exit(1);
if (!existsSync(args[args.indexOf('--config') + 1])) process.exit(1);
if (args.includes('--list')) console.log('Total: 1 test in 1 file');
${FAKE_NPM_MODE === 'list-exit-1' ? 'process.exitCode = 1;' : ''}
`);
chmodSync(cli, 0o755);
// 시험 라이브러리. 진짜처럼 @playwright/test가 playwright/lib/index.js를 읽는다(volume이 심볼릭 링크라 상대 경로로 적는다).
writeFileSync('node_modules/@playwright/test/index.js', "module.exports = require('../../playwright/lib/index.js');\n");
mkdirSync('node_modules/playwright/lib');
writeFileSync('node_modules/playwright/lib/index.js', 'module.exports = { test() {}, defineConfig() {} };\n');
mkdirSync('node_modules/.bin');
symlinkSync('../@playwright/test/cli.js', 'node_modules/.bin/playwright');
if (FAKE_NPM_MODE === 'fail') process.exit(1);
