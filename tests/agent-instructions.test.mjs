import assert from 'node:assert/strict';
import { resolve } from 'node:path';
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
    const codexAgents = render('dot_codex/AGENTS.md.tmpl', os);
    const geminiAgents = render('dot_gemini/AGENTS.md.tmpl', os);
    const claudeMd = render('dot_claude/CLAUDE.md.tmpl', os);
    const piAgents = render('private_dot_pi/agent/AGENTS.md.tmpl', os);

    // Home, Codex, and Antigravity/Gemini render identically from the single source.
    assert.equal(codexAgents, homeAgents);
    assert.equal(geminiAgents, homeAgents);

    // Claude Code bridges repo AGENTS.md and inlines the exact same global body.
    assert.match(claudeMd, /read and follow `AGENTS\.md` at the repository root/i);
    assert.ok(claudeMd.endsWith(homeAgents), 'CLAUDE.md must inline the canonical global instructions');

    // Pi keeps a compact pointer so sessions under ~ do not double-load ~/AGENTS.md.
    assert.match(piAgents, /~\/AGENTS\.md/);
    assert.ok(Buffer.byteLength(piAgents, 'utf8') < 1024, 'Pi global pointer should stay compact');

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
