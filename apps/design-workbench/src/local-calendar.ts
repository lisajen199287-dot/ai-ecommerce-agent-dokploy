import type { Version } from './local-api';
export type RecurrenceRule = { frequency:'daily'|'weekly'|'monthly'|'yearly';interval:number;count?:number;until_date?:string;weekdays?:number[];month_weekday?:{weekday:number;ordinal:number};invalid_date:'skip'|'clamp';gap:'skip'|'shift_forward'|'error';fold:'earlier'|'later';exclude_dates:string[] };
export type RecurrenceDraft = { frequency:'once'|RecurrenceRule['frequency'];interval:string;termination:'count'|'until';count:string;until:string;weekdays:number[];pattern:'day'|'weekday';weekday:string;ordinal:string;invalid_date:RecurrenceRule['invalid_date'];gap:RecurrenceRule['gap'];fold:RecurrenceRule['fold'];excluded:string };
export const emptyRecurrence = ():RecurrenceDraft=>({frequency:'once',interval:'1',termination:'count',count:'12',until:'',weekdays:[],pattern:'day',weekday:'0',ordinal:'1',invalid_date:'skip',gap:'error',fold:'earlier',excluded:''});
export type CalendarEvent = { version: Version; origin:'built_in'|'custom'; name:string; start:string; end:string; time_zone:string; market:string; recurrence?:RecurrenceRule;occurrence_set_version?:Version };
export type CalendarEntry = { event_id:string; event:CalendarEvent; enabled:boolean; known_at:string; created_at:string; source:{ kind:string; label:string; note:string; url:string|null; parent_event_version?:Version; original_source?:{url?:string;label?:string} } };
export type EventCalendar = { version:Version; sequence?:number; created_at:string; entries:CalendarEntry[]; evaluation_only:boolean; parent_version:Version|null; gaps:string[] };
export type CalendarSummary = { version:Version; sequence?:number; created_at:string; event_count:number; enabled_count:number };
export type EventFields = Pick<CalendarEvent,'name'|'start'|'end'|'time_zone'|'market'>;
export type EventDraft = EventFields & { id:string; expected_version:Version|null; copied_from:Version|null; repetition:RecurrenceDraft; baseline:string };
export const calendarFields = { name:'事件名称',start:'开始（含偏移）',end:'结束（不包含）',time_zone:'IANA 时区',market:'经营市场' };
export function eventPayload(draft:EventDraft) { return { name:draft.name.trim(),start:draft.start,end:draft.end,time_zone:draft.time_zone,market:draft.market,expected_version:draft.expected_version,recurrence:recurrencePayload(draft.repetition) }; }
export const draftFingerprint = (draft:EventDraft) => JSON.stringify([draft.id,...Object.keys(calendarFields).map(k=>draft[k as keyof EventFields]),draft.expected_version,draft.copied_from,draft.repetition]);
export function emptyEventDraft(id:string):EventDraft {
  const draft:EventDraft={id,name:'',start:'2026-11-01T00:00:00+08:00',end:'2026-11-02T00:00:00+08:00',time_zone:'Asia/Shanghai',market:'LOCAL-TEST',expected_version:null,copied_from:null,repetition:emptyRecurrence(),baseline:''};draft.baseline=draftFingerprint(draft);return draft;
}
export function draftFromEvent(entry:Pick<CalendarEntry,'event_id'|'event'>,copyId?:string):EventDraft {
  const {name,start,end,time_zone,market}=entry.event;
  const draft:EventDraft={id:copyId||entry.event_id,name:copyId?name+' / 自定义':name,start,end,time_zone,market,expected_version:copyId?null:entry.event.version,copied_from:copyId?entry.event.version:null,repetition:recurrenceDraft(entry.event.recurrence),baseline:''};
  if(!copyId)draft.baseline=draftFingerprint(draft);return draft;
}
export const eventDraftDirty = (draft:EventDraft) => draft.baseline!==draftFingerprint(draft);
export const newerCalendar = (previous:EventCalendar|null,next:EventCalendar) => previous&&(previous.sequence??1)>(next.sequence??1)?previous:next;
export function restoreEventDraft(value:unknown,fallbackId:string):EventDraft {
  const fresh=emptyEventDraft(fallbackId);if(!value||typeof value!=='object')return fresh;
  const draft=value as EventDraft;
  if(!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(draft.id)||typeof draft.baseline!=='string'||draft.baseline.length>8000||Object.keys(calendarFields).some(k=>typeof draft[k as keyof EventFields]!=='string'||draft[k as keyof EventFields].length>(k==='name'?400:300)))return fresh;
  const ref=(v:Version|null)=>v===null||v&&typeof v.id==='string'&&Number.isSafeInteger(v.revision)&&v.revision>0&&/^[0-9a-f]{64}$/.test(v.sha256);
  if(!ref(draft.expected_version)||!ref(draft.copied_from))return fresh;
  const {id,name,start,end,time_zone,market,expected_version,copied_from,baseline}=draft;const repetition=restoreRecurrence(draft.repetition);if(!repetition)return fresh;return {id,name,start,end,time_zone,market,expected_version,copied_from,repetition,baseline};
}
export function validateEventDraft(draft:EventDraft) {
  const errors:Partial<Record<keyof EventFields|'recurrence',string>>={};
  if(!draft.name.trim()||[...draft.name].length>200)errors.name='请填写1至200字的名称。';
  for(const key of ['start','end'] as const)if(!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})$/.test(draft[key])||!Number.isFinite(Date.parse(draft[key])))errors[key]='请填写包含秒和UTC偏移的有效时间。';
  if(!draft.time_zone.trim())errors.time_zone='请选择或填写明确的IANA时区。';
  if(!/^[A-Za-z0-9_-]{2,80}$/.test(draft.market))errors.market='市场标识为2至80位字母、数字、下划线或连字符。';
  try{recurrencePayload(draft.repetition);}catch(e){errors.recurrence=(e as Error).message;}
  return errors;
}
export const dispositionNames:Record<string,string>={disabled:'已停用',market_mismatch:'市场不匹配',known_after_cutoff:'截点后才录入',outside_model_window:'在建模窗口之外',eligible:'符合时间和市场条件'};

export function recurrenceDraft(rule?:RecurrenceRule):RecurrenceDraft {
  if(!rule)return emptyRecurrence();return {...emptyRecurrence(),frequency:rule.frequency,interval:String(rule.interval),termination:rule.count===undefined?'until':'count',count:String(rule.count??12),until:rule.until_date??'',weekdays:rule.weekdays??[],pattern:rule.month_weekday?'weekday':'day',weekday:String(rule.month_weekday?.weekday??0),ordinal:String(rule.month_weekday?.ordinal??1),invalid_date:rule.invalid_date,gap:rule.gap,fold:rule.fold,excluded:rule.exclude_dates.join(', ')};
}
export function restoreRecurrence(value:unknown):RecurrenceDraft|null {
  if(value===undefined)return emptyRecurrence();if(!value||typeof value!=='object')return null;
  const d=value as RecurrenceDraft;
  if(!['once','daily','weekly','monthly','yearly'].includes(d.frequency)||!['count','until'].includes(d.termination)||!['day','weekday'].includes(d.pattern)||!['skip','clamp'].includes(d.invalid_date)||!['skip','shift_forward','error'].includes(d.gap)||!['earlier','later'].includes(d.fold)||!Array.isArray(d.weekdays)||d.weekdays.length>7||d.weekdays.some(n=>!Number.isInteger(n)||n<0||n>6)||new Set(d.weekdays).size!==d.weekdays.length)return null;
  if(['interval','count','until','weekday','ordinal','excluded'].some(k=>typeof d[k as keyof RecurrenceDraft]!=='string'||String(d[k as keyof RecurrenceDraft]).length>3000))return null;
  return {frequency:d.frequency,interval:d.interval,termination:d.termination,count:d.count,until:d.until,weekdays:[...d.weekdays],pattern:d.pattern,weekday:d.weekday,ordinal:d.ordinal,invalid_date:d.invalid_date,gap:d.gap,fold:d.fold,excluded:d.excluded};
}
export function recurrencePayload(d:RecurrenceDraft):RecurrenceRule|null {
  if(d.frequency==='once')return null;
  const integer=(v:string,max:number)=>/^\d+$/.test(v)&&Number(v)>=1&&Number(v)<=max;
  if(!integer(d.interval,366))throw new Error('重复间隔须为1至366的整数。');
  const validDate=(v:string)=>/^\d{4}-\d{2}-\d{2}$/.test(v)&&Number.isFinite(Date.parse(v+'T00:00:00Z'))&&new Date(v+'T00:00:00Z').toISOString().slice(0,10)===v;
  if(d.termination==='count'&&!integer(d.count,1000))throw new Error('重复次数须为1至1000的整数，含首次及排除日期。');
  if(d.termination==='until'&&!validDate(d.until))throw new Error('请填写有效的重复结束日期。');
  const excluded=d.excluded.split(/[,，\s]+/).filter(Boolean);
  if(excluded.length>200||excluded.some(v=>!validDate(v))||new Set(excluded).size!==excluded.length)throw new Error('排除日期须为不重复的有效日期，最多200个。');
  const rule:RecurrenceRule={frequency:d.frequency,interval:Number(d.interval),invalid_date:d.invalid_date,gap:d.gap,fold:d.fold,exclude_dates:excluded};
  if(d.termination==='count')rule.count=Number(d.count);else rule.until_date=d.until;
  if(d.frequency==='weekly'&&d.weekdays.length)rule.weekdays=[...d.weekdays].sort();
  if(['monthly','yearly'].includes(d.frequency)&&d.pattern==='weekday'){
    if(!/^[0-6]$/.test(d.weekday)||!['-1','1','2','3','4','5'].includes(d.ordinal)||d.invalid_date!=='skip')throw new Error('按星期重复须选择有效星期、顺序及缺失日期跳过。');
    rule.month_weekday={weekday:Number(d.weekday),ordinal:Number(d.ordinal)};
  }
  return rule;
}
