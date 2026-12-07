import assert from 'node:assert/strict';
import { mkdtempSync, mkdirSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { resolve, join } from 'node:path';
import { spawnSync } from 'node:child_process';
import test from 'node:test';

const template = resolve(import.meta.dirname, '../private_dot_pi/agent/private_settings.json.tmpl');

for (const os of ['linux', 'windows']) {
  test(`current Pi settings render on ${os}, preserving local runtime state and selected skill collections`, (t) => {
    const home = mkdtempSync(join(tmpdir(), 'pi-settings-'));
    t.after(() => rmSync(home, { recursive: true, force: true }));
    function render() {
      const result = spawnSync('chezmoi', ['execute-template', '--file', template,
        '--override-data', JSON.stringify({ chezmoi: { os, homeDir: home } })],
        { encoding: 'utf8' });
      assert.equal(result.status, 0, result.stderr);
      return JSON.parse(result.stdout);
    }
    const fresh = render();
    assert.equal(fresh.defaultProvider, 'openai');
    assert.equal(fresh.defaultModel, 'gpt-6.2-sol');
    assert.equal(fresh.defaultThinkingLevel, 'high');
    assert.equal('lastChangelogVersion' in fresh, false);
    assert.deepEqual(fresh.enabledModels, [
      'openai/gpt-6.2-sol', 'openai/gpt-6.2-astra', 'openai/gpt-6-luna', 'openai/gpt-6.1-terra',
    ]);
    assert.deepEqual(fresh.defaultTools, os === 'windows'
      ? ['read', 'powershell', 'edit', 'write', 'codemode'] : ['+codemode']);
    assert.equal(fresh.compaction.enabled, true);
    assert.equal(fresh.theme, 'system');
    assert.equal(fresh.terminal.showTerminalProgress, true);
    assert.equal(fresh.hideThinkingBlock, true);
    assert.equal(fresh.fullscreenCopyOnSelect, true);
    assert.equal('deviceId' in fresh, false);
    assert.equal('extensionChangelogVersions' in fresh, false);
    assert.deepEqual(fresh.packages.slice(1), [
      'npm:pi-typesafe',
      'git:github.com/giuseppecrj/pi-herdr-agents@main', 'npm:pi-copy-message',
    ]);
    assert.equal(fresh.packages[0].source, '../../git/agent-skills');
    assert.ok(fresh.packages[0].skills.includes('!**/*'));
    assert.ok(fresh.packages[0].skills.includes('+skills/web-search'));
    assert.ok(fresh.packages[0].skills.includes('+skills/summary'));
    assert.ok(fresh.packages[0].skills.includes('+skills/sharpen'));
    assert.ok(fresh.packages[0].skills.includes('+skills/freshen'));
    for (const retired of [
      '+skills/brave-search',
      '+skills/pi-warden-rules',
      '+skills/docs-rationalisation',
      '+skills/human-docs',
      '+skills/openai-docs',
      '+skills/pi-session-history',
      '+skills/repo-preflight',
    ]) {
      assert.ok(!fresh.packages[0].skills.includes(retired), `retired skill should be absent: ${retired}`);
    }
    mkdirSync(join(home, '.pi/agent'), { recursive: true });
    const deviceId = '00000000-0000-4000-8000-000000000001';
    const lastChangelogVersion = '1.8.0';
    const extensionChangelogVersions = { '{"source":"npm:pi-copy-message","scope":"user"}': '4.0.19' };
    const local = [
      { source: join(home, 'git', 'mattpocock-skills'), skills: ['!**/*', '+skills/engineering/tdd'], extensions: [] },
      { source: join(home, 'git', 'pstack'), skills: ['!**/*', '+skills/architect'], prompts: [] },
    ];
    const settings = join(home, '.pi/agent/settings.json');
    writeFileSync(settings, JSON.stringify({
      deviceId, lastChangelogVersion, extensionChangelogVersions,
      defaultProvider: 'obsolete', extraRuntimeField: 'not-managed',
      packages: [
        local[0], 'npm:pi-warden', local[1],
        { source: join(home, 'other', 'git', 'pstack'), skills: ['+skills/architect'] },
      ],
    }));
    const reconciled = render();
    assert.deepEqual(reconciled, {
      ...fresh, deviceId, lastChangelogVersion, extensionChangelogVersions,
      packages: [...fresh.packages, ...local],
    });
    writeFileSync(settings, JSON.stringify(reconciled));
    assert.deepEqual(render(), reconciled);
  });
}
