"""Complete source-checked neural mention receipts; no fact or identity promotion."""
from pathlib import Path
import json,math
from .store import Failure,digest
from .entity_infer import VERSIONS,LABELS,CUTOFF
from .entity_words import split_words
LOCK=json.loads(Path(__file__).with_name('entity-model-lock.json').read_text())
WARNING='实体为模型提及候选，效果待后续独立项目优化；原话提到商品、价格、时间或订单号，不等于已核验事实、承诺、归属或访问权限。需人工核对，未自动向消费者发送。'
def finite(v):return type(v) in [int,float] and math.isfinite(v)
def validate(receipt,request):
    def fail():raise Failure(502,'实体模型回执与固定原话、模型或完整分段不同，未发布部分结果。','internal_error')
    if not isinstance(receipt,dict) or receipt.get('input_sha256')!=digest(request) or receipt.get('model_revision')!=LOCK['revision'] or receipt.get('versions')!=VERSIONS or receipt.get('device')!='cpu' or receipt.get('threads')!=4 or any(receipt.get(k) is not True for k in ['ended','strict_preprocessing','no_word_truncation','builtin_encoder_guarded']):fail()
    if not all(finite(receipt.get(k)) for k in ['load_seconds','total_seconds']) or not 0<=receipt['load_seconds']<=receipt['total_seconds']:fail()
    units=receipt.get('units')
    if not isinstance(units,list) or not 1<=len(units)<=500 or not all(isinstance(u,dict) for u in units):fail()
    position=0;forwards=0;count=0
    for row in request['rows']:
        cursor=0;text=row['text']
        while position<len(units) and units[position].get('key')==row['key']:
            u=units[position];a,z=u.get('start'),u.get('end')
            if type(a) is not int or type(z) is not int or a!=cursor or not a<z<=len(text):fail()
            quote=text[a:z];encoder_text=quote if quote.endswith(('.', '!', '?')) else quote+'.';words=list(split_words(quote));spans=[dict(text=w,start=x,end=y) for w,x,y in words]
            if u.get('encoder_text')!=encoder_text or u.get('framing_tail')!=encoder_text[len(quote):] or u.get('encoder_words')!=[dict(text=w.lower(),start=x,end=y) for w,x,y in split_words(encoder_text)]:fail()
            if u.get('quote')!=quote or u.get('sha256')!=digest(quote.encode()) or u.get('utf16_start')!=len(text[:a].encode('utf-16-le'))//2 or u.get('utf16_end')!=len(text[:z].encode('utf-16-le'))//2 or u.get('word_spans')!=spans or u.get('model_ran') is not bool(words) or type(u.get('tokens')) is not int or not (1<=u['tokens']<=512 if words else u['tokens']==0):fail()
            raw=u.get('raw')
            if not isinstance(raw,dict) or set(raw)!={'entities'} or not isinstance(raw['entities'],dict) or set(raw['entities'])!=set(LABELS):fail()
            for label,entities in raw['entities'].items():
                if not isinstance(entities,list):fail()
                for entity in entities:
                    if not isinstance(entity,dict) or set(entity)!={'start','end','text','confidence'}:fail()
                    lo,hi=entity['start'],entity['end']
                    if type(lo) is not int or type(hi) is not int or not 0<=lo<hi<=len(encoder_text) or encoder_text[lo:hi]!=entity['text'] or len(entity['text'])>1000 or not finite(entity['confidence']) or not CUTOFF<=entity['confidence']<=1:fail()
                    count+=1
            if not words and any(raw['entities'].values()):fail()
            forwards+=int(bool(words));cursor=z;position+=1
        if cursor!=len(text):fail()
    if position!=len(units) or type(receipt.get('forward_calls')) is not int or receipt['forward_calls']!=forwards:fail()
    if count>1000:raise Failure(413,'完整原话提取超过1000实体候选，未截断发布。')
    return receipt

def mentions(receipt,rows):
    sources={r['key']:r['text'] for r in rows};values=[]
    for unit in receipt['units']:
        text=sources[unit['key']]
        for label,entities in unit['raw']['entities'].items():
            for entity in entities:
                lo,hi=entity['start'],min(entity['end'],len(unit['quote']))
                if lo>=hi:continue
                a,z=unit['start']+lo,unit['start']+hi;values.append(dict(message_id=unit['key'],kind=LABELS[label],text=text[a:z],position=dict(start=len(text[:a].encode('utf-16-le'))//2,end=len(text[:z].encode('utf-16-le'))//2,offset_unit='utf16_code_unit'),start=a,end=z,relative_model_score=entity['confidence'],normalized_value=None,verified=False,method='pinned_neural_original_span',encoder_framing_tail_removed=entity['end']>len(unit['quote'])))
    return sorted(values,key=lambda v:(v['message_id'],v['start'],v['end'],v['kind']))

def framing_exclusions(receipt):
    return [dict(message_id=unit['key'],kind=LABELS[label],encoder_candidate=entity,reason='encoder_framing_only_not_original_source') for unit in receipt['units'] for label,entities in unit['raw']['entities'].items() for entity in entities if entity['start']>=len(unit['quote'])]
