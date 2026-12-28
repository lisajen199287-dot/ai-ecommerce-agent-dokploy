"""Durable profile plans: immutable controls, serialized occurrences and fenced work."""
import copy
import json
import time
from datetime import datetime, timezone

from .profile_schedule import next_slot, latest_due, skipped_slots
from .store import Failure, encode, problem, uid


def parse(value):
    return datetime.fromisoformat(value).astimezone(timezone.utc)


class ProfilePlans:
    def __init__(self, profiles):
        self.profiles = profiles
        self.store = profiles.store

    def read(self, db, workspace, identifier):
        row = db.execute('SELECT body FROM profile_plans WHERE workspace=? AND id=?', (workspace, identifier)).fetchone()
        if not row:
            raise Failure(404, '画像计划不可访问。', 'not_found')
        return json.loads(row['body'])

    def save(self, db, plan):
        plan['state_revision'] += 1
        db.execute('UPDATE profile_plans SET actor=?,body=? WHERE id=?', (plan['actor'], encode(plan), plan['id']))

    def control(self, db, plan, actor, action):
        value = self.store.put(db, plan['workspace_id'], 'profile_plan_definition', dict(
            plan_id=plan['id'], generation=plan['generation'], actor=actor, action=action,
            enabled=plan['enabled'], payload=plan['payload'], at=self.profiles.clock().isoformat(),
            previous_version=plan.get('control_version')))
        plan['control_version'] = value['version']
        self.store.audit(db, actor, plan['workspace_id'], 'profile.plan.' + action, value['version']['id'])

    def enqueue(self, db, plan, slot, refs, *, bootstrap=False, attempt=0, retry_of=None, skipped=0, superseded=None):
        job = self.store.new_job(db, plan['actor'], plan['workspace_id'], 'refreshProfiles', plan['payload'], refs, retry_of)
        occurrence = dict(job_id=job['id'], plan_id=plan['id'], generation=plan['generation'],
            control_version=plan['control_version'], slot=slot.isoformat(), attempt=attempt,
            bootstrap=bootstrap, skipped_slots=skipped, superseded_job_id=superseded)
        db.execute('INSERT INTO profile_occurrences VALUES(?,?,?,?,?,?)',
            (job['id'], plan['id'], plan['generation'], occurrence['slot'], attempt, encode(occurrence)))
        plan.update(active_job_id=job['id'], last_job_id=job['id'], status='running', last_error=None)
        return job

    def create(self, db, actor, workspace, payload, refs):
        count = db.execute('SELECT count(*) FROM profile_plans WHERE workspace=?', (workspace,)).fetchone()[0]
        if count >= 20:
            raise Failure(422, '每个本地经营空间最多20个持久画像计划。')
        clock = self.profiles.clock()
        due = next_slot(clock, payload['schedule'])
        plan = dict(id=uid(), workspace_id=workspace, actor=actor, generation=1, state_revision=1,
            enabled=True, status='running', payload=copy.deepcopy(payload), created_at=clock.isoformat(),
            next_due_at=due.isoformat(), active_job_id=None, last_job_id=None,
            last_success_job_id=None, latest_profile=None, last_error=None, last_checked_at=clock.isoformat())
        self.control(db, plan, actor, 'create')
        job = self.enqueue(db, plan, clock, refs, bootstrap=True)
        db.execute('INSERT INTO profile_plans VALUES(?,?,?,?)', (plan['id'], workspace, actor, encode(plan)))
        return job

    def assert_current(self, db, workspace, job_id, occurrence):
        plan = self.read(db, workspace, occurrence['plan_id'])
        if not (plan['enabled'] and plan['generation'] == occurrence['generation']
                and plan['control_version'] == occurrence['control_version'] and plan['active_job_id'] == job_id):
            raise Failure(409, '画像计划已暂停、修订或推进，旧任务不能发布结果。', 'version_conflict')

    def attention(self, db, plan, error):
        receipt = self.store.put(db, plan['workspace_id'], 'profile_plan_problem', dict(
            plan_id=plan['id'], generation=plan['generation'], at=self.profiles.clock().isoformat(),
            control_version=plan['control_version'], problem=problem(error)))
        plan.update(status='needs_attention', last_error=receipt)

    def fence(self, db, plan, reason):
        identifier = plan['active_job_id']
        if not identifier:
            return
        _, job = self.store.job(db, plan['workspace_id'], identifier)
        if job['state'] in ['queued', 'running']:
            job.update(state='cancelled', cancel_requested=True, finished_at=self.profiles.clock().isoformat(),
                revision=job['revision'] + 1, problems=[problem(Failure(409, reason, 'version_conflict'))])
            db.execute('UPDATE jobs SET body=?,epoch=epoch+1,lease=0 WHERE id=?', (encode(job), identifier))
            self.store.audit(db, plan['actor'], plan['workspace_id'], 'profile.plan.fence', identifier)
        plan['active_job_id'] = None

    def action(self, db, actor, workspace, identifier, action, payload):
        allowed = {'expected_version', 'input'} if action == 'revise' else {'expected_version'}
        if set(payload) != allowed:
            raise Failure(422, '计划操作需要当前控制版本；修改还需要完整的新输入。')
        self.profiles.contracts.definition('common.schema.json', 'VersionRef', payload['expected_version'])
        plan = self.read(db, workspace, identifier)
        if plan['control_version'] != payload['expected_version']:
            raise Failure(409, '计划控制版本已改变，请刷新后核对。', 'version_conflict')
        if action not in ['pause', 'resume', 'revise']:
            raise Failure(422, '画像计划操作无效。')
        if action == 'pause' and not plan['enabled'] or action == 'resume' and plan['enabled']:
            raise Failure(409, '计划状态已改变，请刷新后核对。', 'version_conflict')
        if action == 'revise':
            revised = payload['input']
            self.profiles.contracts.input('refreshProfiles', revised)
            self.profiles.prepare(db, workspace, revised,actor)
            if revised['schedule']['frequency'] == 'manual':
                raise Failure(422, '持久计划需要定时频率；手动生成请单独提交。')
            plan['payload'] = copy.deepcopy(revised)
        clock = self.profiles.clock()
        enabled = action == 'resume' or action == 'revise' and plan['enabled']
        due = next_slot(clock, plan['payload']['schedule']) if enabled else None
        self.fence(db, plan, '计划已' + ('暂停' if action == 'pause' else '修改') + '，原任务保留历史。')
        plan.update(generation=plan['generation'] + 1, enabled=enabled, actor=actor,
            status='waiting' if enabled else 'paused', next_due_at=due.isoformat() if due else None,
            last_error=None, last_checked_at=clock.isoformat())
        self.control(db, plan, actor, action)
        self.save(db, plan)
        return plan

    def finished(self, db, job, state, occurrence):
        plan = self.read(db, job['workspace_id'], occurrence['plan_id'])
        if plan['generation'] != occurrence['generation'] or plan['active_job_id'] != job['id']:
            return
        plan['active_job_id'] = None
        if state == 'succeeded':
            plan.update(last_success_job_id=job['id'], latest_profile=job['output_version'], status='waiting', last_error=None)
            try:
                plan['next_due_at'] = next_slot(parse(occurrence['slot']), plan['payload']['schedule']).isoformat()
            except Failure as error:
                self.attention(db, plan, error)
        else:
            self.attention(db, plan, Failure(409, '画像运行' + ('已取消' if state == 'cancelled' else '失败') + '；需核对后重试或修改计划。', 'version_conflict'))
        self.save(db, plan)

    def retry(self, db, actor, workspace, job, payload, refs, occurrence):
        plan = self.read(db, workspace, occurrence['plan_id'])
        if not (plan['enabled'] and plan['generation'] == occurrence['generation']
                and plan['control_version'] == occurrence['control_version'] and plan['status'] == 'needs_attention'
                and plan['last_job_id'] == job['id'] and plan['active_job_id'] is None):
            raise Failure(409, '计划已暂停、修订或有后续运行，不能重试旧时点。', 'version_conflict')
        self.store.authorize(db, plan['actor'], workspace)
        result = self.enqueue(db, plan, parse(occurrence['slot']), refs, bootstrap=occurrence['bootstrap'],
            attempt=occurrence['attempt'] + 1, retry_of=job['id'], skipped=occurrence['skipped_slots'])
        self.save(db, plan)
        return result

    def tick(self):
        enqueued = 0
        clock = self.profiles.clock().astimezone(timezone.utc)
        with self.store.transaction() as db:
            rows = db.execute('SELECT body FROM profile_plans ORDER BY id').fetchall()
            for row in rows:
                plan = json.loads(row['body'])
                if not plan['enabled'] or plan['status'] == 'needs_attention' or clock < parse(plan['last_checked_at']):
                    continue
                if plan['next_due_at'] is None or parse(plan['next_due_at']) > clock:
                    continue
                try:
                    self.store.authorize(db, plan['actor'], plan['workspace_id'])
                    lower = parse(plan['next_due_at'])
                    superseded = None
                    if plan['active_job_id']:
                        active_row, active = self.store.job(db, plan['workspace_id'], plan['active_job_id'])
                        if active['state'] in ['queued', 'running'] and active_row['lease'] > time.time():
                            continue
                        if active['state'] not in ['queued', 'running']:
                            raise Failure(409, '计划运行指针与任务终态不同，请核对。', 'version_conflict')
                        occurrence = json.loads(db.execute('SELECT body FROM profile_occurrences WHERE job=?', (active['id'],)).fetchone()[0])
                        if not occurrence['bootstrap']:
                            lower = parse(occurrence['slot'])
                    latest = latest_due(clock, plan['payload']['schedule'], lower)
                    if latest is None:
                        continue
                    if plan['active_job_id'] and not occurrence['bootstrap'] and latest <= parse(occurrence['slot']):
                        continue
                    skipped = skipped_slots(lower, latest, plan['payload']['schedule'])
                    refs = self.profiles.prepare(db, plan['workspace_id'], plan['payload'],plan['actor'])
                    if plan['active_job_id']:
                        superseded = plan['active_job_id']
                        self.fence(db, plan, '运行租约已失效且已有更新计划时点，合并到最近时点。')
                    self.enqueue(db, plan, latest, refs, skipped=skipped, superseded=superseded)
                    enqueued += 1
                except Failure as error:
                    self.fence(db, plan, '计划授权或资料校验失败，旧运行已停止。')
                    self.attention(db, plan, error)
                plan['last_checked_at'] = clock.isoformat()
                self.save(db, plan)
        return enqueued
