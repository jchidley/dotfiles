import assert from 'node:assert/strict';
import { mkdtempSync, mkdirSync, readFileSync, writeFileSync, symlinkSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { resolve, join } from 'node:path';
import { spawnSync } from 'node:child_process';
import test from 'node:test';

const repositoryRoot = resolve(import.meta.dirname, '..');
const minimalFlags = ['-ne', '-ns', '-np', '-nc', '--no-themes', '--no-approve'];
const codemodeFlags = ['-e', 'builtin:codemode', '--no-mcp'];
const literalArgs = ['--print', 'a b', '', '*', 'quote"', '--', 'after separator'];

let cachedUv;
function resolveUv() {
  if (cachedUv) return cachedUv;
  if (process.platform === 'win32') {
    const found = spawnSync('pwsh.exe', [
      '-NoLogo', '-NoProfile', '-NonInteractive', '-Command',
      '(Get-Command -Name uv -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source',
    ], { encoding: 'utf8' });
    assert.equal(found.status, 0, found.stderr);
    cachedUv = found.stdout.trim();
    return cachedUv;
  }
  const found = spawnSync('/bin/bash', ['-c', 'command -v uv'], { encoding: 'utf8' });
  assert.equal(found.status, 0, found.stderr);
  cachedUv = found.stdout.trim();
  return cachedUv;
}

function renderIgnoreForOs(operatingSystem, t) {
  const root = mkdtempSync(join(tmpdir(), 'pimin-ignore-'));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const config = join(root, 'chezmoi.toml');
  writeFileSync(config, '');
  const result = spawnSync('chezmoi', [
    'execute-template', '--config', config,
    '--override-data', JSON.stringify({ chezmoi: { os: operatingSystem } }),
    '--file', join(repositoryRoot, 'home/.chezmoiignore'),
  ], { encoding: 'utf8' });
  assert.equal(result.status, 0, result.stderr);
  return result.stdout.split(/\r?\n/).filter((line) => line && !line.startsWith('#'));
}

test('chezmoiignore gates pimin launchers, core/launcher use LF, and PS profile drops pimin function', (t) => {
  const linux = renderIgnoreForOs('linux', t);
  const windows = renderIgnoreForOs('windows', t);
  const targets = [
    '.local/bin/pimin',
    '.local/bin/jpimin',
    '.local/bin/pimin.ps1',
    '.local/lib/pimin.py',
  ];

  assert.deepEqual(
    linux.filter((line) => targets.includes(line)),
    ['.local/bin/pimin.ps1'],
  );
  assert.deepEqual(
    windows.filter((line) => targets.includes(line)),
    ['.local/bin/jpimin', '.local/bin/pimin'],
  );

  const bashLauncher = readFileSync(join(repositoryRoot, 'home/dot_local/bin/executable_pimin'), 'utf8');
  assert.ok(bashLauncher.startsWith('#!/usr/bin/env bash\n'));
  assert.equal(bashLauncher.includes('\r'), false, 'executable_pimin must not contain CR bytes');
  assert.equal(
    readFileSync(join(repositoryRoot, 'home/dot_local/lib/pimin.py'), 'utf8').includes('\r'),
    false,
    'pimin.py must not contain CR bytes',
  );

  const psProfile = readFileSync(
    join(repositoryRoot, 'home/Documents/PowerShell/Microsoft.PowerShell_profile.ps1'),
    'utf8',
  );
  assert.equal(/function\s+pimin\b/.test(psProfile), false, 'Microsoft.PowerShell_profile.ps1 should no longer define function pimin');
});

for (const command of ['jpi', 'pi']) {
  test(`${command}min forwards fixed flags and literal arguments, cwd, environment and exit status`, { skip: process.platform === 'win32' }, (t) => {
    const root = mkdtempSync(join(tmpdir(), 'pi-min-'));
    t.after(() => rmSync(root, { recursive: true, force: true }));
    writeFileSync(join(root, command), `#!/usr/bin/env bash
exec node -e 'console.log(JSON.stringify({args: process.argv.slice(1), cwd: process.cwd(), marker: process.env.PI_TEST_MARKER})); process.exit(Number(process.env.PI_TEST_EXIT || 0));' -- "$@"
`, { mode: 0o755 });
    // Materialize the chezmoi-managed executable, relative symlink, and shared core in a path with spaces.
    const bin = join(root, 'installed bin');
    const lib = join(root, 'lib');
    mkdirSync(bin);
    mkdirSync(lib);
    const sourceBin = resolve(repositoryRoot, 'home/dot_local/bin');
    const sourceLib = resolve(repositoryRoot, 'home/dot_local/lib');
    writeFileSync(join(lib, '_win_exec.py'), readFileSync(join(sourceLib, '_win_exec.py')));
    writeFileSync(join(lib, 'pimin.py'), readFileSync(join(sourceLib, 'pimin.py')));
    writeFileSync(join(bin, 'pimin'), readFileSync(join(sourceBin, 'executable_pimin')), { mode: 0o755 });
    const target = readFileSync(join(sourceBin, 'symlink_jpimin'), 'utf8').trim();
    assert.equal(target, 'pimin');
    symlinkSync(target, join(bin, 'jpimin'));
    const launcher = join(bin, `${command}min`);
    const home = join(root, 'home');
    const realHome = process.env.HOME ?? home;
    const envBase = {
      ...process.env,
      HOME: home,
      XDG_DATA_HOME: process.env.XDG_DATA_HOME ?? join(realHome, '.local/share'),
      UV_CACHE_DIR: process.env.UV_CACHE_DIR ?? join(realHome, '.cache/uv'),
      PIMIN_UV: resolveUv(),
      PI_CODING_AGENT_DIR: '',
      PATH: `${root}:${process.env.PATH}`,
      PI_TEST_MARKER: 'keep',
    };
    const run = (args = [], exit = '0') => spawnSync(launcher, args, {
      cwd: root,
      encoding: 'utf8',
      env: { ...envBase, PI_TEST_EXIT: exit },
    });
    const fixed = command === 'pi'
      ? [...minimalFlags, ...codemodeFlags, '--tools', 'read,bash,edit,write,codemode']
      : [...minimalFlags, '--tools', 'read,bash,edit,write'];
    for (const args of [[], literalArgs]) {
      const result = run(args);
      assert.equal(result.status, 0, result.stderr);
      assert.deepEqual(JSON.parse(result.stdout), { args: [...fixed, ...args], cwd: root, marker: 'keep' });
    }
    assert.equal(run([], '23').status, 23);
  });
}

test('PowerShell pimin.ps1 forwards fixed flags, literal arguments, environment and exit status', { skip: process.platform !== 'win32' }, (t) => {
  const root = mkdtempSync(join(tmpdir(), 'pi-min-ps-'));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const bin = join(root, 'bin');
  mkdirSync(bin);
  const psScript = join(repositoryRoot, 'home/dot_local/bin/pimin.ps1');
  const stub = [
    '$payload = @{ args = @($args); marker = $env:PI_TEST_MARKER } | ConvertTo-Json -Compress',
    'Write-Output $payload',
    '$code = if ($env:PI_TEST_EXIT) { [int]$env:PI_TEST_EXIT } else { 0 }',
    'exit $code',
    '',
  ].join('\n');
  writeFileSync(join(bin, 'pi.ps1'), stub);

  const uvExe = resolveUv();
  const q = (v) => `'${v.replaceAll("'", "''")}'`;
  const runCase = (args, exitCode = '0') => {
    const command = [
      "$ErrorActionPreference = 'Stop'",
      `$env:PIMIN_UV = ${q(uvExe)}`,
      `$env:PATH = ${q(bin)}`,
      "$env:PI_TEST_MARKER = 'keep'",
      `$env:PI_TEST_EXIT = ${q(exitCode)}`,
      `$piminArgs = ConvertFrom-Json ${q(JSON.stringify(args))}`,
      `& ${q(psScript)} @piminArgs`,
      'exit $LASTEXITCODE',
    ].join('\n');
    return spawnSync('pwsh.exe', [
      '-NoLogo', '-NoProfile', '-NonInteractive',
      '-EncodedCommand', Buffer.from(command, 'utf16le').toString('base64'),
    ], { encoding: 'utf8' });
  };

  const fixed = [...minimalFlags, ...codemodeFlags, '--tools', 'read,powershell,edit,write,codemode'];
  for (const args of [[], literalArgs]) {
    const result = runCase(args);
    assert.equal(result.status, 0, result.error?.message ?? result.stderr);
    assert.deepEqual(JSON.parse(result.stdout), { args: [...fixed, ...args], marker: 'keep' });
  }
  assert.equal(runCase([], '23').status, 23);
});
