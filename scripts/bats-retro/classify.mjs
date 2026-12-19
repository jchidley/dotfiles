import { readFile } from 'node:fs/promises';
import { pathToFileURL } from 'node:url';

const endpoint = 'https://api.typesafe.ai/v1/systemone';
const model = 'jev-1.16.0';

function noul(question, yes, no) {
  return {
    type: 'noul',
    instructions: `Do the observations document ${question}?`,
    criteria: { true: yes, false: no },
  };
}

// Labels can overlap. A negative means the record does not establish the claim,
// not that the mechanism was impossible.
export const questions = {
  bats_invoked: noul('an actual attempt to run Bats tests',
    'A recorded test command or its output shows an attempted Bats run, including a test invocation rejected because Bats was unavailable.',
    'Bats is discussed, installed, checked for availability, edited out of documentation, or mentioned by a separate non-Bats test. A proposed command alone is not an attempt.'),
  bats_completed_passing: noul('a completed passing Bats run for the selected tests',
    'Bats output or a trustworthy run summary confirms all selected tests completed and passed.',
    'Only initial TAP successes are present, a later timeout or failure interrupts testing, the exit status belongs to a pipeline, or no run outcome was recorded.'),
  test_case_failed: noul('an executed Bats case marked failed',
    'A Bats test that started is marked failed, whether by test setup, target launch, or an assertion.',
    'There is no failed Bats case: the entire command could not start, timed out without that result, or merely quotes output from a different source.'),
  assertion_mismatch: noul('a behavioral assertion that evaluated the target and found a mismatch',
    'The test reached the expected-versus-actual behavioral check, which then failed.',
    'A case is marked failed because setup or target launch failed before the check, or the record gives only a failed case marker without an observed mismatch.'),
  run_interrupted: noul('a started test or discovery run interrupted before completion',
    'A tool deadline, cancellation, or host failure stopped discovery or a started suite without a complete test outcome.',
    'A test completed and reported an assertion failure, or the record merely lacks an outcome without a recorded interruption.'),
  missing_dependency: noul('a missing test prerequisite',
    'The runner or another required executable could not be found.',
    'The runner starts and encounters a failure later.'),
  runner_overhead: noul('a cost from the test runner itself',
    'An isolated timing, trace, or comparison locates overhead in runner discovery, runner setup, or per-test isolation.',
    'The full suite is slow, but the record does not isolate runner overhead from host startup cost or operations the tested scripts invoke.'),
  discovery_delay: noul('a delay during Bats discovery or filtering before the selected tests ran',
    'An observed discovery, filter, or count attempt stalled before meaningful test execution.',
    'Only a full-suite delay or interruption is documented; the phase is not located before test execution.'),
  host_resource_failure: noul('exhaustion of host process resources',
    'The host fails to create a child process due to temporary resource unavailability.',
    'The runner exits on a failed assertion or times out without evidence of a host process resource error.'),
  target_launch_denied: noul('a target or its interpreter rejected at launch',
    'The test diagnostic explicitly reports permission denied, a bad interpreter, or status 126 while invoking its target.',
    'The host cannot fork due to resource exhaustion, or cannot locate the Bats executable. Neither is a target permission or interpreter error.'),
  execution_context_mismatch: noul('a mismatch between the test launch environment and the environment the test expects',
    'The evidence identifies an intended shell, directory, or interactive context and a different actual context that changes the test result.',
    'An executable is missing from PATH or fails without evidence that the actual launch context differs from the intended one.'),
  expensive_integration: noul('avoidable repetition of real integration operations',
    'Distinct cases repeatedly open native processes or perform real setup that can be shared or consolidated.',
    'The runner is slow before the tested scripts start performing real operations.'),
  misplaced_checks: noul('platform or machine-state checks in an ordinary product test run',
    'The record identifies a particular upstream platform or machine-setting check that ran in the ordinary product suite, such as an assertion about the configured default distro.',
    'The record only says the code is Windows/WSL-related, that a runner was missing, or that a test verifies product behavior across a real platform boundary.'),
  weak_assertion: noul('an assertion that cannot detect a failure it claims to check',
    'An existing test claims to verify a property but discards or masks evidence needed to detect a violation.',
    'The behavior has no relevant test to begin with.'),
  fixture_target_mismatch: noul('a test fixture or mutation probe wired to the wrong target',
    'A supposed test of a substituted script or fake dependency actually ran the unmodified script or real dependency.',
    'The expected target ran but an assertion was weak or the suite never attempted the scenario.'),
  missing_coverage: noul('a product failure that was missed because the relevant scenario was not covered',
    'A suite passed while a product defect in an untested scenario was reproduced separately.',
    'A test did try the failing scenario but its assertion was too weak, or no product failure was demonstrated.'),
  agent_execution_choice: noul('a particular coding-agent command choice that contributed to the test trouble',
    'The trace documents an agent launch choice, such as the wrong working directory or competing process launches, and links that choice to the observed failure.',
    'An agent investigated or reported the failure. The agent was present, but the record does not connect a particular command choice to it.'),
  agent_tool_defect: noul('an agent tool malfunction despite a correctly specified test invocation',
    'The coding-agent tool lost a specified working directory, mishandled execution state, or misreported a command that was invoked correctly.',
    'The agent chose the wrong environment, or the tool correctly reported a child-process failure or expiry of a configured deadline.'),
  model_comparison: noul('a controlled comparison showing a coding model version changed the result',
    'Two coding models handled the same task under comparable harness and environment conditions with a difference traced to the model.',
    'The record contains a single model, observations about tooling, or a before/after comparison that also changed the suite or environment.'),
};

export function prepare(cases) {
  if (!Array.isArray(cases) || cases.length === 0) throw new Error('Expected a nonempty JSON array of cases');
  const seen = new Set();
  const nonempty = value => typeof value === 'string' && value.trim() !== '';
  return cases.map(item => {
    if (!nonempty(item?.id) || !nonempty(item.source) || !Array.isArray(item.observations)
        || item.observations.length === 0 || !item.observations.every(nonempty)) {
      throw new Error('Each case needs an id, a local source, and a nonempty array of observation strings');
    }
    if (seen.has(item.id)) throw new Error(`Duplicate case id: ${item.id}`);
    seen.add(item.id);
    return {
      id: item.id,
      source: item.source,
      request: { model, state: { observations: item.observations }, questions },
    };
  });
}

export async function classify(item, apiKey, send = fetch) {
  const response = await send(endpoint, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${apiKey}` },
    body: JSON.stringify(item.request),
    redirect: 'error',
    signal: AbortSignal.timeout(30_000),
  });
  if (!response.ok) throw new Error(`TypeSafe returned HTTP ${response.status}`);

  const result = await response.json();
  if (typeof result?.model !== 'string' || !result.model) throw new Error('Missing TypeSafe response model');
  const assessments = Object.fromEntries(Object.keys(questions).map(label => {
    const answer = result.answers?.[label];
    const probability = answer?.noul;
    if (answer?.type !== 'noul' || !Number.isFinite(probability) || probability < 0 || probability > 1) {
      throw new Error(`Invalid or missing Noul for ${label}`);
    }
    const evidence = probability > 0.7 ? 'supported' : probability < 0.3 ? 'not_supported' : 'uncertain';
    return [label, { evidence, probability }];
  }));
  return { id: item.id, source: item.source, model: result.model, usage: result.usage, assessments };
}

async function main([file, mode, ...extra]) {
  if (!file || extra.length || (mode !== undefined && mode !== '--live')) {
    throw new Error('Usage: node scripts/bats-retro/classify.mjs CASES.json [--live]');
  }
  const cases = prepare(JSON.parse(await readFile(file, 'utf8')));
  if (mode === undefined) {
    // Preview the actual JSON bodies (one per case in input order), not the local metadata.
    for (const { request } of cases) console.log(JSON.stringify(request));
    return;
  }
  const apiKey = process.env.TYPESAFE_API_KEY;
  if (!apiKey) throw new Error('Set TYPESAFE_API_KEY before requesting live classification');
  const classified = [];
  for (const item of cases) {
    try {
      classified.push(await classify(item, apiKey));
    } catch (error) {
      throw new Error(`${item.id}: ${error.message}; batch incomplete, no results published`);
    }
  }
  console.log(classified.map(record => JSON.stringify(record)).join('\n'));
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main(process.argv.slice(2)).catch(error => {
    console.error(error.message);
    process.exitCode = 1;
  });
}
