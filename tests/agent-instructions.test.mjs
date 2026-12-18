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

test('global instructions are static Markdown without retired integrations', () => {
  const homeAgents = readFileSync(homeAgentsSource, 'utf8');
  // Antigravity enforces a 24,000-byte per-file rule cap.
  assert.ok(Buffer.byteLength(homeAgents, 'utf8') < 24_000, 'global rules must stay under Antigravity 24 KB limit');
  assert.doesNotMatch(homeAgents, /\{\{|\}\}/, 'home/AGENTS.md must remain plain Markdown without template syntax');

  assert.doesNotMatch(homeAgents, /Invoke-WinClipboard|win-clipboard|Invoke-WinOpen|win-open/);
  assert.doesNotMatch(homeAgents, /\bopenai-docs\b/);
  assert.doesNotMatch(homeAgents, /Pi 0\.85\+/);
  assert.doesNotMatch(homeAgents, /\b(?:mutation-testing|property-testing|youtube-transcript|freshen)\b/);
});

function instructions(path) {
  return readFileSync(resolve(repoRoot, path), 'utf8').replace(/\s+/g, ' ');
}

// Check explicit policy clauses, not editorial choices or agent compliance.
test('global approval boundaries and scope are stated', () => {
  const rules = instructions(homeAgentsSource);
  assert.match(rules, /Do not implement changes unless requested/);
  assert.match(rules, /Stop at a genuine blocker or required approval/);
  const approvals = rules.match(/- Confirm [^.]+/g)?.join(' ') ?? '';
  assert.match(approvals, /purchases/);
  assert.match(approvals, /disclosure of secrets or private data/);
  assert.match(approvals, /destruction or disabling of backups or recovery/);
  assert.match(approvals, /irreversible deletion of data not covered by backups/);
  assert.match(approvals, /account\/access changes that could lock you out/);
  assert.match(rules, /Any write to OneDrive requires specific approval/);
  assert.match(rules, /Do not add or tighten constraints/);
});

test('global instructions identify execution requirements and secret handling limits', () => {
  const rules = instructions(homeAgentsSource);
  assert.match(rules, /canonical project root/i);
  assert.match(rules, /pwsh\.exe/);
  assert.ok(rules.includes('C:\\tools'), 'Windows tools location is discoverable');
  assert.match(rules, /~\/git/);
  assert.match(rules, /`uv` or `uvx`/);
  assert.match(rules, /do not invoke bare `python`, `python3` or `pip` directly/i);
  assert.match(rules, /~\/\.config\/ak\/vault\.conf/);
  const prohibitions = rules.match(/\bNever [^.]+/g)?.join(' ') ?? '';
  assert.match(prohibitions, /guess another distro/);
  assert.match(prohibitions, /fall back to Windows Credential Manager/);
  assert.match(prohibitions, /automate Bitwarden/);
  assert.match(prohibitions, /print retrieved values/);
  assert.match(prohibitions, /store them in plaintext/);
  assert.match(rules, /ak-get/);
  assert.match(rules, /Get-AkSecret\.ps1/);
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

test('root instructions link to the WSL backup guide and flag integration approval', () => {
  const root = instructions('AGENTS.md');
  assert.match(root, /\[[^\]]+\]\(scripts\/wsl-backup\/AGENTS\.md\)/);
  assert.match(root, /Integration requires approval/);
});

test('WSL backup guide includes integration, scheduling and recovery guardrails', () => {
  const guide = instructions('scripts/wsl-backup/AGENTS.md');
  assert.match(guide, /requires approval[^|]*\| `bash scripts\/wsl-backup\/test-all integration`/i);
  assert.match(guide, /belong inside Linux/);
  assert.match(guide, /Never create a Windows Scheduled Task[^.]*wsl\.exe/);
  assert.match(guide, /Preserve `wsl --shutdown`/);
  assert.match(guide, /Tests must use disposable repositories, state directories, commands, and scheduler fixtures/);
  assert.match(guide, /Do not read or change real Scheduled Tasks, production Restic state, credentials, markers, or deployed files/);
  assert.match(guide, /disable legacy tasks before deleting them/);
  assert.match(guide, /delete only after the replacement has passed its observation gate/);
});
