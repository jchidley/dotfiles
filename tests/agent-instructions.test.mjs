import assert from 'node:assert/strict';
import { lstatSync, mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { spawnSync } from 'node:child_process';
import test from 'node:test';

const repoRoot = resolve(import.meta.dirname, '..');
const homeAgentsSource = resolve(repoRoot, 'home', 'AGENTS.md');

function createChezmoiFixture(t, os) {
  const root = mkdtempSync(join(tmpdir(), 'agent-instructions-'));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const home = join(root, 'home');
  const config = join(root, 'chezmoi.toml');
  mkdirSync(home);
  writeFileSync(config, '');

  function chezmoi(args) {
    const result = spawnSync(
      'chezmoi',
      [
        '--source',
        repoRoot,
        '--destination',
        home,
        '--config',
        config,
        '--persistent-state',
        join(root, 'state.bolt'),
        '--cache',
        join(root, 'cache'),
        '--no-tty',
        '--override-data',
        JSON.stringify({ chezmoi: { os } }),
        ...args,
      ],
      { encoding: 'utf8' },
    );
    assert.ifError(result.error);
    assert.equal(result.status, 0, result.stderr);
    return result.stdout;
  }

  return { home, chezmoi };
}

test('global agent instructions are plain static Markdown with required rules', () => {
  const homeAgents = readFileSync(homeAgentsSource, 'utf8');
  // Antigravity enforces a 24,000-byte per-file rule cap.
  assert.ok(Buffer.byteLength(homeAgents, 'utf8') < 24_000, 'global rules must stay under Antigravity 24 KB limit');
  assert.doesNotMatch(homeAgents, /\{\{|\}\}/, 'home/AGENTS.md must remain plain Markdown without template syntax');

  // Essential cross-agent sections are present and retired skills / clipboard helpers are absent.
  assert.match(homeAgents, /^# Global agent instructions/m);
  assert.match(homeAgents, /^## Authority and scope/m);
  assert.match(homeAgents, /^## Engineering defaults/m);
  assert.match(homeAgents, /^## Verification/m);
  assert.match(homeAgents, /^## Project roots and shells/m);
  assert.match(homeAgents, /^## Python execution policy/m);
  assert.match(homeAgents, /^## Secrets \(`ak`\)/m);
  assert.match(homeAgents, /^## Windows tools/m);

  const rules = homeAgents.replace(/\s+/g, ' ');
  assert.match(rules, /Do not implement changes unless requested/);
  assert.match(rules, /Stop at a genuine blocker/);
  assert.match(rules, /Do not add or tighten constraints/);
  assert.match(rules, /consequential invariants/);
  assert.match(rules, /decisions and transformations pure/);
  assert.match(rules, /Derive tests from requirements and observable behaviour/);
  assert.match(rules, /Do not weaken checks/);
  assert.match(rules, /pwsh\.exe/);
  assert.match(rules, /~\/git/);
  assert.match(rules, /do not invoke bare `python`, `python3` or `pip` directly/i);
  assert.match(homeAgents, /ak-get/);
  assert.match(homeAgents, /Get-AkSecret\.ps1/);

  assert.doesNotMatch(homeAgents, /Invoke-WinClipboard|win-clipboard|Invoke-WinOpen|win-open/);
  assert.doesNotMatch(homeAgents, /\bopenai-docs\b/);
  assert.doesNotMatch(homeAgents, /Pi 0\.85\+/);
  assert.doesNotMatch(homeAgents, /\b(?:mutation-testing|property-testing|youtube-transcript|freshen)\b/);
});

for (const os of ['linux', 'windows']) {
  test(`chezmoi deploys home/AGENTS.md and excludes repository-only files on ${os}`, (t) => {
    const { home, chezmoi } = createChezmoiFixture(t, os);
    const managed = chezmoi(['managed', '--include=files'])
      .replaceAll('\\', '/')
      .split(/\r?\n/)
      .filter(Boolean);

    assert.ok(managed.includes('AGENTS.md'), 'AGENTS.md must be managed via .chezmoiroot');
    for (const repoOnly of ['.chezmoiroot', 'README.md', 'scripts', 'docs', 'tests']) {
      assert.ok(
        !managed.some((entry) => entry === repoOnly || entry.startsWith(`${repoOnly}/`)),
        `repository-only path ${repoOnly} must not be managed`,
      );
    }

    const deployed = join(home, 'AGENTS.md');
    chezmoi(['apply', '--', deployed]);
    assert.equal(readFileSync(deployed, 'utf8'), readFileSync(homeAgentsSource, 'utf8'));
  });
}

test('chezmoi migrates global agent entrypoints to the one live AGENTS.md', (t) => {
  const { home, chezmoi } = createChezmoiFixture(t, process.platform === 'win32' ? 'windows' : 'linux');
  const canonical = join(home, 'AGENTS.md');
  const claude = join(home, '.claude', 'CLAUDE.md');
  const linkPaths = ['.codex/AGENTS.md', '.gemini/AGENTS.md', '.pi/agent/AGENTS.md'].map(
    (path) => join(home, path),
  );
  const targets = [canonical, claude, ...linkPaths];

  for (const target of targets) {
    mkdirSync(dirname(target), { recursive: true });
    writeFileSync(target, 'Old standalone instructions.\n');
  }

  chezmoi(['apply', '--', ...targets]);
  assert.equal(chezmoi(['status', '--', ...targets]), '');
  assert.ok(lstatSync(canonical).isFile());
  const claudeLines = readFileSync(claude, 'utf8').trim().split(/\r?\n/).filter(Boolean);
  assert.equal(claudeLines.length, 2, 'Claude entrypoint must not duplicate the shared rules');
  assert.match(claudeLines[0], /read and follow `AGENTS\.md` at the repository root/i);
  assert.equal(claudeLines[1], '@~/AGENTS.md');

  const updated = '# Updated canonical instructions\n';
  writeFileSync(canonical, updated);
  for (const path of linkPaths) {
    assert.ok(lstatSync(path).isSymbolicLink(), path);
    assert.equal(realpathSync(path), realpathSync(canonical), path);
    assert.equal(readFileSync(path, 'utf8'), updated, path);
  }
});
