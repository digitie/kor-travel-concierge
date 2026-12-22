// n150-live-ui-e2e.test.mjs가 docker 대신 쓰는 실행기 — 러너가 넘긴 컨테이너 안 스크립트를 그대로 실행한다.
//
// `docker run` 인자를 읽어 -e 값을 환경에 넣고, -v로 붙인 컨테이너 경로를 임시 디렉터리로 바꾼 뒤 `bash -c <스크립트>`를 돌린다.
// 스크립트의 판단(재사용·설치·표식)은 손대지 않는다. 가짜로 두는 것은 무거운 도구(Node tarball, npm, Playwright)뿐이다.
// 네트워크에는 나가지 않는다: 내려받기에 쓰일 수 있는 명령은 container-log에 `network`를 남기고 실패한다.
// Node tarball 내려받기는 FAKE_DOWNLOAD=good|bad일 때만 흉내 낸다(bad는 풀리기는 하지만 내용이 다른 tarball).
// node·npm·Playwright는 불릴 때마다 자격 값이 보였는지를 `secrets=0|1`로 남긴다.
import { createHash } from 'node:crypto';
import { chmodSync, copyFileSync, existsSync, mkdirSync, readFileSync, symlinkSync, writeFileSync } from 'node:fs';
import { spawnSync } from 'node:child_process';
import { join } from 'node:path';

const volumes = process.env.FAKE_VOLUMES;
const log = process.env.FAKE_CONTAINER_LOG;
const args = process.argv.slice(2);
if (args.shift() !== 'run') throw new Error('docker run만 흉내 낸다');

const env = { ...process.env };
const mounts = [];
let workdir;
while (args[0]?.startsWith('-')) {
  const flag = args.shift();
  if (flag === '-e') {
    const [, name, value] = args.shift().match(/^([^=]+)=([\s\S]*)$/);
    env[name] = value;
  } else if (flag === '-v') {
    const [, source, target] = args.shift().match(/^(.*):(\/[^:]*)$/);
    const named = !source.startsWith('/');
    const host = named ? join(volumes, source) : source;
    if (named) mkdirSync(host, { recursive: true });
    mounts.push([target, host]);
  } else if (flag === '-w') workdir = args.shift();
  else if (flag === '--env' || flag === '--network') args.shift();
  else if (!['--rm', '--init', '--shm-size=1g'].includes(flag)) throw new Error(`모르는 docker 인자: ${flag}`);
}
const image = args.shift();
if (!image?.startsWith('mcr.microsoft.com/playwright')) throw new Error(`이미지가 아니다: ${image}`);
if (args.shift() !== 'bash' || args.shift() !== '-c') throw new Error('bash -c 실행이 아니다');

// 긴 경로부터 바꾼다(/work/node_modules volume이 /work bind보다 먼저다).
mounts.sort((a, b) => b[0].length - a[0].length);
const mapPath = text => mounts.reduce((acc, [target, host]) => acc.split(target).join(host), text);
const work = mounts.find(([target]) => target === '/work')[1];
const modules = mounts.find(([target]) => target === '/work/node_modules')[1];
if (!existsSync(join(work, 'node_modules'))) symlinkSync(modules, join(work, 'node_modules'), 'dir');
for (const name of Object.keys(env)) if (name.startsWith('LIVE_E2E_')) env[name] = mapPath(env[name]);

const SECRETS = 'secrets=$([[ -n "${E2E_ADMIN_PASSWORD:-}${E2E_ADMIN_USERNAME:-}" ]] && echo 1 || echo 0)';
const exe = (dir, name, body) => {
  mkdirSync(dir, { recursive: true });
  writeFileSync(join(dir, name), `#!/bin/bash\n${body}\n`);
  chmodSync(join(dir, name), 0o755);
};
// Node tarball은 진짜 tar다. 안의 node는 이 Node로 넘기고 npm은 fake-npm.mjs로 넘긴다.
// 러너의 SHA-256 검사는 진짜 sha256sum이 한다. 기대 값만 이 tarball의 해시로 바꾼다.
const arch = { x64: 'x64', arm64: 'arm64' }[process.arch];
const nodeCache = join(mounts.find(([target]) => target === '/tmp/.npm')[1], '_live-e2e-node');
const dist = `node-v${env.LIVE_E2E_NODE_VERSION}-linux-${arch}`;
const tarball = join(nodeCache, `${dist}.tar.gz`);
const stage = join(volumes, 'stage');
const original = join(stage, 'original.tar.gz');
if (!existsSync(original)) {
  mkdirSync(nodeCache, { recursive: true });
  const nodeBin = join(stage, dist, 'bin');
  // `node -e`는 뒤에 오는 첫 인자(filter·scrub·summary)로, 나머지는 파일 이름과 다음 인자로 적는다.
  exe(nodeBin, 'node', `if [[ "$1" == -e ]]; then what="-e \${3:-}"; else what="\${1##*/} \${2:-}"; fi
echo "node $what ${SECRETS}" >> "$FAKE_CONTAINER_LOG"
[[ "$1" == --version ]] && { echo "v$FAKE_NODE_VERSION"; exit 0; }
exec "${process.execPath}" "$@"`);
  exe(nodeBin, 'npm', `exec "${process.execPath}" "${join(import.meta.dirname, 'fake-npm.mjs')}" "$(dirname "$0")/npm-version" "$@"`);
  exe(nodeBin, 'npx', 'echo "network npx" >> "$FAKE_CONTAINER_LOG"\nexit 99');
  writeFileSync(join(nodeBin, 'npm-version'), '11.0.0');
  const pack = file => { if (spawnSync('tar', ['-czf', file, '-C', stage, dist]).status !== 0) throw new Error('tar 실패'); };
  pack(original);
  copyFileSync(original, tarball);
  writeFileSync(join(stage, dist, 'tampered'), '');
  pack(join(stage, 'tampered.tar.gz'));
}
env.FAKE_NODE_VERSION = env.LIVE_E2E_NODE_VERSION;
env[`LIVE_E2E_NODE_SHA256_${arch.toUpperCase()}`] = createHash('sha256').update(readFileSync(original)).digest('hex');
const bin = join(volumes, 'bin');
// 캐시한 Node가 PATH에 오르기 전의 node·npm·npx는 이미지의 것이고, 러너는 그 node로 tarball을 내려받는다.
for (const name of ['node', 'npm', 'npx', 'curl', 'wget'])
  exe(bin, name, `echo "network ${name}" >> "$FAKE_CONTAINER_LOG"\necho "error: 시험이 네트워크를 쓰려 했다(${name})" >&2\nexit 99`);
if (env.FAKE_DOWNLOAD) {
  const source = join(stage, env.FAKE_DOWNLOAD === 'good' ? 'original.tar.gz' : 'tampered.tar.gz');
  exe(bin, 'node', `echo "download ${SECRETS}" >> "$FAKE_CONTAINER_LOG"\ncp "${source}" "\${@: -1}"`);
}
exe(bin, 'nice', '[[ "$1 $2" == "-n 19" ]] || exit 97\nshift 2\nLOW_CPU=1 exec "$@"');
exe(bin, 'ionice', '[[ "$1 $2 $3" == "-c 3 -t" ]] || exit 98\nshift 3\nLOW_IO=1 exec "$@"');
env.PATH = `${bin}:${env.PATH}`;

const result = spawnSync('bash', ['-c', mapPath(args.shift()), ...args], { cwd: mapPath(workdir), env, stdio: 'inherit' });
writeFileSync(log, `exit ${result.status}\n`, { flag: 'a' });
process.exit(result.status ?? 1);
