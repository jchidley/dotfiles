import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';

const sourcePath = new URL('../private_dot_ssh/private_config', import.meta.url).pathname;

function config(path, host) {
  const result = spawnSync('ssh', ['-G', '-F', path, host], { encoding: 'utf8' });
  assert.equal(result.status, 0, result.stderr);
  return Object.fromEntries(result.stdout.trimEnd().split(/\r?\n/).map(line => {
    const split = line.indexOf(' ');
    return [line.slice(0, split), line.slice(split + 1)];
  }));
}

const cases = [
  ['wykh32j', 'wykh32j.chidley.home', 'wykh32j.chidley.home'],
  ['wykh32j.chidley.home', 'wykh32j.chidley.home', 'wykh32j.chidley.home'],
  ['wykh32j-wifi', 'wykh32j-wifi.chidley.home', 'wykh32j.chidley.home'],
  ['wykh32j-wifi.chidley.home', 'wykh32j-wifi.chidley.home', 'wykh32j.chidley.home'],
  ['wykh32j-eth', 'wykh32j-eth.chidley.home', 'wykh32j.chidley.home'],
  ['wykh32j-eth.chidley.home', 'wykh32j-eth.chidley.home', 'wykh32j.chidley.home'],
  ['wykh32j-deb', 'wykh32j-deb.chidley.home', 'wykh32j-deb.chidley.home'],
  ['wykh32j-deb.chidley.home', 'wykh32j-deb.chidley.home', 'wykh32j-deb.chidley.home'],
  ['wykh32j-deb.local', 'wykh32j-deb.chidley.home', 'wykh32j-deb.chidley.home'],
  ['wykh32j-deb-wifi', 'wykh32j-deb-wifi.chidley.home', 'wykh32j-deb.chidley.home'],
  ['wykh32j-deb-wifi.chidley.home', 'wykh32j-deb-wifi.chidley.home', 'wykh32j-deb.chidley.home'],
  ['wykh32j-deb-eth', 'wykh32j-deb-eth.chidley.home', 'wykh32j-deb.chidley.home'],
  ['wykh32j-deb-eth.chidley.home', 'wykh32j-deb-eth.chidley.home', 'wykh32j-deb.chidley.home'],
  ['wykh32j-win', 'wykh32j-win.chidley.home', 'wykh32j-win.chidley.home'],
  ['wykh32j-win.chidley.home', 'wykh32j-win.chidley.home', 'wykh32j-win.chidley.home'],
  ['wykh32j-win-wifi', 'wykh32j-win-wifi.chidley.home', 'wykh32j-win.chidley.home'],
  ['wykh32j-win-wifi.chidley.home', 'wykh32j-win-wifi.chidley.home', 'wykh32j-win.chidley.home'],
  ['wykh32j-win-eth', 'wykh32j-win-eth.chidley.home', 'wykh32j-win.chidley.home'],
  ['wykh32j-win-eth.chidley.home', 'wykh32j-win-eth.chidley.home', 'wykh32j-win.chidley.home'],
  ['wykh32j-alp', 'wykh32j-alp.chidley.home', 'wykh32j-alp.chidley.home'],
  ['wykh32j-alp.chidley.home', 'wykh32j-alp.chidley.home', 'wykh32j-alp.chidley.home'],
  ['wykh32j-alp-wifi', 'wykh32j-alp-wifi.chidley.home', 'wykh32j-alp.chidley.home'],
  ['wykh32j-alp-wifi.chidley.home', 'wykh32j-alp-wifi.chidley.home', 'wykh32j-alp.chidley.home'],
  ['wykh32j-alp-eth', 'wykh32j-alp-eth.chidley.home', 'wykh32j-alp.chidley.home'],
  ['wykh32j-alp-eth.chidley.home', 'wykh32j-alp-eth.chidley.home', 'wykh32j-alp.chidley.home'],
];

test('wykh32j aliases use router DNS with strict host trust and IPQoS none', t => {
  const dir = mkdtempSync(join(tmpdir(), 'ssh-routing-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  const path = join(dir, 'config');
  // Exercise managed rules without reading the operator's optional includes.
  writeFileSync(path, readFileSync(sourcePath, 'utf8').replace(/^Include .*$/gm, ''));

  for (const [host, expectedHostName, expectedKeyAlias] of cases) {
    const settings = config(path, host);
    assert.equal(settings.hostname, expectedHostName, host);
    assert.equal(settings.hostkeyalias, expectedKeyAlias, host);
    assert.equal(settings.user, 'jack', host);
    assert.equal(settings.proxycommand, undefined, host);
    assert.equal(settings.proxyjump, undefined, host);
    assert.equal(settings.stricthostkeychecking, 'true', host);
    assert.match(settings.userknownhostsfile, /[\\/]\.ssh[\\/]nuc-known_hosts$/, host);
    assert.equal(settings.checkhostip, 'no', host);
    assert.equal(settings.updatehostkeys, 'false', host);
    assert.equal(settings.verifyhostkeydns, 'false', host);
    assert.equal(settings.identitiesonly, 'yes', host);
    assert.equal(settings.connecttimeout, '3', host);
    assert.equal(settings.ipqos, 'none none', host);
  }

  const unrelated = config(path, 'debian-nuc');
  assert.equal(unrelated.hostname, 'debian-nuc');
  assert.equal(unrelated.proxycommand, undefined);
  assert.equal(unrelated.hostkeyalias, undefined);
  assert.notEqual(unrelated.ipqos, 'none none');
});

test('Include ~/.ssh/nuc-names.conf is evaluated unconditionally for non-wykh32j hosts', t => {
  const dir = mkdtempSync(join(tmpdir(), 'ssh-routing-inc-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  const included = join(dir, 'nuc-names.conf');
  writeFileSync(included, 'Host other-nuc\n  HostName other-nuc.chidley.home\n  StrictHostKeyChecking yes\n');
  const path = join(dir, 'config');
  writeFileSync(
    path,
    readFileSync(sourcePath, 'utf8')
      .replace(/^Include ~\/\.ssh\/local\.conf$/gm, '')
      .replace(/^Include ~\/\.ssh\/nuc-names\.conf$/gm, `Include ${included}`)
  );

  const settings = config(path, 'other-nuc');
  assert.equal(settings.hostname, 'other-nuc.chidley.home');
  assert.equal(settings.stricthostkeychecking, 'true');
});

test('legacy proxy transport script is retired', () => {
  assert.equal(existsSync(new URL('../private_dot_ssh/private_wykh32j-route.cjs', import.meta.url)), false);
});
