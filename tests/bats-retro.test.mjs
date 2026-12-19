import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { readFile } from 'node:fs/promises';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { classify, prepare, questions } from '../scripts/bats-retro/classify.mjs';

const fixture = { id: 'example', source: 'local-only detail', observations: ['A shell test reported an error.'] };
const [item] = prepare([fixture]);
const answers = (probability = 0.1) => Object.fromEntries(
  Object.keys(questions).map(label => [label, { type: 'noul', noul: probability }]),
);
const result = answerMap => Response.json({ model: 'jev-test', answers: answerMap });

test('offline preview exposes exactly the API body without local provenance', async () => {
  const script = fileURLToPath(new URL('../scripts/bats-retro/classify.mjs', import.meta.url));
  const file = fileURLToPath(new URL('../scripts/bats-retro/cases.json', import.meta.url));
  const corpus = JSON.parse(await readFile(file, 'utf8'));
  const proc = spawnSync(process.execPath, [script, file], {
    encoding: 'utf8', env: { ...process.env, TYPESAFE_API_KEY: '' },
  });
  assert.equal(proc.status, 0, proc.stderr);
  const bodies = proc.stdout.trim().split('\n').map(line => JSON.parse(line));
  assert.equal(bodies.length, corpus.length);
  for (const [i, body] of bodies.entries()) {
    assert.deepEqual(Object.keys(body).sort(), ['model', 'questions', 'state']);
    assert.deepEqual(body.state, { observations: corpus[i].observations });
    assert.ok(!JSON.stringify(body).includes(corpus[i].source));
  }
  assert.deepEqual(bodies[0], prepare(corpus)[0].request);
});

test('classifies overlapping observations without turning uncertain or negative values into findings', async () => {
  const response = await classify(item, 'fake-test-key', async (url, options) => {
    assert.equal(url, 'https://api.typesafe.ai/v1/systemone');
    assert.equal(options.method, 'POST');
    assert.equal(options.headers.Authorization, 'Bearer fake-test-key');
    assert.deepEqual(JSON.parse(options.body), item.request);
    return result({
      ...answers(),
      host_resource_failure: { type: 'noul', noul: 0.95 },
      agent_execution_choice: { type: 'noul', noul: 0.85 },
      runner_overhead: { type: 'noul', noul: 0.7 },
      agent_tool_defect: { type: 'noul', noul: 0.3 },
    });
  });
  assert.equal(response.source, fixture.source);
  assert.equal(response.model, 'jev-test');
  assert.deepEqual(response.assessments.host_resource_failure, { evidence: 'supported', probability: 0.95 });
  assert.equal(response.assessments.agent_execution_choice.evidence, 'supported');
  assert.equal(response.assessments.runner_overhead.evidence, 'uncertain');
  assert.equal(response.assessments.agent_tool_defect.evidence, 'uncertain');
  assert.equal(response.assessments.model_comparison.evidence, 'not_supported');
});

test('API failure and unusable model answers are errors, not negative classifications', async () => {
  await assert.rejects(classify(item, 'fake-test-key', async () => new Response(null, { status: 429 })), /HTTP 429/);
  const partial = answers();
  delete partial.model_comparison;
  await assert.rejects(classify(item, 'fake-test-key', async () => result(partial)), /model_comparison/);
  const invalid = { ...answers(), model_comparison: { type: 'noul', noul: 1.1 } };
  await assert.rejects(classify(item, 'fake-test-key', async () => result(invalid)), /model_comparison/);
});

test('duplicate case ids and missing evidence fail during preparation', () => {
  assert.throws(() => prepare([fixture, { ...fixture, observations: ['Different evidence'] }]), /Duplicate case id/);
  assert.throws(() => prepare([{ ...fixture, observations: [] }]), /observations|observation strings/);
});
