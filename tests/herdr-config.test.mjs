import assert from 'node:assert/strict';
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { spawnSync } from 'node:child_process';
import test from 'node:test';

const source = resolve(import.meta.dirname, '..');
const relativeTarget = 'AppData/Roaming/herdr/config.toml';

function fixture(t, os = 'windows') {
  const root = mkdtempSync(join(tmpdir(), 'herdr-config-'));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const home = join(root, 'home');
  const config = join(root, 'chezmoi.toml');
  mkdirSync(home);
  writeFileSync(config, '');
  const target = join(home, relativeTarget);

  function chezmoi(args, input) {
    const result = spawnSync('chezmoi', [
      '--source', source, '--destination', home, '--config', config,
      '--persistent-state', join(root, 'state.bolt'), '--cache', join(root, 'cache'),
      '--no-tty', '--override-data', JSON.stringify({ chezmoi: { os } }), ...args,
    ], { encoding: 'utf8', input });
    assert.ifError(result.error);
    return result;
  }

  return {
    chezmoi,
    apply: () => chezmoi(['apply', '--parent-dirs', target]),
    write(contents) {
      mkdirSync(dirname(target), { recursive: true });
      writeFileSync(target, contents);
    },
    read: () => readFileSync(target, 'utf8'),
    settings() {
      const result = chezmoi(['execute-template', '--with-stdin', '{{ .chezmoi.stdin | fromToml | toJson }}'],
        readFileSync(target, 'utf8'));
      assert.equal(result.status, 0, result.stderr);
      return JSON.parse(result.stdout);
    },
  };
}

test('Windows apply creates the Herdr config on a fresh home', (t) => {
  const f = fixture(t);
  const result = f.apply();
  assert.equal(result.status, 0, result.stderr);
  assert.deepEqual(f.settings(), { terminal: { kitty_graphics: false } });
});

test('Windows apply overrides an enabled value and preserves other settings', (t) => {
  const f = fixture(t);
  f.write('onboarding = false\n[terminal]\nkitty_graphics = true\nother_setting = 42\n'
    + '\n[theme]\nname = "gruvbox"\n');
  const result = f.apply();
  assert.equal(result.status, 0, result.stderr);
  assert.deepEqual(f.settings(), {
    onboarding: false,
    terminal: { kitty_graphics: false, other_setting: 42 },
    theme: { name: 'gruvbox' },
  });
});

test('Windows apply leaves a compliant config byte-for-byte unchanged', (t) => {
  const f = fixture(t);
  const original = '# Local settings\r\n[terminal]\r\nkitty_graphics=false # workaround\r\n';
  f.write(original);
  const result = f.apply();
  assert.equal(result.status, 0, result.stderr);
  assert.equal(f.read(), original);
});

test('Windows apply fails rather than overwriting malformed TOML', (t) => {
  const f = fixture(t);
  const original = '[terminal\nkitty_graphics = true\n';
  f.write(original);
  const result = f.apply();
  assert.equal(result.status, 1, result.stderr);
  assert.match(result.stderr, /fromToml/);
  assert.equal(f.read(), original);
});

test('Linux does not manage the native Windows Herdr config', (t) => {
  const f = fixture(t, 'linux');
  const result = f.chezmoi(['managed', '--include=files']);
  assert.equal(result.status, 0, result.stderr);
  const files = result.stdout.replaceAll('\\', '/').split(/\r?\n/);
  assert.ok(files.includes('.config/herdr/config.toml'));
  assert.ok(!files.includes(relativeTarget));
});

test('Windows excludes Linux-only dotfiles and source-only icon assets', (t) => {
  const f = fixture(t, 'windows');
  const result = f.chezmoi(['managed', '--include=files']);
  assert.equal(result.status, 0, result.stderr);
  const files = result.stdout.replaceAll('\\', '/').split(/\r?\n/);
  for (const expected of [
    'AppData/Roaming/herdr/config.toml',
    'AppData/Local/dotfiles/icons/debian-official-swirl.png',
    'AppData/Local/dotfiles/icons/herdr-logo.png',
    'AppData/Roaming/helix/languages.toml',
  ]) {
    assert.ok(files.includes(expected), `expected Windows to manage ${expected}`);
  }
  for (const excluded of [
    '.bashrc',
    '.bashrc_custom',
    '.bashrc_debian',
    '.tmux.conf',
    '.config/herdr/config.toml',
    '.gnupg/gpg-agent.conf',
    '.local/lib/credential-login.sh',
    '.local/bin/winapp',
    'AppData/Local/dotfiles/icons/README.md',
    'AppData/Local/dotfiles/icons/openlogo-nd.svg',
  ]) {
    assert.ok(!files.includes(excluded), `expected Windows to ignore ${excluded}`);
  }
});
