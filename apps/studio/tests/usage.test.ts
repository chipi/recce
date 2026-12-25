import { test } from 'node:test';
import assert from 'node:assert/strict';
import { byMember, durationWords, monthStart, monthWords, saysWaiting, standingLines, sumsWords, type UsageRow } from '../src/lib/usage.ts';

const row = (member: string, month: string, stage: string, wall_s: number): UsageRow => ({
  member_id: member === 'owner' ? 'owner' : `mbr-${member}`,
  member,
  month,
  stage,
  wall_s,
  attempts: 1,
  jobs: 1,
  input_bytes: 0,
  output_bytes: 0
});

test("a member's months add their stages, newest first, and the bars compare across members", () => {
  const found = byMember([
    row('ana', '2026-11', 'mesh/tsdf', 600),
    row('ana', '2026-12', 'mesh/tsdf', 100),
    row('ana', '2026-12', 'splat/brush', 3500),
    row('owner', '2026-12', 'mesh/tsdf', 1800)
  ]);
  assert.deepEqual(found.map((m) => [m.name, m.wall_s]), [['ana', 4200], ['Owner', 1800]]);
  const [december, november] = found[0].months;
  assert.deepEqual([december.month, december.wall_s, december.share], ['2026-12', 3600, 1]);
  assert.deepEqual(december.stages.map((s) => s.stage), ['splat/brush', 'mesh/tsdf']);
  assert.equal(november.share, 600 / 3600);
  assert.equal(found[1].months[0].share, 0.5);
  assert.deepEqual(byMember([]), []);
});

test('time and totals in few words', () => {
  assert.deepEqual([12, 90, 3600, 9000].map(durationWords), ['12 s', '2 min', '1.0 h', '2.5 h']);
  assert.equal(sumsWords({ attempts: 2, jobs: 1, wall_s: 5400, input_bytes: 2_500_000_000, output_bytes: 0 }), '1.5 h · 1 job · 2.5 GB in · 0 B out');
  assert.equal(monthWords('2026-12'), 'December 2026');
  assert.equal(monthStart(new Date('2026-12-31T23:30:00Z')), '2026-12-01');
});

test("the server's waiting words are told from a task's history and shown once each", () => {
  for (const reason of ["waiting: the owner's hours until 18:00", 'waiting: your limit of 1 running job', '2 tasks of other members ahead on x3', '1 task of other members ahead on x3; attempt 2; before: mac stopped answering'])
    assert.equal(saysWaiting(reason), true, reason);
  assert.equal(saysWaiting('attempt 2; before: mac stopped answering'), false);
  assert.equal(saysWaiting(undefined), false);
  const task = { job_id: 'j', stage: 's', waiting_s: 1, need_gb: 1, can_run: [] };
  const queue = [{ ...task, reason: "waiting: the owner's hours until 18:00" }, { ...task, reason: "waiting: the owner's hours until 18:00" }, { ...task, standing: '2 tasks of other members ahead on x3' }, task];
  assert.deepEqual(standingLines(queue), ["waiting: the owner's hours until 18:00", '2 tasks of other members ahead on x3']);
});
