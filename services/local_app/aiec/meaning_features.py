"""Validate complete semantic inference receipts against the fixed relation plan."""
import math
from .store import Failure,digest
from .intent_features import LOCK
from .meaning_spec import VERSIONS,CUTOFF,WARNING,plan,premise,REFERENCES

def references(text):
    return [dict(text=m.group(),position=dict(start=len(text[:m.start()].encode('utf-16-le'))//2,end=len(text[:m.end()].encode('utf-16-le'))//2,offset_unit='utf16_code_unit')) for m in REFERENCES.finditer(text)]
def accepted(unit):return unit['scores'][0]>=CUTOFF and unit['scores'][0]>max(unit['scores'][1:])
def validate(receipt,request):
    def fail():raise Failure(502,'语义模型回执与完整原话、固定模型或关系计划不同，未发布部分结果。','internal_error')
    expected=plan(request['source']);sha=digest(premise(request['source']).encode())
    if not isinstance(receipt,dict) or receipt.get('input_sha256')!=digest(request) or receipt.get('model_revision')!=LOCK['revision'] or receipt.get('versions')!=VERSIONS or receipt.get('device')!='cpu' or receipt.get('threads')!=4 or receipt.get('ended') is not True or receipt.get('truncation') is not False or type(receipt.get('forward_calls')) is not int or receipt['forward_calls']!=len(expected) or receipt.get('premise_sha256')!=sha:fail()
    if not 4<=len(expected)<=64:fail()
    for key in ['load_seconds','total_seconds']:
        value=receipt.get(key)
        if type(value) not in [int,float] or not math.isfinite(value) or value<0:fail()
    if receipt['load_seconds']>receipt['total_seconds']:fail()
    units=receipt.get('units')
    if not isinstance(units,list) or len(units)!=len(expected):fail()
    for u,e in zip(units,expected):
        if not isinstance(u,dict) or u.get('relation')!=e or u.get('premise_sha256')!=sha or type(u.get('tokens')) is not int or not 1<=u['tokens']<=512 or u.get('model_ran') is not True:fail()
        if not isinstance(u.get('logits'),list) or len(u['logits'])!=3 or not isinstance(u.get('scores'),list) or len(u['scores'])!=3:fail()
        if any(type(v) not in [int,float] or not math.isfinite(v) for v in u['logits']+u['scores']):fail()
        a=max(u['logits']);ex=[math.exp(v-a) for v in u['logits']];den=sum(ex)
        if any(not 0<=v<=1 or abs(v-e/den)>1e-6 for v,e in zip(u['scores'],ex)):fail()
    return receipt
