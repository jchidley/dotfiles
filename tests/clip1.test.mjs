import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import test from 'node:test';

const repositoryRoot = path.resolve(import.meta.dirname, '..');
const bashScript = path.join(repositoryRoot, 'home/dot_local/bin/executable_clip1');
const c1Symlink = path.join(repositoryRoot, 'home/dot_local/bin/symlink_c1');
const psClip1Script = path.join(repositoryRoot, 'home/dot_local/bin/clip1.ps1');
const psC1Script = path.join(repositoryRoot, 'home/dot_local/bin/c1.ps1');
const pythonCore = path.join(repositoryRoot, 'home/dot_local/lib/clip1.py');
const isLinux = process.platform === 'linux';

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
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'clip1-ignore-'));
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

function createBashFixture({ wsl = false, clipboardInitial = '' } = {}) {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'clip1-test-'));
  const bin = path.join(home, 'bin');
  const clipFile = path.join(home, 'clipboard.txt');
  const writeCountFile = path.join(home, 'write-count.txt');
  fs.mkdirSync(bin);
  fs.writeFileSync(clipFile, clipboardInitial);
  fs.writeFileSync(writeCountFile, '0');

  if (wsl) {
    const winClip = path.join(home, 'git/agent-skills/skills/windows-env/win-clipboard');
    writeExecutable(
      winClip,
      `#!/usr/bin/env bash
set -euo pipefail
case "\${1:-get}" in
  get) cat "$CLIP_FILE" ;;
  set)
    cat > "$CLIP_FILE"
    count=$(cat "$WRITE_COUNT_FILE")
    printf '%s' "$((count + 1))" > "$WRITE_COUNT_FILE"
    ;;
  *) exit 1 ;;
esac
`,
    );
  } else {
    writeExecutable(
      path.join(bin, 'xclip'),
      `#!/usr/bin/env bash
set -euo pipefail
for arg in "$@"; do
  if [[ $arg == -o ]]; then
    cat "$CLIP_FILE"
    exit 0
  fi
  if [[ $arg == -i ]]; then
    cat > "$CLIP_FILE"
    count=$(cat "$WRITE_COUNT_FILE")
    printf '%s' "$((count + 1))" > "$WRITE_COUNT_FILE"
    exit 0
  fi
done
exit 1
`,
    );
  }

  return { home, bin, clipFile, writeCountFile };
}

function runBashClip1(context, args, { input = undefined, envOverrides = {} } = {}) {
  const realHome = process.env.HOME ?? context.home;
  const env = {
    PATH: `${context.bin}:/usr/bin:/bin`,
    HOME: context.home,
    XDG_DATA_HOME: process.env.XDG_DATA_HOME ?? path.join(realHome, '.local/share'),
    UV_CACHE_DIR: process.env.UV_CACHE_DIR ?? path.join(realHome, '.cache/uv'),
    CLIP1_UV: resolveUv(),
    CLIP_FILE: context.clipFile,
    WRITE_COUNT_FILE: context.writeCountFile,
    WSL_DISTRO_NAME: '',
    WSL_INTEROP: '',
    WAYLAND_DISPLAY: '',
    ...envOverrides,
  };
  if (process.env.UV_PYTHON_INSTALL_DIR) {
    env.UV_PYTHON_INSTALL_DIR = process.env.UV_PYTHON_INSTALL_DIR;
  }
  return spawnSync('/bin/bash', [bashScript, ...args], {
    encoding: 'utf8',
    env,
    input,
  });
}

function runPwsh(args, { input = undefined, env = process.env } = {}) {
  const pwsh = 'pwsh.exe';
  return spawnSync(pwsh, ['-NoLogo', '-NoProfile', '-NonInteractive', ...args], {
    encoding: 'utf8',
    input,
    env,
  });
}

test('symlink_c1 targets clip1, core/launcher use LF, and chezmoiignore gates clip1/c1 per OS', (t) => {
  assert.equal(fs.readFileSync(c1Symlink, 'utf8').trim(), 'clip1');
  const rawBash = fs.readFileSync(bashScript, 'utf8');
  assert.ok(rawBash.startsWith('#!/usr/bin/env bash\n'));
  assert.equal(rawBash.includes('\r'), false, 'executable_clip1 must not contain CR bytes');
  assert.equal(fs.readFileSync(pythonCore, 'utf8').includes('\r'), false, 'clip1.py must not contain CR bytes');

  const linux = renderIgnoreForOs('linux', t);
  const windows = renderIgnoreForOs('windows', t);
  const targets = [
    '.local/bin/clip1',
    '.local/bin/c1',
    '.local/bin/clip1.ps1',
    '.local/bin/c1.ps1',
    '.local/lib/clip1.py',
  ];

  assert.deepEqual(
    linux.filter((line) => targets.includes(line)),
    ['.local/bin/clip1.ps1', '.local/bin/c1.ps1'],
  );
  assert.deepEqual(
    windows.filter((line) => targets.includes(line)),
    ['.local/bin/clip1', '.local/bin/c1'],
  );
});

test('Bash clip1 flattens wrapped commands, unwraps continuations, and preserves internal spaces', { skip: !isLinux }, () => {
  const context = createBashFixture();
  try {
    const input = '  chezmoi apply \\\r\n    --verbose \\\n    --message "hello   world" `\n    --dry-run  \n';
    const result = runBashClip1(context, [], { input });

    assert.equal(result.status, 0, result.stderr);
    assert.equal(result.stdout, 'chezmoi apply --verbose --message "hello   world" --dry-run\n');
    // Clipboard must NOT receive a trailing newline.
    assert.equal(fs.readFileSync(context.clipFile, 'utf8'), 'chezmoi apply --verbose --message "hello   world" --dry-run');
    assert.equal(fs.readFileSync(context.writeCountFile, 'utf8'), '1');
  } finally {
    fs.rmSync(context.home, { recursive: true, force: true });
  }
});

test('Bash clip1 -n joins hard-wrapped URLs and Windows paths without inserting spaces', { skip: !isLinux }, () => {
  const context = createBashFixture();
  try {
    const urlResult = runBashClip1(context, ['-n', '--no-copy'], {
      input: '  https://github.com/jchidley/dot\n  files/blob/main/README.md\n',
    });
    assert.equal(urlResult.status, 0, urlResult.stderr);
    assert.equal(urlResult.stdout, 'https://github.com/jchidley/dotfiles/blob/main/README.md\n');
    assert.equal(fs.readFileSync(context.writeCountFile, 'utf8'), '0');

    const pathResult = runBashClip1(context, ['--no-space', '--no-copy'], {
      input: '  C:\\Users\\\n  jackc\\git\\dotfiles\n',
    });
    assert.equal(pathResult.status, 0, pathResult.stderr);
    assert.equal(pathResult.stdout, 'C:\\Users\\jackc\\git\\dotfiles\n');
  } finally {
    fs.rmSync(context.home, { recursive: true, force: true });
  }
});

test('Bash clip1 --clipboard reads WSL win-clipboard even when stdin is redirected', { skip: !isLinux }, () => {
  const context = createBashFixture({
    wsl: true,
    clipboardInitial: '  git status\r\n    --short\r\n',
  });
  try {
    const result = runBashClip1(context, ['--clipboard', '--no-copy'], {
      input: 'ignored stdin\n',
      envOverrides: { WSL_DISTRO_NAME: 'Debian4' },
    });
    assert.equal(result.status, 0, result.stderr);
    assert.equal(result.stdout, 'git status --short\n');
    assert.equal(fs.readFileSync(context.writeCountFile, 'utf8'), '0');
  } finally {
    fs.rmSync(context.home, { recursive: true, force: true });
  }
});

test('Bash clip1 rejects empty input without clobbering the clipboard', { skip: !isLinux }, () => {
  const context = createBashFixture({ clipboardInitial: 'keep-me' });
  try {
    const result = runBashClip1(context, [], { input: '   \n\t\r\n  ' });
    assert.equal(result.status, 1);
    assert.match(result.stderr, /input is empty/);
    assert.equal(fs.readFileSync(context.clipFile, 'utf8'), 'keep-me');
    assert.equal(fs.readFileSync(context.writeCountFile, 'utf8'), '0');
  } finally {
    fs.rmSync(context.home, { recursive: true, force: true });
  }
});

test('PowerShell 7 clip1.ps1 and c1.ps1 parse and flatten identically', { skip: process.platform !== 'win32' }, (t) => {
  const psCheck = runPwsh(['-Command', '$PSVersionTable.PSVersion.Major']);
  if (psCheck.status !== 0) {
    t.skip('pwsh.exe unavailable');
    return;
  }

  const clip1Win = psClip1Script;
  const c1Win = psC1Script;
  const env = { ...process.env, CLIP1_UV: resolveUv() };

  // Parse-check both PowerShell scripts for syntax errors.
  const parseResult = runPwsh([
    '-Command',
    `$ErrorActionPreference = 'Stop'
$files = @('${clip1Win}', '${c1Win}');
foreach ($f in $files) {
  $tokens = $null; $errors = $null
  $null = [System.Management.Automation.Language.Parser]::ParseFile($f, [ref]$tokens, [ref]$errors)
  if ($errors.Count -gt 0) { throw "Parse error in $($f): $($errors[0].Message)" }
}
Write-Output 'PARSE_OK'`,
  ], { env });
  assert.equal(parseResult.status, 0, parseResult.stderr);
  assert.equal(parseResult.stdout.trim(), 'PARSE_OK');

  // Exercise wrapped command + continuations + internal spaces via c1.ps1 (--no-copy leaves live clipboard untouched).
  const cmdResult = runPwsh([
    '-Command',
    `$ErrorActionPreference = 'Stop'
$text = "  chezmoi apply \\\`r\`n    --verbose \\\`n    --message \`"hello   world\`" \`\`\`n    --dry-run  "
$text | & '${c1Win}' --no-copy`,
  ], { env });
  assert.equal(cmdResult.status, 0, cmdResult.stderr);
  assert.equal(cmdResult.stdout.trim(), 'chezmoi apply --verbose --message "hello   world" --dry-run');

  // Exercise -n / --no-space on hard-wrapped URL and Windows path.
  const urlResult = runPwsh([
    '-Command',
    `$ErrorActionPreference = 'Stop'
"  https://github.com/jchidley/dot\`n  files/blob/main/README.md" | & '${clip1Win}' -n --no-copy`,
  ], { env });
  assert.equal(urlResult.status, 0, urlResult.stderr);
  assert.equal(urlResult.stdout.trim(), 'https://github.com/jchidley/dotfiles/blob/main/README.md');

  const pathResult = runPwsh([
    '-Command',
    `$ErrorActionPreference = 'Stop'
"  C:\\Users\\\`n  jackc\\git\\dotfiles" | & '${clip1Win}' --no-space --no-copy`,
  ], { env });
  assert.equal(pathResult.status, 0, pathResult.stderr);
  assert.equal(pathResult.stdout.trim(), 'C:\\Users\\jackc\\git\\dotfiles');

  // Empty input must exit 1 without mutating clipboard.
  const emptyResult = runPwsh([
    '-Command',
    `$ErrorActionPreference = 'Stop'
"   \`n  " | & '${clip1Win}' --no-copy`,
  ], { env });
  assert.equal(emptyResult.status, 1);
  assert.match(emptyResult.stderr, /input is empty/);
});
