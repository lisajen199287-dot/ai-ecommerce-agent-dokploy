"""Cutoff-safe observed activity and declared churn tiers; no contact or probability."""
from .store import Failure,encode
from .repurchase_orders import time_number,identity,boolean

FIELDS=['namespace','event_id','consumer_id','occurred_at','recorded_at','kind','confirmed','analysis_consent','marketing_consent']

def mapped_rows(dataset,fields,expected,kind):
 available={f['id'] for f in dataset['snapshot']['fields']}
 if set(fields)!=set(expected) or len(set(fields.values()))!=len(fields) or not set(fields.values())<=available:raise Failure(422,'来源字段映射须完整、唯一且属于所选固定数据。')
 if dataset['snapshot'].get('base_kind')!=kind or dataset['snapshot'].get('created_for')!='analytics' or dataset['snapshot'].get('state') not in ['ready','partial']:raise Failure(422,'请选择可用于分析的原固定来源。')
 if len(dataset['records'])>500:raise Failure(413,'一次最多500条完整来源记录，未截取前缀。')
 result=[]
 for row in dataset['records']:
  cells={v['field_id']:v['cell'] for v in row['cells']};values={k:cells.get(v,{}).get('value') if cells.get(v,{}).get('state')=='known' else None for k,v in fields.items()};result.append(dict(record_id=row['record_id'],values=values))
 return result

def observations(dataset,policy,scope):
 start,end=time_number(scope['start']),time_number(scope['end']);groups={};excluded=[];duplicates=[];uncertain=set();all_uncertain=False
 def exclude(rows,reason,unknown=False):
  nonlocal all_uncertain
  people={r['values']['consumer_id'] for r in rows if identity(r['values'].get('consumer_id'))}
  if unknown:
   uncertain.update(people)
   if any(not identity(r['values'].get('consumer_id')) for r in rows):all_uncertain=True
  excluded.append(dict(record_ids=[r['record_id'] for r in rows],consumer_ids=sorted(people),reason=reason,uncertain=unknown))
 for row in mapped_rows(dataset,policy['behavior_fields'],FIELDS,'behavior'):
  v=row['values']
  try:occurred=time_number(v['occurred_at'])
  except (ValueError,TypeError):occurred=None
  try:recorded=time_number(v['recorded_at'])
  except (ValueError,TypeError):recorded=None
  # Known future/late observations cannot poison earlier features through an ID
  # conflict, permission flag or unknown person. Current DB authority is guarded
  # separately; this filters historical feature availability only.
  if occurred is not None and occurred>=end or recorded is not None and recorded>=end:exclude([row],'截点后发生或截点后才记录，未回填当前识别。');continue
  if occurred is not None and occurred<start:exclude([row],'行为发生于固定观察窗口之前，未借用外窗事实。');continue
  if identity(v['namespace']) and v['namespace']!=policy['behavior_namespace']:exclude([row],'属于其他声明经营实例，未跨实例拼接。');continue
  if not identity(v['namespace']) or not identity(v['event_id']):exclude([row],'行为实例或事件身份未知。',True);continue
  if occurred is None or recorded is None or recorded<occurred:exclude([row],'行为发生/记录时间未知或先后无效。',True);continue
  groups.setdefault(v['event_id'],[]).append(row)
 events=[]
 for identifier,rows in groups.items():
  if len({encode(r['values']) for r in rows})!=1:exclude(rows,'同一事件ID在截点前存在冲突，整组隔离。',True);continue
  row=rows[0];v=row['values']
  for extra in rows[1:]:duplicates.append(dict(event_id=identifier,kept_record_id=row['record_id'],duplicate_record_id=extra['record_id']))
  if not identity(v['consumer_id']) or boolean(v['analysis_consent']) is not True:exclude(rows,'消费者身份或分析许可未知/不足。',True);continue
  if not identity(v['kind']) or boolean(v['confirmed']) is None:exclude(rows,'行为类型或确认状态未知。',True);continue
  if v['kind'] not in policy['activity_kinds'] or boolean(v['confirmed']) is False:exclude(rows,'非本政策活动类型或明确未确认，不作为活跃事实。');continue
  events.append(dict(event_id=identifier,record_id=row['record_id'],consumer_id=v['consumer_id'],occurred_at=v['occurred_at'],recorded_at=v['recorded_at'],kind=v['kind'],analysis_consent=True,marketing_consent=boolean(v['marketing_consent'])))
 events.sort(key=lambda v:(time_number(v['occurred_at']),v['event_id']))
 return dict(events=events,excluded=excluded,exact_duplicate_events=duplicates,uncertain_consumers=sorted(uncertain),all_consumers_uncertain=all_uncertain,source_complete=dataset['snapshot']['state']=='ready' and policy['behavior_coverage']=='complete',source_version=dataset['snapshot']['version'],scope=scope,cutoff=scope['end'],availability_basis='Both occurrence and source recorded time strictly before fixed cutoff;current DB authority separately guarded')

def features(observed,profile,policy):
 bindings=policy['consumer_bindings'];records={v['record_id'] for v in profile['records']};result=[];cutoff=time_number(observed['cutoff'])
 if len({v['profile_record_id'] for v in bindings})!=len(bindings) or len({v['consumer_id'] for v in bindings})!=len(bindings):raise Failure(422,'画像/消费者须显式一一映射。')
 for binding in bindings:
  if binding['profile_record_id'] not in records:raise Failure(422,'消费者映射不属于所选固定画像。')
  person=binding['consumer_id'];events=[v for v in observed['events'] if v['consumer_id']==person];reasons=[]
  if binding['analysis_consent'] is not True:reasons.append('明确分析许可不足，未识别为流失。')
  if not observed['source_complete']:reasons.append('行为观察覆盖不完整或未知。')
  if observed['all_consumers_uncertain'] or person in observed['uncertain_consumers']:reasons.append('存在未能确定的行为/身份/时间或许可。')
  if not events:reasons.append('没有截点前有效行为，不把无记录推成长期未活跃。')
  last=max((time_number(v['occurred_at']) for v in events),default=None);idle=cutoff-last if last is not None else None;tier='unknown'
  if not reasons:tier='high' if idle>=policy['priority_days']*86400 else 'medium' if idle>=policy['inactive_days']*86400 else 'not_candidate'
  consent='opted_out' if binding['marketing_consent'] is False or any(v['marketing_consent'] is False for v in events) else 'unknown' if binding['marketing_consent'] is not True or not events or any(v['marketing_consent'] is None for v in events) else 'declared_true_for_fictional_evaluation_only'
  result.append(dict(profile_record_id=binding['profile_record_id'],declared_consumer_id=person,analysis_consent=binding['analysis_consent'],marketing_state=consent,last_seen=next((v['occurred_at'] for v in reversed(events) if time_number(v['occurred_at'])==last),None),idle_seconds=str(idle) if idle is not None else None,idle_days_floor=idle//86400 if idle is not None else None,event_ids=[v['event_id'] for v in events],tier=tier,reasons=reasons,rule=dict(inactive_days=policy['inactive_days'],priority_days=policy['priority_days']),as_of=observed['cutoff'],churn_probability='unknown',rule_calibrated=False,contact_execution='not_submitted'))
 return result
