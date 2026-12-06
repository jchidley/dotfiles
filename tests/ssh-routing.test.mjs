import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
const source = new URL('../private_dot_ssh/private_config', import.meta.url);
const wifiAliases = [
  'wykh32j-deb', 'wykh32j-deb-wifi', 'wykh32j-deb.local', 'wykh32j-deb.chidley.home',
  'wykh32j-wifi', 'wykh32j-wifi.chidley.home', 'wykh32j', 'wykh32j.chidley.home',
];
const ethernetAliases = ['wykh32j-deb-eth', 'wykh32j-deb-eth.chidley.home'];

function run(command, args) {
  const result = spawnSync(command, args, { encoding: 'utf8' });
  if (result.error) throw result.error;
  assert.equal(result.status, 0, result.stderr);
  return result.stdout;
}

function config(path, host) {
  return Object.fromEntries(run('ssh', ['-G', '-F', path, host]).trimEnd().split(/\r?\n/).map(line => {
    const split = line.indexOf(' ');
    return [line.slice(0, split), line.slice(split + 1)];
  }));
}

for (const [route, hostname, aliases] of [
  ['Wi-Fi (default)', 'wykh32j-deb.chidley.home', wifiAliases],
  ['Ethernet (explicit fallback)', 'wykh32j-deb-eth.chidley.home', ethernetAliases],
]) {
  test(route + ' aliases connect directly with strict Debian trust', t => {
    const dir = mkdtempSync(join(tmpdir(), 'ssh-routing-'));
    t.after(() => rmSync(dir, { recursive: true, force: true }));
    const path = join(dir, 'config');
    // Exercise the managed aliases without reading the operator's optional includes.
    writeFileSync(path, readFileSync(source, 'utf8').replace(/^Include .*$/gm, ''));

    for (const host of aliases) {
      const settings = config(path, host);
      assert.equal(settings.hostname, hostname, host);
      assert.equal(settings.user, 'jack', host);
      assert.equal(settings.proxycommand, undefined, host);
      assert.equal(settings.proxyjump, undefined, host);
      assert.equal(settings.hostkeyalias, 'wykh32j-deb.chidley.home', host);
      assert.equal(settings.stricthostkeychecking, 'true', host);
      assert.match(settings.userknownhostsfile, /[\\/]\.ssh[\\/]nuc-known_hosts$/, host);
      assert.equal(settings.checkhostip, 'no', host);
      assert.equal(settings.updatehostkeys, 'false', host);
      assert.equal(settings.verifyhostkeydns, 'false', host);
      assert.equal(settings.identitiesonly, 'yes', host);
    }
    const legacy = config(path, 'debian-nuc');
    assert.equal(legacy.hostname, 'debian-nuc');
    assert.equal(legacy.proxycommand, undefined);
    assert.equal(legacy.hostkeyalias, undefined);
  });
}
