// tests/scripts/verify-node-modules-lock.mjs — n150 live 러너가 node_modules volume을 재사용하기 전 검사.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, rmSync, symlinkSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const script = fileURLToPath(new URL('./verify-node-modules-lock.mjs', import.meta.url));

function pkg(root, rel, version) {
  mkdirSync(join(root, rel), { recursive: true });
  writeFileSync(join(root, rel, 'package.json'), JSON.stringify({ version }));
}

function fixture() {
  const root = mkdtempSync(join(tmpdir(), 'nm-lock-'));
  writeFileSync(join(root, 'package-lock.json'), JSON.stringify({
    lockfileVersion: 3,
    packages: {
      '': { name: 'root' },
      'packages/a': { version: '0.0.0' },
      'node_modules/a': { resolved: 'packages/a', link: true },
      'node_modules/@playwright/test': { version: '1.65.0' },
      'node_modules/playwright': { version: '1.65.0' },
      'node_modules/playwright/node_modules/fsevents': { version: '2.3.2', optional: true },
      'node_modules/typescript': { version: '5.9.3' },
    },
  }));
  pkg(root, 'packages/a', '0.0.0');
  pkg(root, 'node_modules/@playwright/test', '1.65.0');
  pkg(root, 'node_modules/playwright', '1.65.0');
  pkg(root, 'node_modules/typescript', '5.9.3');
  symlinkSync(join(root, 'packages/a'), join(root, 'node_modules/a'), 'dir');
  writeFileSync(join(root, 'node_modules/.package-lock.json'), '{}');
  writeFileSync(join(root, 'node_modules/.live-e2e-install-key'), 'k\n');
  return root;
}

const verify = (root) => spawnSync(process.execPath, [script, root], { encoding: 'utf8' });

test('lockfile과 같은 트리는 통과한다(플랫폼 optional 누락 허용)', () => {
  const root = fixture();
  const result = verify(root);
  assert.equal(result.status, 0, result.stderr);
  rmSync(root, { recursive: true, force: true });
});

test('버전 불일치·누락·extraneous·link 아님은 실패한다', () => {
  for (const [mutate, pattern] of [
    [(root) => pkg(root, 'node_modules/typescript', '5.9.2'), /version node_modules\/typescript/],
    [(root) => rmSync(join(root, 'node_modules/playwright'), { recursive: true }), /missing node_modules\/playwright/],
    [(root) => pkg(root, 'node_modules/@evil/x', '1.0.0'), /extraneous node_modules\/@evil\/x/],
    // lockfile에 중첩 항목이 없는 패키지, 있는 패키지, workspace 원본 밑에 몰래 들어간 패키지.
    [(root) => pkg(root, 'node_modules/typescript/node_modules/evil', '1.0.0'), /extraneous node_modules\/typescript\/node_modules\/evil/],
    [(root) => pkg(root, 'node_modules/@playwright/test/node_modules/playwright', '1.0.0'), /extraneous node_modules\/@playwright\/test\/node_modules\/playwright/],
    [(root) => pkg(root, 'node_modules/playwright/node_modules/@evil/x', '1.0.0'), /extraneous node_modules\/playwright\/node_modules\/@evil\/x/],
    [(root) => pkg(root, 'packages/a/node_modules/evil', '1.0.0'), /extraneous packages\/a\/node_modules\/evil/],
    [(root) => { rmSync(join(root, 'node_modules/a')); pkg(root, 'node_modules/a', '0.0.0'); }, /not a link node_modules\/a/],
  ]) {
    const root = fixture();
    mutate(root);
    const result = verify(root);
    assert.equal(result.status, 1);
    assert.match(result.stderr, pattern);
    rmSync(root, { recursive: true, force: true });
  }
});

test('workspace 링크의 실제 대상이 다르거나 끊겼으면 실패한다', (t) => {
  const root = fixture();
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const link = join(root, 'node_modules/a');
  rmSync(link);
  pkg(root, 'packages/b', '0.0.0');
  symlinkSync(join(root, 'packages/b'), link, 'dir');
  assert.match(verify(root).stderr, /wrong link node_modules\/a/);
  rmSync(join(root, 'packages/b'), { recursive: true });
  assert.match(verify(root).stderr, /broken link node_modules\/a/);
});
