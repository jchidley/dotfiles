import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import test from 'node:test';

const repositoryRoot = path.resolve(import.meta.dirname, '..');
const bashScript = path.join(repositoryRoot, 'home/dot_local/bin/executable_agentupdate');
const psScript = path.join(repositoryRoot, 'home/dot_local/bin/agentupdate.ps1');
const pythonCore = path.join(repositoryRoot, 'home/dot_local/lib/agentupdate.py');
const winExecLib = path.join(repositoryRoot, 'home/dot_local/lib/_win_exec.py');
const isLinux = process.platform === 'linux';
const AGENTS = ['pi', 'agy', 'codex', 'claude'];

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
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'agentupdate-ignore-'));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const config = path.join(root, 'chezmoi.toml');
  fs.writeFileSync(config, '');
  const result = spawnSync('chezmoi', [
    'execute-template', '--config', config,
    '--override-data', JSON.stringify({ chezmoi: { os: operatingSystem } }),
    '--file', path.join(repositoryRoot, 'home/.chezmoiignore'),
  ], { encoding: 'utf8' });
  assert.equal(result.status, 0, result.stderr);
  return result.stdout.split(/\r?\n/).filter((line) => line && !line.startsWith('#'));
}

function writeExecutable(filePath, content) {
  fs.mkdirSync(path.dirname(filePath), { recursive: true });
  fs.writeFileSync(filePath, content);
  fs.chmodSync(filePath, 0o755);
}

function psSingleQuote(value) {
  return `'${value.replaceAll("'", "''")}'`;
}

function runPwsh(args, { env = process.env } = {}) {
  return spawnSync('pwsh.exe', ['-NoLogo', '-NoProfile', '-NonInteractive', ...args], {
    encoding: 'utf8',
    env,
  });
}

function createPwshFixture({ agents = AGENTS, exitCodes = {} } = {}) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'agentupdate-ps-'));
  const bin = path.join(dir, 'bin');
  const logFile = path.join(dir, 'calls.log');
  fs.mkdirSync(bin);
  fs.writeFileSync(logFile, '');

  for (const agent of agents) {
    const code = exitCodes[agent] ?? 0;
    const stub = [
      `Add-Content -LiteralPath $env:AGENTUPDATE_LOG -Value ("${agent} " + ($args -join ' '))`,
      `Write-Output "${agent} stub output"`,
      `exit ${code}`,
      '',
    ].join('\n');
    fs.writeFileSync(path.join(bin, `${agent}.ps1`), stub);
  }

  return { dir, bin, logFile };
}

function runPwshAgentupdate(context, args = []) {
  const uvExe = resolveUv();
  const argLiterals = args.map(psSingleQuote).join(' ');
  const command = [
    "$ErrorActionPreference = 'Stop'",
    `$env:AGENTUPDATE_UV = ${psSingleQuote(uvExe)}`,
    `$env:PATH = ${psSingleQuote(context.bin)}`,
    `$env:AGENTUPDATE_LOG = ${psSingleQuote(context.logFile)}`,
    `& ${psSingleQuote(psScript)} ${argLiterals}`.trim(),
    'exit $LASTEXITCODE',
  ].join('\n');
  return runPwsh(['-Command', command]);
}

function readCalls(logFile) {
  const raw = fs.readFileSync(logFile, 'utf8').trim();
  return raw ? raw.split(/\r?\n/) : [];
}

function createBashFixture({ agents = AGENTS, exitCodes = {} } = {}) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'agentupdate-sh-'));
  const bin = path.join(dir, 'bin');
  const logFile = path.join(dir, 'calls.log');
  fs.mkdirSync(bin);
  fs.writeFileSync(logFile, '');

  for (const agent of agents) {
    const code = exitCodes[agent] ?? 0;
    writeExecutable(
      path.join(bin, agent),
      `#!/usr/bin/env bash
set -euo pipefail
printf '%s %s\n' '${agent}' "$*" >> "$AGENTUPDATE_LOG"
printf '%s stub output\n' '${agent}'
exit ${code}
`,
    );
  }

  return { dir, bin, logFile };
}

function runBashAgentupdate(context, args = []) {
  const env = {
    PATH: `${context.bin}:/usr/bin:/bin`,
    HOME: process.env.HOME ?? context.dir,
    AGENTUPDATE_UV: resolveUv(),
    AGENTUPDATE_LOG: context.logFile,
  };
  for (const key of ['XDG_DATA_HOME', 'UV_PYTHON_INSTALL_DIR', 'UV_CACHE_DIR']) {
    if (process.env[key]) env[key] = process.env[key];
  }
  return spawnSync('/bin/bash', [bashScript, ...args], {
    encoding: 'utf8',
    env,
  });
}

function assertMatchesMatrix(t, { createFixture, run }) {
  t.after(() => {});

  const runCase = (name, opts, fn) => {
    const context = createFixture(opts);
    try {
      fn(context);
    } catch (err) {
      err.message = `[${name}] ${err.message}`;
      throw err;
    } finally {
      fs.rmSync(context.dir, { recursive: true, force: true });
    }
  };

  runCase('help', {}, (ctx) => {
    const result = run(ctx, ['--help']);
    assert.equal(result.status, 0, result.stderr);
    assert.match(result.stdout, /Usage: agentupdate \[OPTIONS\] \[AGENT\.\.\.\]/);
    assert.match(result.stdout, /--no-extensions/);
    assert.match(result.stdout, /--fail-fast/);
    assert.deepEqual(readCalls(ctx.logFile), []);
  });

  runCase('default order', {}, (ctx) => {
    const result = run(ctx, []);
    assert.equal(result.status, 0, result.stderr);
    assert.deepEqual(readCalls(ctx.logFile), [
      'pi update --all',
      'agy update',
      'codex update',
      'claude update',
    ]);
    assert.match(result.stdout, /==> pi update --all/);
    assert.match(result.stdout, /==> agy update/);
    assert.match(result.stdout, /==> codex update/);
    assert.match(result.stdout, /==> claude update/);
    assert.match(result.stdout, /Summary:\r?\n  pi      ok\r?\n  agy     ok\r?\n  codex   ok\r?\n  claude  ok/);
  });

  runCase('no-extensions flag', {}, (ctx) => {
    const result = run(ctx, ['--no-extensions']);
    assert.equal(result.status, 0, result.stderr);
    assert.deepEqual(readCalls(ctx.logFile), [
      'pi update',
      'agy update',
      'codex update',
      'claude update',
    ]);
    assert.match(result.stdout, /==> pi update\r?\n/);
  });

  runCase('continue on failure default', { exitCodes: { agy: 2 } }, (ctx) => {
    const result = run(ctx, []);
    assert.equal(result.status, 1);
    assert.deepEqual(readCalls(ctx.logFile), [
      'pi update --all',
      'agy update',
      'codex update',
      'claude update',
    ]);
    assert.match(result.stdout, /Summary:\r?\n  pi      ok\r?\n  agy     failed \(exit 2\)\r?\n  codex   ok\r?\n  claude  ok/);
  });

  runCase('fail-fast', { exitCodes: { agy: 2 } }, (ctx) => {
    const result = run(ctx, ['--fail-fast']);
    assert.equal(result.status, 1);
    assert.deepEqual(readCalls(ctx.logFile), [
      'pi update --all',
      'agy update',
    ]);
    assert.match(result.stdout, /Summary:\r?\n  pi      ok\r?\n  agy     failed \(exit 2\)\r?\n  codex   not run\r?\n  claude  not run/);
  });

  runCase('missing CLI skipped in default mode', { agents: ['pi', 'agy', 'claude'] }, (ctx) => {
    const result = run(ctx, []);
    assert.equal(result.status, 0, result.stderr);
    assert.deepEqual(readCalls(ctx.logFile), [
      'pi update --all',
      'agy update',
      'claude update',
    ]);
    assert.match(result.stderr, /agentupdate: codex not found on PATH \(skipping\)/);
    assert.match(result.stdout, /  codex   skipped \(not found\)/);
  });

  runCase('explicit subset deduplicated', {}, (ctx) => {
    const result = run(ctx, ['pi', 'claude', 'pi']);
    assert.equal(result.status, 0, result.stderr);
    assert.deepEqual(readCalls(ctx.logFile), [
      'pi update --all',
      'claude update',
    ]);
    assert.match(result.stdout, /Summary:\r?\n  pi      ok\r?\n  claude  ok/);
  });

  runCase('explicit missing CLI fails', { agents: ['pi', 'agy', 'claude'] }, (ctx) => {
    const result = run(ctx, ['codex', 'pi']);
    assert.equal(result.status, 1);
    assert.match(result.stderr, /agentupdate: codex not found on PATH/);
    assert.deepEqual(readCalls(ctx.logFile), ['pi update --all']);
    assert.match(result.stdout, /Summary:\r?\n  codex   missing \(not found\)\r?\n  pi      ok/);
  });

  runCase('explicit missing CLI fail-fast', { agents: ['pi', 'agy', 'claude'] }, (ctx) => {
    const result = run(ctx, ['--fail-fast', 'codex', 'pi']);
    assert.equal(result.status, 1);
    assert.deepEqual(readCalls(ctx.logFile), []);
    assert.match(result.stdout, /Summary:\r?\n  codex   missing \(not found\)\r?\n  pi      not run/);
  });

  runCase('unknown option rejected', {}, (ctx) => {
    const result = run(ctx, ['--nope']);
    assert.equal(result.status, 1);
    assert.match(result.stderr, /unknown option: --nope/);
    assert.deepEqual(readCalls(ctx.logFile), []);
  });

  runCase('unknown agent rejected', {}, (ctx) => {
    const result = run(ctx, ['pi', 'unknown']);
    assert.equal(result.status, 1);
    assert.match(result.stderr, /unknown agent: unknown/);
    assert.deepEqual(readCalls(ctx.logFile), []);
  });
}

test('chezmoiignore gates agentupdate launchers per OS and deploys shared Python core everywhere', (t) => {
  const linux = renderIgnoreForOs('linux', t);
  const windows = renderIgnoreForOs('windows', t);
  const targets = [
    '.local/bin/agentupdate',
    '.local/bin/agentupdate.ps1',
    '.local/lib',
    '.local/lib/_win_exec.py',
    '.local/lib/agentupdate.py',
    '.local/lib/credential-agent.sh',
    '.local/lib/credential-login.sh',
  ];

  assert.deepEqual(
    linux.filter((line) => targets.includes(line)),
    ['.local/bin/agentupdate.ps1'],
  );
  assert.deepEqual(
    windows.filter((line) => targets.includes(line)),
    [
      '.local/lib/credential-agent.sh',
      '.local/lib/credential-login.sh',
      '.local/bin/agentupdate',
    ],
  );
});

test('executable_agentupdate and agentupdate.py use LF line endings', () => {
  const rawBash = fs.readFileSync(bashScript, 'utf8');
  assert.ok(rawBash.startsWith('#!/usr/bin/env bash\n'), 'expected #!/usr/bin/env bash shebang with LF');
  assert.equal(rawBash.includes('\r'), false, 'executable_agentupdate must not contain CR bytes');

  const rawPy = fs.readFileSync(pythonCore, 'utf8');
  assert.equal(rawPy.includes('\r'), false, 'agentupdate.py must not contain CR bytes');

  const rawWinExec = fs.readFileSync(winExecLib, 'utf8');
  assert.equal(rawWinExec.includes('\r'), false, '_win_exec.py must not contain CR bytes');
});

test('PowerShell 7 agentupdate.ps1 parses and satisfies CLI contract', { skip: process.platform !== 'win32' }, (t) => {
  const psCheck = runPwsh(['-Command', '$PSVersionTable.PSVersion.Major']);
  if (psCheck.status !== 0) {
    t.skip('pwsh.exe unavailable');
    return;
  }

  const parseResult = runPwsh([
    '-Command',
    `$tokens = $null; $errors = $null
$null = [System.Management.Automation.Language.Parser]::ParseFile(${psSingleQuote(psScript)}, [ref]$tokens, [ref]$errors)
if ($errors.Count -gt 0) { throw "Parse error: $($errors[0].Message)" }
Write-Output 'PARSE_OK'`,
  ]);
  assert.equal(parseResult.status, 0, parseResult.stderr);
  assert.equal(parseResult.stdout.trim(), 'PARSE_OK');

  assertMatchesMatrix(t, {
    createFixture: createPwshFixture,
    run: runPwshAgentupdate,
  });

  // Also verify PowerShell-style parameter aliases.
  const ctx = createPwshFixture();
  try {
    const result = runPwshAgentupdate(ctx, ['-NoExtensions', 'pi']);
    assert.equal(result.status, 0, result.stderr);
    assert.deepEqual(readCalls(ctx.logFile), ['pi update']);
  } finally {
    fs.rmSync(ctx.dir, { recursive: true, force: true });
  }
});

test('Bash executable_agentupdate satisfies CLI contract', { skip: !isLinux }, (t) => {
  assertMatchesMatrix(t, {
    createFixture: createBashFixture,
    run: runBashAgentupdate,
  });
});
