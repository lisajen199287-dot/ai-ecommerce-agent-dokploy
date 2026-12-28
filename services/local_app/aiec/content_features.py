"""Pinned encoder receipt validation and auditable recommendation arithmetic."""
import json
import math
from pathlib import Path
from .store import Failure,digest
from .content_infer import VERSIONS

LOCK=json.loads(Path(__file__).with_name('content-model-lock.json').read_text())
IMAGE_THRESHOLD=0.24039310037528594
WARNING='本机流程验证候选，须人工核对；模型精度与排序效果待后续独立项目优化。偏好字段与商品图片关系由运营声明，相似度不是购买概率，未授予客服用途或向消费者发送。'

def finite(v):return type(v) in [int,float] and math.isfinite(v)

def validate(result,request):
    def reject():raise Failure(502,'图文编码结果与固定输入、模型或完整特征不同，未发布推荐。','internal_error')
    if not isinstance(result,dict) or result.get('input_sha256')!=digest(request) or result.get('model_revision')!=LOCK['revision'] or result.get('versions')!=VERSIONS or result.get('device')!='cpu' or result.get('threads')!=4 or result.get('ended') is not True:reject()
    for name in ['load_seconds','total_seconds','logit_scale','logit_bias']:
        if not finite(result.get(name)):reject()
    if not 0<result['logit_scale']<10000 or abs(result['logit_bias'])>10000 or result['load_seconds']<0 or result['total_seconds']<result['load_seconds']:reject()
    for kind in ['texts','images']:
        values=result.get(kind)
        if not isinstance(values,list) or len(values)!=len(request[kind]):reject()
        for item,source in zip(values,request[kind]):
            expected=digest(source['text'].encode()) if kind=='texts' else source['sha256']
            if not isinstance(item,dict) or item.get('key')!=source['key'] or item.get('sha256')!=expected:reject()
            vector=item.get('vector')
            if not isinstance(vector,list) or len(vector)!=768 or not all(finite(v) for v in vector) or abs(math.fsum(v*v for v in vector)-1)>1e-4:reject()
            if kind=='images':
                size=item.get('size')
                if not isinstance(size,list) or len(size)!=2 or not all(type(v) is int and 1<=v<=10000 for v in size) or math.prod(size)>16000000:reject()
            else:
                chunks=item.get('chunks');position=0;text=source['text']
                if not isinstance(chunks,list) or not 1<=len(chunks)<=512:reject()
                for chunk in chunks:
                    if not isinstance(chunk,dict) or type(chunk.get('start')) is not int or type(chunk.get('end')) is not int or chunk['start']!=position or not position<chunk['end']<=len(text):reject()
                    end=chunk['end'];part=text[position:end]
                    if chunk.get('text')!=part or chunk.get('sha256')!=digest(part.encode()) or chunk.get('utf16_start')!=len(text[:position].encode('utf-16-le'))//2 or chunk.get('utf16_end')!=len(text[:end].encode('utf-16-le'))//2 or type(chunk.get('tokens')) is not int or not 1<=chunk['tokens']<=64:reject()
                    position=end
                if position!=len(text):reject()
    return result

def rank(receipt,entries,weights,maximum):
    texts={v['key']:v['vector'] for v in receipt['texts']};images={v['key']:v['vector'] for v in receipt['images']};preference=texts['preference'];candidates=[];below=[]
    for entry in entries:
        key=entry['product_version']['id'];text=math.fsum(a*b for a,b in zip(preference,texts[key]));image=math.fsum(a*b for a,b in zip(preference,images[key]));logit=image*receipt['logit_scale']+receipt['logit_bias'];match=1/(1+math.exp(-max(-700,min(700,logit))))
        item=dict(product_version=entry['product_version'],product_id=entry['product_id'],title=entry['title'],text_cosine=text,image_cosine=image,image_match=match,score=(text*weights['text']+image*weights['image'])/200+0.5)
        candidates.append(item)
        if match<IMAGE_THRESHOLD:below.append(item)
    candidates.sort(key=lambda v:(-v['score'],v['product_id']));return dict(items=candidates[:maximum],below_image_threshold=below,eligible_not_selected=candidates[maximum:],image_threshold=IMAGE_THRESHOLD,threshold_applied=False,threshold_scope='diagnostic_only:real_material_quality_gate_failed;user_prioritizes_process_validation_20261102',weights=weights,purchase_probability=False,review_required=True,model_quality='optimization_deferred_by_user')
