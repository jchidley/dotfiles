import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { copyFileSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import test from 'node:test';

const root = resolve(import.meta.dirname, '..');
const generated = [
  'tests/__pycache__/helper.cpython-313.pyc', 'pkg/helper.pyc', '.venv/bin/activate',
  '.ruff_cache/data', 'crate/target/debug/tool', 'node_modules/pkg/index.js',
  'app/tsconfig.tsbuildinfo', '.lake/packages/lib/file',
];
const visible = [
  'src/main.rs', 'tests/helper.py', 'Cargo.lock', 'uv.lock', 'package-lock.json',
  'pnpm-lock.yaml', 'lake-manifest.json', 'lean-toolchain', 'rust-toolchain.toml',
  '.python-version', '.envrc', '.env.example', '.env.sample', '.env.template',
  'AGENTS.md', '.vscode/settings.json', 'home/dot_config/git/ignore',
  'home/private_dot_pi/agent/private_settings.json.tmpl', 'scripts/bootstrap/bootstrap-versions.env',
];

for (const [layer, extra] of Object.entries({
  global: ['Desktop.ini', 'src/file.swp', '.DS_Store', 'pkg/.tox/log', 'src/main.rs.bk'],
  repository: ['.env', 'app/.env.local', 'local.key', 'coverage/index.html', 'run.log'],
})) {
  test(`${layer} Git ignores generated files but keeps project inputs visible`, (t) => {
    const cwd = mkdtempSync(join(tmpdir(), 'dotfiles-ignore-'));
    t.after(() => rmSync(cwd, { recursive: true, force: true }));
    const excludes = join(cwd, 'excludes');
    // Use a fresh index and an explicit excludes file so neither layer can mask the other.
    if (layer === 'global') {
      copyFileSync(join(root, 'home/dot_config/git/ignore'), excludes);
    } else {
      writeFileSync(excludes, '');
      copyFileSync(join(root, '.gitignore'), join(cwd, '.gitignore'));
    }
    function git(args, input) {
      const result = spawnSync('git', args, { cwd, input, encoding: 'utf8' });
      assert.equal(result.status, 0, result.stderr);
      return result.stdout;
    }
    git(['init', '--quiet']);
    const ignored = [...generated, ...extra];
    const input = [...ignored, ...visible].join('\0') + '\0';
    const output = git(['-c', `core.excludesFile=${excludes}`, 'check-ignore', '--stdin', '-z'], input);
    assert.deepEqual(output.split('\0').filter(Boolean), ignored);
  });
}
