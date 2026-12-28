"""Owned offline discriminative intent process, with complete untruncated context."""
from pathlib import Path
import json,sys,time,hashlib,importlib.metadata
def encode(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
def digest(v):return hashlib.sha256(v).hexdigest()
def main(source_path,target):
    started=time.monotonic();request=json.loads(Path(source_path).read_text());assets=Path(request['assets']);lock=json.loads(Path(__file__).with_name('intent-model-lock.json').read_text())
    from intent_spec import VERSIONS,HYPOTHESES
    versions={k:importlib.metadata.version(k) for k in VERSIONS};assert versions==VERSIONS
    for item in lock['files']:
        p=assets/item['file'];assert not p.is_symlink() and p.is_file() and p.stat().st_size==item['bytes'] and digest(p.read_bytes())==item['sha256']
    import torch
    from transformers import AutoTokenizer,AutoModelForSequenceClassification
    torch.set_num_threads(4);torch.set_num_interop_threads(1);torch.manual_seed(42);torch.use_deterministic_algorithms(True)
    tokenizer=AutoTokenizer.from_pretrained(assets,local_files_only=True,trust_remote_code=False,use_fast=True);model,info=AutoModelForSequenceClassification.from_pretrained(assets,local_files_only=True,trust_remote_code=False,dtype=torch.float32,output_loading_info=True)
    assert type(model).__name__=='DebertaV2ForSequenceClassification' and model.config.id2label=={0:'entailment',1:'neutral',2:'contradiction'}
    assert all(not info.get(k) for k in ['missing_keys','unexpected_keys','mismatched_keys','error_msgs']);model.eval();loaded=time.monotonic()
    source=request['source'];premise=encode(dict(public_conversation=source['messages'],latest_consumer_message_id=source['latest_message_id'],customer_history=source['history']));sha=digest(premise.encode());units=[]
    # Preflight every complete pair before any forward; a large conversation is rejected rather than clipped.
    pairs=[]
    for label,hypothesis in HYPOTHESES.items():
        inputs=tokenizer(premise,hypothesis,return_tensors='pt',truncation=False);count=inputs['input_ids'].shape[1]
        if count>512:
            Path(target).with_name('error.json').write_text(encode(dict(code='context_tokens_exceeded',input_tokens=count,limit=512)));raise SystemExit(2)
        pairs.append((label,hypothesis,inputs,count))
    for label,hypothesis,inputs,count in pairs:
        with torch.inference_mode():raw=model(**inputs).logits[0].float();scores=torch.softmax(raw,-1)
        units.append(dict(label=label,hypothesis=hypothesis,premise_sha256=sha,tokens=count,model_ran=True,logits=raw.tolist(),scores=scores.tolist()))
    Path(target).write_text(encode(dict(input_sha256=digest(encode(request).encode()),model_revision=lock['revision'],versions=versions,device='cpu',threads=4,ended=True,truncation=False,forward_calls=len(units),premise_sha256=sha,units=units,load_seconds=loaded-started,total_seconds=time.monotonic()-started)))
if __name__=='__main__':main(*sys.argv[1:])
