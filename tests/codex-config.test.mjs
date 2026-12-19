import assert from 'node:assert/strict';
import { mkdtempSync, mkdirSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { resolve, join } from 'node:path';
import { spawnSync } from 'node:child_process';
import test from 'node:test';

const template = resolve(import.meta.dirname, '../home/dot_codex/private_config.toml.tmpl');

function parseToml(config, tomlText) {
  const result = spawnSync('chezmoi', [
    'execute-template', '--config', config,
    '--with-stdin', '{{ .chezmoi.stdin | fromToml | toJson }}',
  ], { input: tomlText, encoding: 'utf8' });
  assert.equal(result.status, 0, result.stderr);
  return JSON.parse(result.stdout);
}

for (const os of ['linux', 'windows']) {
  test(`Codex config renders on ${os} and preserves machine-local trust, TUI, and hook state`, (t) => {
    const home = mkdtempSync(join(tmpdir(), 'codex-config-'));
    t.after(() => rmSync(home, { recursive: true, force: true }));
    const config = join(home, 'empty-chezmoi.toml');
    writeFileSync(config, '');

    function renderRaw() {
      const result = spawnSync('chezmoi', ['execute-template', '--config', config, '--file', template,
        '--override-data', JSON.stringify({ chezmoi: { os, homeDir: home } })],
        { encoding: 'utf8' });
      assert.equal(result.status, 0, result.stderr);
      return result.stdout;
    }

    const freshRaw = renderRaw();
    const fresh = parseToml(config, freshRaw);
    assert.deepEqual(fresh, {
      model: 'gpt-6.2-sol',
      model_reasoning_effort: 'high',
      features: { hooks: true },
    });

    mkdirSync(join(home, '.codex'), { recursive: true });
    const configPath = join(home, '.codex', 'config.toml');
    writeFileSync(configPath, [
      'model = "obsolete-model"',
      'model_reasoning_effort = "low"',
      'unmanaged_extra = "drop-me"',
      '',
      '[projects."/home/jack/git/dotfiles"]',
      'trust_level = "trusted"',
      '',
      '[tui]',
      'screen_reader_detection_done = true',
      '',
      '[tui.model_availability_nux]',
      'gpt-6-astra = 4',
      '',
      '[features]',
      'hooks = false',
      'custom_flag = true',
      '',
      '[hooks.state."/home/jack/.codex/hooks.json:session_start:0:0"]',
      'trusted_hash = "sha256:abc"',
      'enabled = false',
      ...(os === 'windows' ? [
        '', '[windows]', 'sandbox = "elevated"',
        '', '[mcp_servers.solidcraft]',
        String.raw`command = 'C:\Local Tools\solidcraft-cli.exe'`,
        'args = ["mcp"]',
      ] : []),
      '',
    ].join('\n'));

    const reconciledRaw = renderRaw();
    const reconciled = parseToml(config, reconciledRaw);
    assert.deepEqual(reconciled, {
      model: 'gpt-6.2-sol',
      model_reasoning_effort: 'high',
      features: { hooks: true, custom_flag: true },
      projects: { '/home/jack/git/dotfiles': { trust_level: 'trusted' } },
      tui: {
        screen_reader_detection_done: true,
        model_availability_nux: { 'gpt-6-astra': 4 },
      },
      hooks: {
        state: {
          '/home/jack/.codex/hooks.json:session_start:0:0': {
            trusted_hash: 'sha256:abc',
            enabled: false,
          },
        },
      },
      ...(os === 'windows' ? {
        windows: { sandbox: 'elevated' },
        mcp_servers: {
          solidcraft: { command: String.raw`C:\Local Tools\solidcraft-cli.exe`, args: ['mcp'] },
        },
      } : {}),
    });

    // Idempotence: rendering after writing the reconciled file produces identical output.
    writeFileSync(configPath, reconciledRaw);
    assert.equal(renderRaw(), reconciledRaw);
  });
}
