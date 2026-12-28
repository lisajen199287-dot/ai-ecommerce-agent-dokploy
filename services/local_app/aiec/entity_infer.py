"""Owned offline GLiNER boundary process with strict, complete source preprocessing."""
import hashlib,json,sys,time,math
from pathlib import Path
try:
    from .entity_words import split_words
except ImportError:
    from entity_words import split_words
VERSIONS={'gliner2':'2.1.0','transformers':'5.22.1','tokenizers':'0.23.3','torch':'2.15.0+cpu','safetensors':'0.8.0','peft':'0.21.2','pydantic':'2.14.2'}
LABELS={'product':'product','brand':'brand','product specification':'variant','price':'price','quantity':'quantity','date or time':'time','location':'location','order number':'order'}
CUTOFF=.5

def sha(v):return hashlib.sha256(v).hexdigest()
def encode(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
def main(source,target):
    started=time.monotonic();request=json.loads(Path(source).read_text());assets=Path(request['assets']);lock=json.loads(Path(__file__).with_name('entity-model-lock.json').read_text())
    import importlib.metadata
    versions={k:importlib.metadata.version(k) for k in VERSIONS}
    if versions!=VERSIONS:raise ValueError('Pinned dependency versions differ')
    for item in lock['files']:
        p=assets/item['file']
        if p.is_symlink() or not p.is_file() or p.stat().st_size!=item['bytes'] or sha(p.read_bytes())!=item['sha256']:raise ValueError('Pinned original assets differ')
    import torch
    from transformers import AutoModel
    from gliner2 import AutoExtractor
    torch.set_num_threads(4);torch.set_num_interop_threads(1);torch.manual_seed(42);torch.use_deterministic_algorithms(True)
    original=AutoModel.from_config;guarded=[]
    def builtin_only(config,**kwargs):
        if type(config).__name__!='DebertaV2Config' or getattr(config,'auto_map',None):raise ValueError('Unexpected encoder config')
        kwargs['trust_remote_code']=False;guarded.append(type(config).__name__);return original(config,**kwargs)
    AutoModel.from_config=builtin_only
    try:model=AutoExtractor.from_pretrained(str(assets),map_location='cpu',word_splitter=split_words,local_files_only=True).eval()
    finally:AutoModel.from_config=original
    if type(model).__name__!='BoundaryExtractor' or model.architecture!='boundary' or not 1<=len(guarded)<=2 or set(guarded)!={'DebertaV2Config'}:raise ValueError('Unexpected extraction model')
    def strict_collator(samples):
        value=model.processor.collate_fn_inference(samples,max_len=None,error_policy='raise',architecture=model.architecture)
        if len(value)!=len(samples):raise ValueError('Preprocessor omitted a source')
        for i,(text,_) in enumerate(samples):
            words=list(split_words(text));expected=[w[0].lower() for w in words]
            if value.original_texts[i]!=text or value.text_tokens[i]!=expected or value.start_mappings[i]!=[w[1] for w in words] or value.end_mappings[i]!=[w[2] for w in words] or value.text_word_counts[i]!=len(words):
                Path(source).with_name('preprocessing-discrepancy.json').write_text(encode(dict(original=text,actual_original=value.original_texts[i],expected_words=words,actual_words=value.text_tokens[i],actual_starts=value.start_mappings[i],actual_ends=value.end_mappings[i],actual_count=value.text_word_counts[i],model_texts=list(value.model_texts),input_shape=list(value.input_ids.shape))))
                raise ValueError('Preprocessor changed or clipped original words')
        return value
    model._inference_collator=strict_collator;loaded=time.monotonic();schema=model.create_schema().entities(list(LABELS));schema_dicts,_=model._build_schema_dicts_and_metadata([schema]);schema_dict=schema_dicts[0];units=[];forward_calls=0
    for row in request['rows']:
        text=row['text'];queue=[(0,len(text))]
        while queue:
            a,z=queue.pop(0);quote=text[a:z];words=list(split_words(quote));encoder_text=quote if quote.endswith(('.', '!', '?')) else quote+'.';token_count=0;result=dict(entities={k:[] for k in LABELS})
            if words:
                preflight=strict_collator([(encoder_text,schema_dict)]);token_count=int(preflight.attention_mask[0].sum().item())
                if token_count>512:
                    if z-a<2:raise ValueError('Single source character exceeds token capacity')
                    middle=(a+z)//2;queue[:0]=[(a,middle),(middle,z)];continue
                with torch.inference_mode():result=model.extract_entities(encoder_text,list(LABELS),threshold=CUTOFF,include_confidence=True,include_spans=True,max_len=None,overlap_policy='nested')
                forward_calls+=1
            if not isinstance(result,dict) or set(result)!={'entities'} or not isinstance(result['entities'],dict) or set(result['entities'])!=set(LABELS):raise ValueError('Unexpected entity payload')
            for label,entities in result['entities'].items():
                if not isinstance(entities,list):raise ValueError('Unexpected entity list')
                for entity in entities:
                    lo,hi=entity['start'],entity['end'];confidence=entity['confidence']
                    if type(lo) is not int or type(hi) is not int or not 0<=lo<hi<=len(encoder_text) or encoder_text[lo:hi]!=entity['text'] or not isinstance(confidence,(float,int)) or not math.isfinite(confidence) or not CUTOFF<=confidence<=1:raise ValueError('Entity not an exact original span')
            units.append(dict(key=row['key'],start=a,end=z,quote=quote,sha256=sha(quote.encode()),utf16_start=len(text[:a].encode('utf-16-le'))//2,utf16_end=len(text[:z].encode('utf-16-le'))//2,tokens=token_count,encoder_text=encoder_text,framing_tail=encoder_text[len(quote):],encoder_words=[dict(text=w.lower(),start=x,end=y) for w,x,y in split_words(encoder_text)],word_spans=[dict(text=w,start=x,end=y) for w,x,y in words],model_ran=bool(words),raw=result))
            if len(units)>500:raise ValueError('More than500 complete segments;not truncated')
    receipt=dict(input_sha256=sha(encode(request).encode()),model_revision=lock['revision'],versions=versions,device='cpu',threads=4,ended=True,strict_preprocessing=True,no_word_truncation=True,builtin_encoder_guarded=True,forward_calls=forward_calls,units=units,load_seconds=loaded-started,total_seconds=time.monotonic()-started)
    Path(target).write_text(encode(receipt))
if __name__=='__main__':main(*sys.argv[1:])
