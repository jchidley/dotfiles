import { readFile } from 'node:fs/promises';
import { setTimeout as sleep } from 'node:timers/promises';
import { classify, prepare } from './classify.mjs';

const ratePerMillion = 0.042; // Published standard Jev 1.16.0 text-input rate.
const parallelism = 5;

async function main([packetFile, mode, capText, ...extra]) {
  if (!packetFile || extra.length || (mode !== undefined && mode !== '--live')) {
    throw new Error('Usage: node scripts/bats-retro/run-packet.mjs PACKET.json [--live USD_CAP]');
  }
  const packet = JSON.parse(await readFile(packetFile, 'utf8'));
  const cases = prepare([...packet.profiles, ...packet.narrative]);
  // A byte per token plus a request envelope is a deliberately conservative
  // reservation for these plain-text JSON bodies. Check billed tokens too.
  const reserves = cases.map(({ request }) => Buffer.byteLength(JSON.stringify(request)) + 1024);
  const projectedMax = reserves.reduce((sum, tokens) => sum + tokens, 0) * ratePerMillion / 1e6;

  if (mode !== '--live') {
    console.log(JSON.stringify({
      requests: cases.length, profiles: packet.profiles.length, narratives: packet.narrative.length,
      estimatedUpperUsd: projectedMax,
    }));
    return;
  }
  const cap = Number(capText);
  if (!Number.isFinite(cap) || cap <= 0 || projectedMax > cap) {
    throw new Error(`Projected upper estimate $${projectedMax.toFixed(4)} exceeds approved cap or no valid cap was provided`);
  }
  const key = process.env.TYPESAFE_API_KEY;
  if (!key) throw new Error('Set TYPESAFE_API_KEY before requesting live classification');

  const maximumTokens = Math.floor(cap * 1e6 / ratePerMillion);
  let reserved = 0;
  let used = 0;
  let next = 0;
  let failure;
  const output = new Array(cases.length);
  const reserve = i => {
    if (used + reserved + reserves[i] > maximumTokens) throw new Error('Approved budget would be exceeded');
    reserved += reserves[i];
  };
  async function worker() {
    while (!failure && next < cases.length) {
      const i = next++;
      let reservation = 0;
      try {
        for (let attempt = 0; attempt < 3; attempt++) {
          reserve(i);
          reservation = reserves[i];
          try {
            const row = await classify(cases[i], key);
            const input = row.usage?.input_tokens;
            if (!Number.isSafeInteger(input) || input < 0) throw new Error('Missing billable input token count');
            used += input;
            reserved -= reservation;
            reservation = 0;
            if (used + reserved > maximumTokens) throw new Error('Returned usage exceeded the approved budget');
            output[i] = row;
            break;
          } catch (error) {
            // A 429 is an explicit rejected request. Other failures may have
            // reached inference; leave their reservation intact and stop.
            if (!/returned HTTP 429$/.test(error.message) || attempt === 2) throw error;
            reserved -= reservation;
            reservation = 0;
            await sleep(1200 * (attempt + 1));
          }
        }
      } catch (error) {
        failure ??= new Error(`${cases[i].id}: ${error.message}; classification incomplete`);
      }
    }
  }
  await Promise.all(Array.from({ length: parallelism }, worker));
  if (failure) throw failure;
  if (output.filter(Boolean).length !== cases.length) throw new Error('Classifier did not cover the entire packet');
  console.log(JSON.stringify({
    requestedModel: cases[0].request.model,
    approvedCapUsd: cap,
    inputTokens: used,
    costUsdAtStandardRate: used * ratePerMillion / 1e6,
    results: output,
  }));
}

main(process.argv.slice(2)).catch(error => {
  console.error(error.message);
  process.exitCode = 1;
});
