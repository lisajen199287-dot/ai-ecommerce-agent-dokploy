import {test} from 'node:test';
import assert from 'node:assert/strict';
import {emptyEventDraft,draftFromEvent,eventDraftDirty,eventPayload,newerCalendar,restoreEventDraft,validateEventDraft,recurrencePayload,type CalendarEntry,type EventCalendar} from '../src/local-calendar.ts';
const id='11111111-1111-4111-8111-111111111111';
const entry={event_id:id,event:{version:{id,revision:1,sha256:'a'.repeat(64)},origin:'built_in',name:'Public calendar event',start:'2026-11-01T00:00:00+08:00',end:'2026-11-02T00:00:00+08:00',time_zone:'Asia/Shanghai',market:'US'}} as CalendarEntry;
test('editing preserves current event version while copy creates a distinct custom draft with lineage',()=>{
  const edited=draftFromEvent(entry),copied=draftFromEvent(entry,'22222222-2222-4222-8222-222222222222');
  assert.equal(eventDraftDirty(edited),false);assert.deepEqual(edited.expected_version,entry.event.version);
  assert.equal(copied.expected_version,null);assert.deepEqual(copied.copied_from,entry.event.version);assert.equal(eventDraftDirty(copied),true);assert.notEqual(copied.id,entry.event_id);
});
test('unsaved changes are detected without auto-adopting a different calendar',()=>{
  const draft=emptyEventDraft(id);assert.equal(eventDraftDirty(draft),false);draft.name='Fictional event';assert.equal(eventDraftDirty(draft),true);
  assert.equal(eventPayload(draft).name,'Fictional event');assert.equal('known_at' in eventPayload(draft),false);
});
test('restoring a draft retains input and expected version without restoring confirmation',()=>{
  const draft=draftFromEvent(entry);draft.name='Unsent edit';const restored=restoreEventDraft(JSON.parse(JSON.stringify(draft)),id);
  assert.equal(restored.name,'Unsent edit');assert.equal(eventDraftDirty(restored),true);assert.deepEqual(restored.expected_version,entry.event.version);assert.equal('confirmed' in restored,false);
});
test('bad browser draft values fall back to an empty scoped draft',()=>{
  const draft=draftFromEvent(entry);const restored=restoreEventDraft({...draft,expected_version:{id,revision:1,sha256:'bad'}},id);assert.equal(restored.expected_version,null);assert.equal(restored.name,'');
  assert.equal(restoreEventDraft({id},id).name,'');
  assert.equal('confirmed' in restoreEventDraft({...draft,confirmed:true},id),false);
});
test('an older response cannot replace a known newer immutable calendar head',()=>{
  const newer={sequence:4,version:{id:'new'}} as EventCalendar,older={sequence:3,version:{id:'old'}} as EventCalendar;
  assert.equal(newerCalendar(newer,older),newer);assert.equal(newerCalendar(null,older),older);
});
test('preflight checks require named event, offset timestamps and an explicit market',()=>{
  const draft=emptyEventDraft(id);assert.ok(validateEventDraft(draft).name);draft.name='Event';assert.deepEqual(validateEventDraft(draft),{});
  draft.start='2026-11-01T00:00:00';draft.market='unknown market';assert.ok(validateEventDraft(draft).start);assert.ok(validateEventDraft(draft).market);
});
test('the 200-character contract counts Unicode code points without dropping emoji drafts',()=>{
  const draft=emptyEventDraft(id);draft.name='🎁'.repeat(200);assert.equal(validateEventDraft(draft).name,undefined);assert.equal(restoreEventDraft(draft,id).name,draft.name);
  draft.name+='a';assert.ok(validateEventDraft(draft).name);
});
test('invalid recurring inputs remain restorable and dirty without being parsed during fingerprinting',()=>{
  const draft=draftFromEvent(entry);draft.repetition={...draft.repetition,frequency:'monthly',count:'bad',excluded:'2027-02-30'};
  assert.equal(eventDraftDirty(draft),true);assert.equal(restoreEventDraft(draft,id).repetition.count,'bad');assert.ok(validateEventDraft(draft).recurrence);
  assert.throws(()=>eventPayload(draft),/次数/);
});
test('switching an existing recurrence to once submits explicit null and old drafts safely migrate',()=>{
  const draft=draftFromEvent({...entry,event:{...entry.event,recurrence:{frequency:'yearly',interval:1,count:3,invalid_date:'skip',gap:'error',fold:'earlier',exclude_dates:['2027-11-25']}}});
  assert.equal(draft.repetition.frequency,'yearly');assert.equal(eventDraftDirty(draft),false);assert.deepEqual(eventPayload(draft).recurrence?.exclude_dates,['2027-11-25']);
  draft.repetition.frequency='once';assert.equal(eventPayload(draft).recurrence,null);assert.equal(eventDraftDirty(draft),true);
  const {repetition,...old}=draft;assert.equal(restoreEventDraft(old,id).repetition.frequency,'once');
});
test('weekly weekdays and inclusive-until rules serialize without mutually exclusive fields',()=>{
  const d=emptyEventDraft(id).repetition;Object.assign(d,{frequency:'weekly',weekdays:[2,0],termination:'until',until:'2027-11-25'});
  const rule=recurrencePayload(d);assert.deepEqual(rule?.weekdays,[0,2]);assert.equal(rule?.until_date,'2027-11-25');assert.equal(rule?.count,undefined);
  d.excluded='2027-02-30';assert.throws(()=>recurrencePayload(d),/排除日期/);
  d.excluded='2027-02-01, 2027-02-01';assert.throws(()=>recurrencePayload(d),/排除日期/);
});
