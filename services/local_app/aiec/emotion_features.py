"""Verify every fixed message/hypothesis score before deriving emotion candidates."""
import math
from .store import Failure,digest
from .intent_features import LOCK
from .emotion_spec import VERSIONS,CUTOFF,HYPOTHESES,WARNING,plan
from .emotion_lexicon import features,combine

def validate(receipt,request):
    def fail():raise Failure(502,'情绪回执与完整原话、模型或逐条处理计划不同，未发布部分结果。','internal_error')
    expected=plan(request['source'])
    if not isinstance(receipt,dict) or receipt.get('input_sha256')!=digest(request) or receipt.get('model_revision')!=LOCK['revision'] or receipt.get('versions')!=VERSIONS or receipt.get('device')!='cpu' or receipt.get('threads')!=4 or receipt.get('ended') is not True or receipt.get('truncation') is not False or type(receipt.get('forward_calls')) is not int or receipt['forward_calls']!=len(expected):fail()
    if not 5<=len(expected)<=500:fail()
    for key in ['load_seconds','total_seconds']:
        v=receipt.get(key)
        if type(v) not in [int,float] or not math.isfinite(v) or v<0:fail()
    if receipt['load_seconds']>receipt['total_seconds']:fail()
    units=receipt.get('units')
    if not isinstance(units,list) or len(units)!=len(expected):fail()
    for u,e in zip(units,expected):
        relation={k:v for k,v in e.items() if k!='premise'}
        if not isinstance(u,dict) or u.get('relation')!=relation or u.get('premise_sha256')!=digest(e['premise'].encode()) or type(u.get('tokens')) is not int or not 1<=u['tokens']<=512 or u.get('model_ran') is not True:fail()
        if not isinstance(u.get('logits'),list) or len(u['logits'])!=3 or not isinstance(u.get('scores'),list) or len(u['scores'])!=3:fail()
        if any(type(v) not in [int,float] or not math.isfinite(v) for v in u['logits']+u['scores']):fail()
        top=max(u['logits']);ex=[math.exp(v-top) for v in u['logits']];den=sum(ex)
        if any(not 0<=v<=1 or abs(v-e/den)>1e-6 for v,e in zip(u['scores'],ex)):fail()
    return receipt

def points(source,receipt):
    result=[]
    for m in source['messages']:
        if m['role']!='consumer':continue
        units=[u for u in receipt['units'] if u['relation']['message_id']==m['id']];candidates=[u['relation']['label'] for u in units if u['scores'][0]>=CUTOFF and u['scores'][0]>max(u['scores'][1:])];lexicon=features(m['text']);decision=combine(candidates,lexicon);result.append(dict(message_id=m['id'],quote=m['text'],model_candidates=candidates,lexicon=lexicon,decision=decision))
    return result
