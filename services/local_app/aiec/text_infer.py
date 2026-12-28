"""Offline fixed CPU language-model child; no channel or model service calls."""
import os
os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',HF_HUB_DISABLE_TELEMETRY='1',CUDA_VISIBLE_DEVICES='',TOKENIZERS_PARALLELISM='false')
import hashlib
import importlib.metadata
import json
from pathlib import Path
import sys
import time


def main():
    started=time.monotonic();request=json.loads(Path(sys.argv[1]).read_text());out=Path(sys.argv[2]);assets=Path(request['assets'])
    for item in request['lock']['files']:
        p=assets/item['file']
        if p.is_symlink() or not p.is_file() or p.stat().st_size!=item['bytes'] or hashlib.sha256(p.read_bytes()).hexdigest()!=item['sha256']:raise RuntimeError('Fixed model asset changed')
    versions={k:importlib.metadata.version(k) for k in request['versions']}
    if versions!=request['versions']:raise RuntimeError('Fixed text inference libraries changed')
    import torch
    from transformers import AutoModelForCausalLM,AutoTokenizer
    torch.set_num_threads(8);torch.manual_seed(42)
    tokenizer=AutoTokenizer.from_pretrained(assets,local_files_only=True,trust_remote_code=False)
    ids=tokenizer.apply_chat_template([dict(role='system',content=request['prompt']),dict(role='user',content=request['text'])],tokenize=True,add_generation_prompt=True,enable_thinking=False)
    if len(ids)>4096:
        (out/'error.json').write_text(json.dumps(dict(code='input_tokens_exceeded',input_tokens=len(ids),limit=4096)));return 2
    model=AutoModelForCausalLM.from_pretrained(assets,dtype=torch.bfloat16,attn_implementation='sdpa',local_files_only=True,trust_remote_code=False).to('cpu').eval()
    loaded=time.monotonic()
    with torch.inference_mode():
        generated=model.generate(input_ids=torch.tensor([ids]),attention_mask=torch.ones((1,len(ids)),dtype=torch.long),max_new_tokens=512,do_sample=False,use_cache=True,pad_token_id=tokenizer.eos_token_id,eos_token_id=tokenizer.eos_token_id)
    tokens=generated[0][len(ids):];raw=tokenizer.decode(tokens,skip_special_tokens=True).strip()
    value=dict(raw=raw,source_sha256=hashlib.sha256(request['text'].encode()).hexdigest(),model_revision=request['lock']['revision'],versions=versions,device='cpu',threads=8,input_tokens=len(ids),output_tokens=len(tokens),load_seconds=loaded-started,total_seconds=time.monotonic()-started,ended=bool(tokens[-1]==tokenizer.eos_token_id) if len(tokens) else False)
    (out/'response.json').write_text(json.dumps(value,ensure_ascii=False,allow_nan=False));(out/'response.json').chmod(0o600)


if __name__=='__main__':sys.exit(main())
