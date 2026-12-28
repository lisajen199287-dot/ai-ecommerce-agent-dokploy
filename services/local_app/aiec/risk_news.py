"""Bounded structured external risk news; severity/status must come from the source."""
import json
from pathlib import Path
from .https_capture import capture_https,url_parts
from .json_records import protected_file,unique_object
from .report_time import stamp,window
from .store import Failure,digest
SCHEMA='aiec-structured-risk-news-v1'
MAX_BODY=2*1024*1024
MAX_NEWS=200

def text(value,limit,label):
    if not isinstance(value,str) or not 1<=len(value)<=limit or not value.strip() or '\0' in value:raise Failure(422,label+'需为完整、有界的明确文字。')
    try:value.encode('utf-8')
    except UnicodeError:raise Failure(422,label+'含无效Unicode，未替换或截断。') from None
    return value

def fixture_profile(path):
    if path is None:return None
    try:
        value=json.loads(protected_file(path,65536),object_pairs_hook=unique_object)
        if set(value)!={'profile','urls','ca_file'} or value['profile']!='risk-news-fixture-v1' or not isinstance(value['urls'],list) or not 1<=len(value['urls'])<=20 or any(not isinstance(u,str) for u in value['urls']) or len(set(value['urls']))!=len(value['urls']):raise ValueError()
        for url in value['urls']:
            p=url_parts(url)
            if p.hostname not in ['localhost','127.0.0.1']:raise ValueError()
        ca=Path(value['ca_file'])
        if not ca.is_absolute():raise ValueError()
        pem=protected_file(ca,65536).decode('ascii')
        return dict(urls=value['urls'],ca_pem=pem)
    except (OSError,ValueError,TypeError,KeyError,UnicodeError,Failure):
        raise Failure(503,'风险资讯本机夹具配置或私有CA不可读取。','source_stale') from None

def parse_news(raw,observed_at):
    try:
        def no_float(_):raise ValueError('Risk revision must be an exact safe integer')
        data=json.loads(raw.decode('utf-8-sig'),object_pairs_hook=unique_object,parse_float=no_float,parse_constant=no_float)
        if not isinstance(data,dict) or set(data)!={'schema','provider','window','as_of','news'} or data['schema']!=SCHEMA:raise Failure(422,'资讯源需为明确版本的结构化风险资讯JSON。')
        text(data['provider'],100,'来源提供者');start,end=window(data['window'])
        text(data['window']['market'],80,'资讯市场');text(data['window']['start'],50,'窗口开始');text(data['window']['end'],50,'窗口结束');text(data['as_of'],50,'资讯截至时间')
        if end>stamp(data['as_of']) or stamp(data['as_of'])>stamp(observed_at):raise Failure(422,'资讯覆盖窗口或截至时间晚于实际读取时刻。')
        if not isinstance(data['news'],list) or len(data['news'])>MAX_NEWS:raise Failure(413,'单次最多200条风险资讯，未截断。')
        keys={'id','revision','incident_id','title','quote','source_ref','location','destination','route','risk_type','severity','status','published_at','collected_at','impact_start'}
        for n in data['news']:
            if not isinstance(n,dict) or set(n)!=keys:raise Failure(422,'资讯需完整身份/修订、原文、范围、来源状态和明确时间；未知值使用null。')
            for key,limit in [('id',300),('incident_id',300),('title',500),('quote',10000),('source_ref',2000),('location',300),('destination',100),('route',300),('risk_type',100)]:text(n[key],limit,'资讯'+key)
            url_parts(n['source_ref'])
            if type(n['revision']) is not int or not 1<=n['revision']<=9007199254740991:raise Failure(422,'资讯修订序号需为1至9007199254740991的明确整数。')
            if n['severity'] not in [None,'low','medium','high'] or n['status'] not in ['active','cleared','unknown']:raise Failure(422,'资讯严重级别/来源状态需明确声明；缺失保留未知。')
            for key in ['published_at','collected_at','impact_start']:
                if n[key] is not None:text(n[key],50,'资讯'+key)
        return dict(data,raw_sha256=digest(raw))
    except Failure:raise
    except (ValueError,TypeError,KeyError,UnicodeError,RecursionError):
        raise Failure(422,'风险资讯不是完整UTF8结构化JSON，或含重复键/非精确修订；未保存部分资料。') from None

class RiskNewsReader:
    def __init__(self,profile_path=None):
        self.profile_path=profile_path;self.fixture=fixture_profile(profile_path)
    def configuration(self):
        current=fixture_profile(self.profile_path)
        if current!=self.fixture:raise Failure(409,'原风险资讯夹具/CA已改变，需重新登记。','version_conflict')
        return current
    def read(self,url,check):
        captured=capture_https(url,check,self.configuration,media_type='application/json',method=SCHEMA,label='风险资讯',maximum_bytes=MAX_BODY)
        return dict(captured,parsed=parse_news(captured['raw'],captured['receipt']['observed_at']))
