"""Validate complete model receipts and group original quotes without inventing summaries."""
from pathlib import Path
import json,math
from .store import Failure,digest
from .review_infer import VERSIONS
LOCK=json.loads(Path(__file__).with_name('review-model-lock.json').read_text())
WARNING='本机评论分析流程结果，模型效果待后续独立项目优化；优点/痛点仅是模型对原话的候选归类，须人工核对，不证明商品事实或真实满意率。窗口按资料观测时间，评论发表时间及具体SKU可能未知。'
CUTOFF=.8
CLUSTER_COSINE=.85
def finite(v):return type(v) in [int,float] and math.isfinite(v)
def validate(value,request):
    def fail():raise Failure(502,'评论模型回执与固定原文/模型/完整分段不同，未发布部分分析。','internal_error')
    if not isinstance(value,dict) or value.get('input_sha256')!=digest(request) or value.get('model_revision')!=LOCK['revision'] or value.get('versions')!=VERSIONS or value.get('device')!='cpu' or value.get('threads')!=4 or value.get('ended') is not True:fail()
    if not all(finite(value.get(k)) for k in ['load_seconds','total_seconds']) or not 0<=value['load_seconds']<=value['total_seconds']:fail()
    units=value.get('units')
    if not isinstance(units,list) or not 1<=len(units)<=500 or not all(isinstance(u,dict) for u in units):fail()
    position=0
    for row in request['rows']:
        cursor=0;text=row['text']
        while position<len(units) and units[position].get('key')==row['key']:
            u=units[position]
            if not isinstance(u,dict):fail()
            a,z=u.get('start'),u.get('end')
            if type(a) is not int or type(z) is not int or a!=cursor or not a<z<=len(text) or u.get('quote')!=text[a:z] or u.get('sha256')!=digest(text[a:z].encode()) or u.get('utf16_start')!=len(text[:a].encode('utf-16-le'))//2 or u.get('utf16_end')!=len(text[:z].encode('utf-16-le'))//2 or type(u.get('tokens')) is not int or not 1<=u['tokens']<=512:fail()
            scores=u.get('probabilities');vector=u.get('vector')
            if not isinstance(scores,dict) or set(scores)!={'positive','negative','neutral'} or not all(finite(v) and 0<=v<=1 for v in scores.values()) or abs(math.fsum(scores.values())-1)>1e-5:fail()
            if not isinstance(vector,list) or len(vector)!=768 or not all(finite(v) for v in vector) or abs(math.fsum(v*v for v in vector)-1)>1e-4:fail()
            cursor=z;position+=1
        if cursor!=len(text):fail()
    if position!=len(units):fail()
    return value

def summarize(receipt):
    groups={'positive':[],'negative':[]};classified=[]
    for original in receipt['units']:
        u={k:v for k,v in original.items() if k!='vector'};scores=u['probabilities'];label=max(sorted(scores),key=scores.get);u['raw_label']=label;u['confidence']=scores[label];u['classification']=label if scores[label]>=CUTOFF else 'unknown';classified.append(u)
        if u['classification'] not in groups:continue
        matched=None
        for group in groups[label]:
            if math.fsum(a*b for a,b in zip(original['vector'],group['_vector']))>=CLUSTER_COSINE:matched=group;break
        if matched is None:
            matched=dict(label=u['quote'].strip()[:180] or '空白原文片段',representative_key=u['key'],_vector=original['vector'],examples=[]);groups[label].append(matched)
        matched['examples'].append(u)
    for values in groups.values():
        for g in values:g.pop('_vector');g['distinct_reviews']=len({v['key'] for v in g['examples']})
        values.sort(key=lambda g:(-g['distinct_reviews'],g['representative_key'],g['label']))
    return dict(strengths=groups['positive'],pain_points=groups['negative'],units=classified,counts={k:sum(u['classification']==k for u in classified) for k in ['positive','negative','neutral','unknown']},cutoff=CUTOFF,cluster_cosine=CLUSTER_COSINE,grouping='greedy first representative cosine;distinct source review count;labels are original excerpts',model_performance_optimized=False,review_required=True,warning=WARNING)
