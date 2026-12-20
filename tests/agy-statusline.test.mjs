import assert from 'node:assert/strict';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { spawnSync } from 'node:child_process';
import test from 'node:test';

const source = resolve(import.meta.dirname, '..');
const scriptPath = resolve(source, 'home/dot_local/lib/agy_statusline.py');
const relativeSettings = '.gemini/antigravity-cli/settings.json';
const relativeScript = '.local/lib/agy_statusline.py';

const expectedCommands = {
  linux: '"$HOME/.local/bin/uv" run --no-project --offline -- python "$HOME/.local/lib/agy_statusline.py"',
  windows: '%USERPROFILE%\\.local\\bin\\uv.exe run --no-project --offline -- python %USERPROFILE%\\.local\\lib\\agy_statusline.py',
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

test('agy_statusline.py uses LF line endings', () => {
  assert.equal(readFileSync(scriptPath, 'utf8').includes('\r'), false);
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

  test(`chezmoi deploys agy_statusline.py to ${relativeScript} on ${os}`, (t) => {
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

test('CLI execution respects NO_COLOR and exits 0 on empty or malformed stdin', () => {
  for (const input of ['', '{}', '{not-json']) {
    const res = spawnSync('uv', ['run', '--no-project', '--offline', '--', 'python', scriptPath], {
      input,
      encoding: 'utf8',
      env: { ...process.env, NO_COLOR: '1' },
    });
    assert.ifError(res.error);
    assert.equal(res.status, 0, res.stderr);
    assert.equal(res.stdout.trim(), 'unknown | ctx -- | 5h -- | 7d -- | idle');
  }
});
