"""Offline pinned review classifier; complete contiguous source spans, no generated text."""
import hashlib,json,sys,time
from pathlib import Path
VERSIONS={'torch':'2.15.0+cpu','transformers':'5.22.1','tokenizers':'0.23.3','numpy':'2.5.4','safetensors':'0.8.0'}
def sha(v):return hashlib.sha256(v).hexdigest()
def encode(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':'))
def main(source,target):
    start=time.monotonic();request=json.loads(Path(source).read_text());assets=Path(request['assets']);lock=json.loads(Path(__file__).with_name('review-model-lock.json').read_text())
    import importlib.metadata
    versions={k:importlib.metadata.version(k) for k in VERSIONS}
    if versions!=VERSIONS:raise ValueError('Dependency versions differ')
    for item in lock['files']:
        p=assets/item['file']
        if p.is_symlink() or not p.is_file() or p.stat().st_size!=item['bytes'] or sha(p.read_bytes())!=item['sha256']:raise ValueError('Pinned assets differ')
    import torch,re
    from transformers import AutoConfig,AutoTokenizer,AutoModelForSequenceClassification
    torch.set_num_threads(4);torch.set_num_interop_threads(1);torch.use_deterministic_algorithms(True)
    config=AutoConfig.from_pretrained(str(assets),local_files_only=True,trust_remote_code=False)
    if config.model_type!='modernbert' or getattr(config,'auto_map',None):raise ValueError('Unexpected model')
    tokenizer=AutoTokenizer.from_pretrained(str(assets),local_files_only=True,trust_remote_code=False)
    model=AutoModelForSequenceClassification.from_pretrained(str(assets),local_files_only=True,trust_remote_code=False,dtype=torch.float32,attn_implementation='eager').to('cpu').eval()
    if type(model).__name__!='ModernBertForSequenceClassification' or set(config.id2label.values())!={'positive','negative','neutral'}:raise ValueError('Unexpected labels')
    loaded=time.monotonic();units=[]
    for row in request['rows']:
        text=row['text'];spans=[];position=0
        for m in re.finditer(r'[。！？；!?;\n]+|[.](?=\s|$)',text):
            spans.append((position,m.end()));position=m.end()
        if position<len(text):spans.append((position,len(text)))
        queue=list(spans)
        while queue:
            a,z=queue.pop(0);quote=text[a:z];tokens=tokenizer(quote,truncation=False,add_special_tokens=True)['input_ids']
            if len(tokens)>512:
                if z-a<2:raise ValueError('Single code point exceeds capacity')
                middle=(a+z)//2;queue[:0]=[(a,middle),(middle,z)];continue
            units.append(dict(key=row['key'],start=a,end=z,utf16_start=len(text[:a].encode('utf-16-le'))//2,utf16_end=len(text[:z].encode('utf-16-le'))//2,quote=quote,sha256=sha(quote.encode()),tokens=len(tokens)))
            if len(units)>500:raise ValueError('More than500 complete segments;not truncated')
    for offset in range(0,len(units),8):
        batch=units[offset:offset+8];inputs=tokenizer([u['quote'] for u in batch],padding=True,truncation=False,return_tensors='pt')
        if inputs['input_ids'].shape[1]>512:raise ValueError('Token capacity differs')
        with torch.inference_mode():value=model(**inputs,output_hidden_states=True)
        probabilities=value.logits.softmax(-1).cpu().tolist();mask=inputs['attention_mask'].unsqueeze(-1);vectors=(value.hidden_states[-1]*mask).sum(1)/mask.sum(1);vectors=torch.nn.functional.normalize(vectors,dim=1).cpu().tolist()
        for u,p,v in zip(batch,probabilities,vectors):u.update(probabilities={config.id2label[k]:n for k,n in enumerate(p)},vector=v)
    receipt=dict(input_sha256=sha(encode(request).encode()),model_revision=lock['revision'],versions=versions,device='cpu',threads=4,ended=True,units=units,load_seconds=loaded-start,total_seconds=time.monotonic()-start)
    Path(target).write_text(encode(receipt))
if __name__=='__main__':main(*sys.argv[1:])
