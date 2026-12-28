"""Bounded model batches over complete parent posts; source counting never uses chunks."""
import json
import regex
from .concept_codec import literal_candidates,normalized
from .store import Failure,encode
from .text_transport import validate_receipt

MAX_CHUNKS=512
MAX_ITEMS=4
MAX_BATCH_BYTES=2300
MAX_CHUNK_BYTES=1700
OVERLAP=60


def model_text(batch):return encode(dict(posts=[dict(record_id=c['record_id'],text=c['text']) for c in batch]))


def batches(context,check=lambda:None):
    chunks=[]
    for index,post in enumerate(context['posts']):
        check();text=post['text'];clusters=list(regex.finditer(r'\X',text));costs=[len(json.dumps(c.group(),ensure_ascii=False).encode())-2 for c in clusters];start=0;sequence=0
        while start<len(clusters):
            check();alias=f'p{index:03d}s{sequence:05d}';used=len(encode(dict(record_id=alias,text='')).encode());end=start
            while end<len(clusters) and used+costs[end]<=MAX_CHUNK_BYTES:used+=costs[end];end+=1
            if end==start:raise Failure(422,'UGC含超过单批预算的单个字素，原文未截断，请明确整理来源。')
            a,z=clusters[start].start(),clusters[end-1].end();chunks.append(dict(record_id=alias,text=text[a:z],parent_record_id=post['record_id'],start=a,end=z));sequence+=1
            if len(chunks)>MAX_CHUNKS:raise Failure(422,'本机任务最多512个完整模型片段，原帖没有截断；请明确缩小本次范围。')
            if end==len(clusters):break
            # Retain at least the maximum candidate length, on whole graphemes.
            next_start=end
            while next_start>start and z-clusters[next_start-1].start()<OVERLAP:next_start-=1
            if next_start>start:next_start-=1
            start=next_start if next_start>start else end
    result=[];pending=[]
    for chunk in chunks:
        check();candidate=pending+[chunk]
        if pending and (len(candidate)>MAX_ITEMS or len(model_text(candidate).encode())>MAX_BATCH_BYTES):result.append(pending);pending=[]
        pending.append(chunk)
        if len(model_text(pending).encode())>MAX_BATCH_BYTES:raise Failure(422,'单个完整模型片段超出请求预算，原文未截断。')
    if pending:result.append(pending)
    return result


def combine(context,groups,receipts,definition,check=lambda:None):
    if len(groups)!=len(receipts):raise Failure(502,'模型批次不完整，未发布部分概念。','internal_error')
    candidates=[];seen=set()
    for batch,receipt in zip(groups,receipts):
        check();validate_receipt(receipt,model_text(batch),definition);lookup={c['record_id']:c for c in batch}
        for item in literal_candidates(receipt['raw'],batch,maximum=8,maximum_bytes=65536):
            parent=lookup[item['record_id']]['parent_record_id'];key=(parent,normalized(item['term']))
            if key in seen:continue
            seen.add(key);candidates.append(dict(record_id=parent,term=item['term']))
            if len(candidates)>1000:raise Failure(422,'模型候选超过本机1000项上限，未发布截断概念。')
    return encode(dict(candidates=candidates))
