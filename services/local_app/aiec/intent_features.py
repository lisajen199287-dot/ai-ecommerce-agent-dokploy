"""Fixed NLI decision features; relative scores are not business probabilities."""
from pathlib import Path
import json,math
from .store import Failure,digest,encode
LOCK=json.loads(Path(__file__).with_name('intent-model-lock.json').read_text())
from .intent_spec import VERSIONS,HYPOTHESES,CUTOFF,WARNING,HISTORY
def premise(source):return encode(dict(public_conversation=source['messages'],latest_consumer_message_id=source['latest_message_id'],customer_history=source['history']))
def validate(receipt,request):
    def fail():raise Failure(502,'意图模型回执与固定上下文、模型或完整输入不同，未发布部分结果。','internal_error')
    if not isinstance(receipt,dict) or receipt.get('input_sha256')!=digest(request) or receipt.get('model_revision')!=LOCK['revision'] or receipt.get('versions')!=VERSIONS or receipt.get('device')!='cpu' or receipt.get('threads')!=4 or receipt.get('ended') is not True or receipt.get('truncation') is not False or type(receipt.get('forward_calls')) is not int or receipt.get('forward_calls')!=5 or receipt.get('premise_sha256')!=digest(premise(request['source']).encode()):fail()
    for key in ['load_seconds','total_seconds']:
        v=receipt.get(key)
        if type(v) not in [int,float] or not math.isfinite(v) or v<0:fail()
    if receipt['load_seconds']>receipt['total_seconds']:fail()
    units=receipt.get('units')
    if not isinstance(units,list) or len(units)!=5:fail()
    for u,(label,hypothesis) in zip(units,HYPOTHESES.items()):
        if not isinstance(u,dict) or u.get('label')!=label or u.get('hypothesis')!=hypothesis or u.get('premise_sha256')!=receipt['premise_sha256'] or type(u.get('tokens')) is not int or not 1<=u['tokens']<=512 or u.get('model_ran') is not True:fail()
        if not isinstance(u.get('logits'),list) or len(u['logits'])!=3 or not isinstance(u.get('scores'),list) or len(u['scores'])!=3:fail()
        if any(type(v) not in [int,float] or not math.isfinite(v) for v in u['logits']+u['scores']):fail()
        largest=max(u['logits']);exp=[math.exp(v-largest) for v in u['logits']];den=sum(exp)
        if any(not 0<=v<=1 or abs(v-e/den)>1e-6 for v,e in zip(u['scores'],exp)):fail()
    return receipt
def labels(receipt):
    values=[u['label'] for u in receipt['units'] if u['scores'][0]>=CUTOFF and u['scores'][0]>max(u['scores'][1:])]
    return values or ['unknown']
