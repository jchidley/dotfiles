import assert from 'node:assert/strict';
import { lstatSync, mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { spawnSync } from 'node:child_process';
import test from 'node:test';

const repoRoot = resolve(import.meta.dirname, '..');

function render(relativePath, os) {
  const result = spawnSync(
    'chezmoi',
    [
      'execute-template',
      '--source',
      repoRoot,
      '--file',
      resolve(repoRoot, relativePath),
      '--override-data',
      JSON.stringify({ chezmoi: { os } }),
    ],
    { encoding: 'utf8' },
  );
  assert.equal(result.status, 0, result.stderr);
  return result.stdout;
}

for (const os of ['linux', 'windows']) {
  test(`global agent instructions render cleanly from one source on ${os}`, () => {
    const homeAgents = render('AGENTS.md.tmpl', os);
    // Antigravity enforces a 24,000-byte per-file rule cap.
    assert.ok(Buffer.byteLength(homeAgents, 'utf8') < 24_000, 'global rules must stay under Antigravity 24 KB limit');

    // Essential cross-agent sections are present and retired skills are absent.
    assert.match(homeAgents, /^# Global agent instructions/m);
    assert.match(homeAgents, /^## Authority and scope/m);
    const documentScopeRule = 'Keep document edits within the requested scope. ' +
      'Do not add or tighten constraints, warnings, precautions or approval steps in documents, agent instructions, ' +
      'checklists, work cards or handovers unless the user explicitly requests or approves them. ' +
      'This includes turning suggestions or one-off decisions into standing rules.';
    assert.ok(homeAgents.replaceAll('\r\n', '\n').includes(
      `\n## Project documentation and guidance\n\n${documentScopeRule}\n\n`,
    ), 'the shared documentation instructions must preserve the document-scope rule');
    assert.match(homeAgents, /^## Python execution policy/m);
    assert.match(homeAgents, /^## Secrets \(`ak`\)/m);
    assert.doesNotMatch(homeAgents, /\bopenai-docs\b/);
    assert.doesNotMatch(homeAgents, /Pi 0\.85\+/);
    assert.doesNotMatch(homeAgents, /\b(?:mutation-testing|property-testing|youtube-transcript|freshen)\b/);

    // OS-specific clipboard/open helpers render appropriately.
    if (os === 'windows') {
      assert.match(homeAgents, /Invoke-WinClipboard\.ps1 Snip/);
      assert.match(homeAgents, /Invoke-WinOpen\.ps1/);
    } else {
      assert.match(homeAgents, /win-clipboard snip/);
      assert.match(homeAgents, /win-open/);
    }
  });
}

test('chezmoi migrates global agent entrypoints to the one live AGENTS.md', (t) => {
  const root = mkdtempSync(join(tmpdir(), 'agent-instructions-'));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const home = join(root, 'home');
  const config = join(root, 'chezmoi.toml');
  writeFileSync(config, '');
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

  function chezmoi(command) {
    const result = spawnSync('chezmoi', [
      '--source', repoRoot, '--destination', home, '--config', config,
      '--persistent-state', join(root, 'state.bolt'), '--cache', join(root, 'cache'),
      '--no-tty', command, '--', ...targets,
    ], { encoding: 'utf8' });
    assert.ifError(result.error);
    assert.equal(result.status, 0, result.stderr);
    return result.stdout;
  }

  chezmoi('apply');
  assert.equal(chezmoi('status'), '');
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
