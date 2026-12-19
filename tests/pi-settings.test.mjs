import assert from 'node:assert/strict';
import { mkdtempSync, mkdirSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { resolve, join } from 'node:path';
import { spawnSync } from 'node:child_process';
import test from 'node:test';

const template = resolve(import.meta.dirname, '../home/private_dot_pi/agent/private_settings.json.tmpl');

for (const os of ['linux', 'windows']) {
  test(`current Pi settings render on ${os}, preserving local runtime state and selected skill collections`, (t) => {
    const home = mkdtempSync(join(tmpdir(), 'pi-settings-'));
    t.after(() => rmSync(home, { recursive: true, force: true }));
    const config = join(home, 'empty-chezmoi.toml');
    writeFileSync(config, '');
    function render() {
      const result = spawnSync('chezmoi', ['execute-template', '--config', config, '--file', template,
        '--override-data', JSON.stringify({ chezmoi: { os, homeDir: home } })],
        { encoding: 'utf8' });
      assert.equal(result.status, 0, result.stderr);
      return JSON.parse(result.stdout);
    }
    const fresh = render();
    assert.equal(fresh.defaultProvider, 'openai');
    assert.equal(fresh.defaultModel, 'gpt-6.3-astra');
    assert.deepEqual(fresh.modelThinkingLevels, { 'openai/gpt-6.3-astra': 'medium' });
    assert.equal(fresh.defaultThinkingLevel, 'high');
    assert.equal('lastChangelogVersion' in fresh, false);
    assert.deepEqual(fresh.enabledModels, [
      'openai/gpt-6.3-astra', 'openai/gpt-6.2-sol',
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
    assert.deepEqual(fresh.skills, ['../../git/agent-skills/.agents/skills/typesafe-ai/SKILL.md']);
    assert.deepEqual(fresh.packages.slice(1), [
      'git:github.com/giuseppecrj/pi-herdr-agents@main', 'npm:pi-copy-message',
    ]);
    assert.equal(fresh.packages[0].source, '../../git/agent-skills');
    assert.deepEqual(fresh.packages[0].skills, [
      '!**/*', '+skills/browser-tools', '+skills/github-api', '+skills/project-portfolio',
      '+skills/sharpen', '+skills/summary', '+skills/test-audit', '+skills/web-search', '+skills/windows-env',
    ]);
    assert.equal(fresh.packages[0].extensions, undefined, 'fresh installs need package UV enforcement');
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
        local[0], 'npm:pi-warden', 'npm:pi-typesafe', local[1],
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
    const base = join(home, '.pi/agent/lib/base-harness');
    mkdirSync(join(base, 'extensions/uv'), { recursive: true });
    writeFileSync(join(base, 'extensions/uv/index.ts'), '');
    assert.equal(render().packages[0].extensions, undefined);
    mkdirSync(join(base, 'skills/codex-status'), { recursive: true });
    mkdirSync(join(base, 'prompts'));
    writeFileSync(join(base, 'prompts/research.md'), '');
    const split = render();
    assert.deepEqual(split.packages[0].extensions, []);
    assert.ok(split.extensions.includes('lib/base-harness/extensions/uv'));
    assert.deepEqual(split.prompts, ['lib/base-harness/prompts/research.md']);
  });
}
