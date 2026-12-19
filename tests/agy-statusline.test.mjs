import assert from 'node:assert/strict';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { spawnSync } from 'node:child_process';
import test from 'node:test';
import { formatStatusLine } from '../home/dot_local/bin/executable_agy-statusline.mjs';

const source = resolve(import.meta.dirname, '..');
const scriptPath = resolve(source, 'home/dot_local/bin/executable_agy-statusline.mjs');
const relativeSettings = '.gemini/antigravity-cli/settings.json';
const relativeScript = '.local/bin/agy-statusline.mjs';

const expectedCommands = {
  linux: 'PATH="$PATH:$HOME/.local/share/fnm/aliases/default/bin:$HOME/.fnm/aliases/default/bin" node "$HOME/.local/bin/agy-statusline.mjs"',
  windows: 'node %USERPROFILE%\\.local\\bin\\agy-statusline.mjs',
};
const expectedDefaults = {
  agentViewOnStart: true,
  allowNonWorkspaceAccess: true,
  artifactReviewPolicy: 'agent-decides',
  model: 'Orchestrator (Neon)',
  orchestrator: {
    planner: 'Gemini Neon (High)',
    executor: 'Gemini Helium (XHigh)',
  },
  sharedServer: 'auto-start',
  toolPermission: 'always-proceed',
  verbosity: 'low',
};

function fixture(t, os = 'linux') {
  const root = mkdtempSync(join(tmpdir(), 'agy-statusline-'));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const home = join(root, 'home');
  const config = join(root, 'chezmoi.toml');
  mkdirSync(home);
  writeFileSync(config, '');
  const settingsTarget = join(home, relativeSettings);
  const scriptTarget = join(home, relativeScript);

  function chezmoi(args, input) {
    const result = spawnSync('chezmoi', [
      '--source', source, '--destination', home, '--config', config,
      '--persistent-state', join(root, 'state.bolt'), '--cache', join(root, 'cache'),
      '--no-tty', '--override-data', JSON.stringify({ chezmoi: { os, homeDir: home } }), ...args,
    ], { encoding: 'utf8', input });
    assert.ifError(result.error);
    return result;
  }

  return {
    chezmoi,
    settingsTarget,
    scriptTarget,
    applySettings: () => chezmoi(['apply', '--parent-dirs', settingsTarget]),
    applyScript: () => chezmoi(['apply', '--parent-dirs', scriptTarget]),
    writeSettings(contents) {
      mkdirSync(dirname(settingsTarget), { recursive: true });
      writeFileSync(settingsTarget, contents);
    },
    readSettingsRaw: () => readFileSync(settingsTarget, 'utf8'),
    readSettingsJson: () => JSON.parse(readFileSync(settingsTarget, 'utf8')),
  };
}

test('Windows statusLine command avoids embedded double quotes for cmd /c', () => {
  assert.equal(expectedCommands.windows.includes('"'), false);
});

for (const os of ['linux', 'windows']) {
  test(`chezmoi creates Antigravity settings.json on a fresh ${os} home and is idempotent`, (t) => {
    const f = fixture(t, os);
    const first = f.applySettings();
    assert.equal(first.status, 0, first.stderr);
    assert.deepEqual(f.readSettingsJson(), {
      ...expectedDefaults,
      statusLine: {
        type: 'command',
        command: expectedCommands[os],
        enabled: true,
      },
    });
    const rendered = f.readSettingsRaw();
    assert.ok(rendered.endsWith('\n'), 'rendered settings.json must end with a newline');
    assert.equal(rendered.endsWith('\n\n'), false, 'rendered settings.json must not have extra trailing blank lines');
    const second = f.applySettings();
    assert.equal(second.status, 0, second.stderr);
    assert.equal(f.readSettingsRaw(), rendered);
  });

  test(`chezmoi merges statusLine and shared defaults into existing ${os} settings.json while preserving unrelated keys and options`, (t) => {
    const f = fixture(t, os);
    f.writeSettings(JSON.stringify({
      theme: 'dark',
      mcpServers: { local: { command: 'echo' } },
      permissions: { allow: ['read'] },
      trustedWorkspaces: ['/tmp/example'],
      voice: { voice: 'Tari', playbackSpeed: 1.5 },
      agentViewOnStart: false,
      allowNonWorkspaceAccess: false,
      artifactReviewPolicy: 'asks-for-review',
      model: 'Gemini Carbon (High)',
      orchestrator: {
        planner: 'Gemini Carbon (High)',
        executor: 'Gemini Hydrogen (High)',
        customNote: 'keep',
      },
      sharedServer: 'off',
      toolPermission: 'request-review',
      verbosity: 'high',
      statusLine: {
        type: 'command',
        command: 'node old.mjs',
        enabled: false,
        padding: 1,
        stack_with_default: true,
      },
    }, null, 2));

    const result = f.applySettings();
    assert.equal(result.status, 0, result.stderr);
    assert.deepEqual(f.readSettingsJson(), {
      theme: 'dark',
      mcpServers: { local: { command: 'echo' } },
      permissions: { allow: ['read'] },
      trustedWorkspaces: ['/tmp/example'],
      voice: { voice: 'Tari', playbackSpeed: 1.5 },
      ...expectedDefaults,
      orchestrator: {
        planner: expectedDefaults.orchestrator.planner,
        executor: expectedDefaults.orchestrator.executor,
        customNote: 'keep',
      },
      statusLine: {
        type: 'command',
        command: expectedCommands[os],
        enabled: true,
        padding: 1,
        stack_with_default: true,
      },
    });
  });

  test(`chezmoi leaves an already-compliant ${os} settings.json byte-for-byte unchanged`, (t) => {
    const f = fixture(t, os);
    const original = JSON.stringify({
      theme: 'solarized',
      ...expectedDefaults,
      statusLine: {
        enabled: true,
        command: expectedCommands[os],
        type: 'command',
        padding: 2,
      },
    }).replaceAll('\n', '\r\n') + '\r\n';
    f.writeSettings(original);
    const result = f.applySettings();
    assert.equal(result.status, 0, result.stderr);
    assert.equal(f.readSettingsRaw(), original);
  });

  test(`chezmoi deploys executable_agy-statusline.mjs to ${relativeScript} on ${os}`, (t) => {
    const f = fixture(t, os);
    const result = f.applyScript();
    assert.equal(result.status, 0, result.stderr);
    assert.equal(existsSync(f.scriptTarget), true);
  });
}

test('chezmoi fails loudly and preserves malformed or non-object settings.json', (t) => {
  const f = fixture(t, 'linux');
  const malformed = '{"statusLine": {';
  f.writeSettings(malformed);
  const badJson = f.applySettings();
  assert.notEqual(badJson.status, 0);
  assert.equal(f.readSettingsRaw(), malformed);

  const arrayJson = '["not-an-object"]\n';
  f.writeSettings(arrayJson);
  const nonObject = f.applySettings();
  assert.notEqual(nonObject.status, 0);
  assert.match(nonObject.stderr, /expected a JSON object/);
  assert.equal(f.readSettingsRaw(), arrayJson);
});

test('chezmoi replaces wrong-typed managed default values even when statusLine is compliant', (t) => {
  const f = fixture(t, 'linux');
  f.writeSettings(JSON.stringify({
    agentViewOnStart: 'true',
    allowNonWorkspaceAccess: 1,
    artifactReviewPolicy: true,
    model: {},
    orchestrator: {
      planner: ['bad'],
      executor: 42,
    },
    sharedServer: [],
    toolPermission: 0,
    verbosity: ['low'],
    statusLine: {
      type: 'command',
      command: expectedCommands.linux,
      enabled: true,
    },
  }, null, 2));

  const result = f.applySettings();
  assert.equal(result.status, 0, result.stderr);
  assert.deepEqual(f.readSettingsJson(), {
    ...expectedDefaults,
    statusLine: {
      type: 'command',
      command: expectedCommands.linux,
      enabled: true,
    },
  });
});

test('formatStatusLine renders Gemini 5h/7d quota buckets and reset countdowns cleanly', () => {
  const line = formatStatusLine({
    model: { id: 'gemini-4-neon', display_name: 'Gemini 4 Neon (High)' },
    context_window: { used_percentage: 18.4 },
    agent_state: 'thinking',
    quota: {
      'gemini-5h': { remaining_fraction: 0.82, reset_in_seconds: 5400 },
      'gemini-7d': { remaining_fraction: 0.64, reset_in_seconds: 176400 },
    },
  }, { color: false });
  assert.equal(line, 'Gemini 4 Neon (High) | ctx 18% | 5h 82% (1h30m) | 7d 64% (2d1h, 7%/d vs 31%/d) | thinking');
});

test('formatStatusLine selects model-family buckets when multiple providers are present', () => {
  const line = formatStatusLine({
    model: { id: 'claude-sonnet-4-6', display_name: 'Claude Sonnet 4.6' },
    context_window: { used_percentage: 42 },
    agent_state: 'running',
    quota: {
      'gemini-5h': { remaining_fraction: 0.99, reset_in_seconds: 3600 },
      'gemini-7d': { remaining_fraction: 0.99, reset_in_seconds: 86400 },
      'claude-5h': { remaining_fraction: 0.5, reset_in_seconds: 1800 },
      'claude-7d': { remaining_fraction: 0.25, reset_in_seconds: 259200 },
    },
  }, { color: false });
  assert.equal(line, 'Claude Sonnet 4.6 | ctx 42% | 5h 50% (30m) | 7d 25% (3d0h, 19%/d vs 8%/d) | running');
});

test('formatStatusLine supports rate_limits schema with used_percentage and resets_at', () => {
  const nowMs = Date.UTC(2026, 11, 9, 10, 0, 0);
  const line = formatStatusLine({
    model: { display_name: 'Gemini 4 Flash' },
    context_window: { used_percent: 5 },
    rate_limits: {
      five_hour: { used_percentage: 20, resets_at: Math.floor(nowMs / 1000) + 4500 },
      seven_day: { used_percentage: 70, resets_at: new Date(nowMs + 90000 * 1000).toISOString() },
    },
  }, { nowMs, color: false });
  assert.equal(line, 'Gemini 4 Flash | ctx 5% | 5h 80% (1h15m) | 7d 30% (1d1h, 12%/d vs 29%/d) | idle');
});

test('formatStatusLine applies ANSI color thresholds when enabled and suppresses resets when narrow', () => {
  const colored = formatStatusLine({
    model: { display_name: 'Gemini' },
    context_window: { used_percentage: 92 },
    quota: {
      'gemini-5h': { remaining_fraction: 0.25, reset_in_seconds: 600 },
      'gemini-7d': { remaining_fraction: 0.08, reset_in_seconds: 7200 },
    },
  }, { color: true });
  assert.match(colored, /\x1b\[31m92%\x1b\[0m/);
  assert.match(colored, /\x1b\[33m25%\x1b\[0m/);
  assert.match(colored, /\x1b\[31m8%\x1b\[0m/);

  const narrow = formatStatusLine({
    model: { display_name: 'Gemini' },
    terminal_width: 60,
    context_window: { used_percentage: 92 },
    quota: {
      'gemini-5h': { remaining_fraction: 0.25, reset_in_seconds: 600 },
      'gemini-7d': { remaining_fraction: 0.08, reset_in_seconds: 7200 },
    },
  }, { color: false });
  assert.equal(narrow, 'Gemini | ctx 92% | 5h 25% | 7d 8% | idle');
});

test('formatStatusLine formats weekly pace cleanly and omits pace near period boundaries', () => {
  const line = formatStatusLine({
    model: { display_name: 'Orchestrator (Neon)' },
    context_window: { used_percentage: 34 },
    agent_state: 'idle',
    quota: {
      'gemini-5h': { remaining_fraction: 0.49, reset_in_seconds: 10740 },
      'gemini-7d': { remaining_fraction: 0.7781, reset_in_seconds: 6 * 86400 + 4 * 3600 },
    },
  }, { color: false });
  assert.equal(line, 'Orchestrator (Neon) | ctx 34% | 5h 49% (2h59m) | 7d 78% (6d4h, 27%/d vs 13%/d) | idle');

  // Very early in the week (<3h elapsed) omits pace.
  const early = formatStatusLine({
    model: { display_name: 'Gemini' },
    quota: { 'gemini-7d': { remaining_fraction: 0.99, reset_in_seconds: 7 * 86400 - 3600 } },
  }, { color: false });
  assert.equal(early, 'Gemini | ctx -- | 5h -- | 7d 99% (6d23h) | idle');

  // Very near reset (<6h remaining) omits pace.
  const nearReset = formatStatusLine({
    model: { display_name: 'Gemini' },
    quota: { 'gemini-7d': { remaining_fraction: 0.1, reset_in_seconds: 3 * 3600 } },
  }, { color: false });
  assert.equal(nearReset, 'Gemini | ctx -- | 5h -- | 7d 10% (3h0m) | idle');
});

test('CLI execution respects NO_COLOR and exits 0 on empty or malformed stdin', () => {
  for (const input of ['', '{}', '{not-json']) {
    const res = spawnSync(process.execPath, [scriptPath], {
      input,
      encoding: 'utf8',
      env: { ...process.env, NO_COLOR: '1' },
    });
    assert.equal(res.status, 0, res.stderr);
    assert.equal(res.stdout.trim(), 'unknown | ctx -- | 5h -- | 7d -- | idle');
  }
});
