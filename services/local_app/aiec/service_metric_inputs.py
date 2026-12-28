"""Typed fixed DTO boundary around the unchanged WorkBuddy service metrics kernel."""
from datetime import datetime,timezone
import json,re
from .store import Failure,digest
from . import service_metrics_kernel as kernel

RECORD_KEYS=('id','channel','subject','conversationId','source','initialStatus','messages','statuses','ratings')
MESSAGE_KEYS=('id','actor','visibility','delivery','at','text')
STATUS_KEYS=('id','version','at','status','note')
RATING_KEYS=('id','version','at','respondent','value','note')
WARNING='本机固定来源和声明型测试观测的队列统计；不证明真实消费者解决率、送达或满意度。未知和缺失不补零，内部备注、草稿和未确认送达不算公开回复。'
MAX_BYTES=2*1024*1024


def fail(message):raise Failure(422,message)
def exact(v,keys):
 if not isinstance(v,dict) or set(v)!=set(keys):fail('统计记录字段必须完整且使用明确的固定结构；不接受任意数值对象键。')
def text(v,limit=20000):
 if not isinstance(v,str) or len(v.encode('utf-16-le',errors='surrogatepass'))//2>limit or any(0xD800<=ord(c)<=0xDFFF for c in v):fail('文本类型或长度不符合本机统计边界。')
 return v
def identifier(v):
 text(v,100)
 if not v.strip():fail('统计标识不能为空。')
 return v
def timestamp(v,nullable=True,query=False):
 if v is None and nullable:return None
 if not isinstance(v,str) or not v.isascii() or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})',v) or v.endswith('-00:00'):fail('统计时间须为ASCII、已知偏移的RFC3339时刻。')
 if query and re.search(r'\.[0-9]{4,}',v):fail('统计窗口采用毫秒边界，最多三位小数。')
 try:dt=datetime.fromisoformat(v.replace('Z','+00:00')).astimezone(timezone.utc)
 except ValueError:fail('统计时间不是有效日期。')
 if dt.year<1000:fail('统计时间超出冻结内核范围。')
 return dt.isoformat(timespec='milliseconds').replace('+00:00','Z')
def version(v):
 if type(v) is not int or not 1<=v<=2**31-1:fail('状态与反馈版本须为1至2147483647的整数，未作浮点或大整数指纹转换。')
 return v

def record(value,source):
 exact(value,RECORD_KEYS)
 for k in ['id','channel']:identifier(value[k])
 if value['conversationId'] is not None:identifier(value['conversationId'])
 text(value['subject'],300)
 if value['source']!=source or value['initialStatus'] not in ['open','unknown']:fail('统计来源类型或初始状态未经明确声明。')
 for k in ['messages','statuses','ratings']:
  if not isinstance(value[k],list) or len(value[k])>1000:fail('每会话各类明细最多1000条，不截取前缀。')
 messages=[];statuses=[];ratings=[]
 for v in value['messages']:
  exact(v,MESSAGE_KEYS);identifier(v['id']);text(v['text'])
  if v['actor'] not in ['consumer','assistant','human','unknown_agent'] or v['visibility'] not in ['public','internal','unknown'] or v['delivery'] not in ['confirmed','draft','failed','unknown']:fail('消息角色、可见范围或送达状态必须明确。')
  if v['actor']=='consumer' and (v['visibility']!='public' or v['delivery']!='confirmed'):fail('私有或未确认顾客消息不能作为本队列的公开起点。')
  messages.append({k:timestamp(v[k]) if k=='at' else v[k] for k in MESSAGE_KEYS})
 for v in value['statuses']:
  exact(v,STATUS_KEYS);identifier(v['id']);version(v['version']);text(v['note'],2000)
  if v['status'] not in ['resolved','open','unknown']:fail('处理状态未经明确声明。')
  statuses.append({k:timestamp(v[k]) if k=='at' else v[k] for k in STATUS_KEYS})
 for v in value['ratings']:
  exact(v,RATING_KEYS);identifier(v['id']);version(v['version']);text(v['note'],2000)
  if v['respondent'] not in ['consumer','operator'] or v['value'] not in ['positive','negative','withdrawn','unrated']:fail('评价角色或评价状态未经明确声明。')
  ratings.append({k:timestamp(v[k]) if k=='at' else v[k] for k in RATING_KEYS})
 return dict(id=value['id'],channel=value['channel'],subject=value['subject'],conversationId=value['conversationId'],source=source,initialStatus=value['initialStatus'],messages=messages,statuses=statuses,ratings=ratings)

def declared_record(raw):
 if not isinstance(raw,str):fail('声明记录需为JSON文本。')
 try:raw_bytes=raw.encode()
 except UnicodeError:fail('声明记录需为有效UTF8文本。')
 if len(raw_bytes)>10000:fail('单份声明记录最多10000字节。')
 def unique_object(pairs):
  if len({k for k,_ in pairs})!=len(pairs):raise ValueError('Duplicate JSON keys')
  return dict(pairs)
 try:value=json.loads(raw,object_pairs_hook=unique_object,parse_constant=lambda _:(_ for _ in ()).throw(ValueError('Nonfinite JSON')))
 except (ValueError,TypeError):fail('声明记录不是有限数字的标准JSON。')
 return record(value,'fictional_fixture')

def aggregate(records,window,at,mode='declared_fixture'):
 if not isinstance(records,list) or len(records)>500 or len(json.dumps(records,ensure_ascii=False).encode())>MAX_BYTES:raise Failure(413,'本机统计最多500条会话记录、2MiB，不截断。')
 source='workspace_demo' if mode=='native' else 'fictional_fixture';values=[record(v,source) for v in records];as_of=timestamp(at,False);start=timestamp(window['start'],False,True);end=timestamp(window['end'],False,True)
 if window['time_zone'] not in kernel.TIMEZONES:fail('统计展示时区未登记。')
 query=dict(dataset='workspace' if mode=='native' else 'sample',channel='all',timezone=window['time_zone'],start=start,end=end);value=kernel.aggregate_conversations(values,query,'fixed-local-query',as_of,1)
 if value['snapshot'] is None:fail(' '.join(value['errors'].values()))
 snapshot=value['snapshot'];m=snapshot['metrics'];cohort=[r for r in snapshot['rows'] if r['cohort']]
 # Independent denominator / membership check, without replacing the imported algorithm.
 if m['volume']!=len(cohort) or m['resolved']>m['volume'] or m['positive']>m['rated'] or m['responseSamples']>m['volume']:raise Failure(502,'统计分子分母不一致，未保存部分结果。','internal_error')
 if m['unknownStatus'] and m['resolutionRate'] is not None or (not m['rated'] or m['ratingUnknown']) and m['csat'] is not None:raise Failure(502,'未知统计被当作确定比率，未发布。','internal_error')
 return dict(snapshot=snapshot,normalized_records=values,normalized_records_sha256=digest(values),source_mode=mode,time_precision='millisecond_buckets;original_RFC3339_refs_retained',warning=WARNING,real_consumer_effect_verified=False,neural_model=False)
