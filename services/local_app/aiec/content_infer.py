"""Owned offline CPU encoder. Input/output paths are private worker-created files."""
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import time
import warnings

VERSIONS = {'torch':'2.15.0+cpu','transformers':'5.22.1','Pillow':'12.3.0','tokenizers':'0.23.3','numpy':'2.5.4','safetensors':'0.8.0'}

def sha(data):return hashlib.sha256(data).hexdigest()

def main(request_path, output_path):
    started=time.monotonic();request=json.loads(Path(request_path).read_text());assets=Path(request['assets']);folder=Path(request_path).parent
    import importlib.metadata
    versions={name:importlib.metadata.version(name) for name in VERSIONS}
    if versions!=VERSIONS:raise ValueError('dependency versions differ')
    lock=json.loads(Path(__file__).with_name('content-model-lock.json').read_text())
    for item in lock['files']:
        p=assets/item['file']
        if p.is_symlink() or not p.is_file() or p.stat().st_size!=item['bytes'] or sha(p.read_bytes())!=item['sha256']:raise ValueError('model assets differ')
    import torch
    from PIL import Image,ImageOps
    from transformers import AutoModel,AutoTokenizer,AutoImageProcessor
    torch.set_num_threads(4);torch.set_num_interop_threads(1);torch.use_deterministic_algorithms(True)
    model=AutoModel.from_pretrained(str(assets),local_files_only=True,trust_remote_code=False,dtype=torch.float32,attn_implementation='eager').eval()
    tokenizer=AutoTokenizer.from_pretrained(str(assets),local_files_only=True,trust_remote_code=False,use_fast=True)
    processor=AutoImageProcessor.from_pretrained(str(assets),local_files_only=True,trust_remote_code=False,use_fast=False)
    loaded=time.monotonic();texts=[];image_rows=[]
    def normalized(v):return torch.nn.functional.normalize(v,dim=-1)
    with torch.inference_mode():
        for item in request['texts']:
            text=item['text'];offset=0;chunks=[];vectors=[]
            if not text or len(text.encode())>65536:raise ValueError('text limit')
            while offset<len(text):
                end=min(len(text),offset+128)
                while True:
                    fragment=text[offset:end];tokens=tokenizer(fragment,add_special_tokens=True,truncation=False)['input_ids']
                    if len(tokens)<=64:break
                    end=offset+max(1,(end-offset)//2)
                    if end==offset+1 and len(tokenizer(text[offset:end],add_special_tokens=True)['input_ids'])>64:raise ValueError('unencodable codepoint')
                if len(chunks)>=512:raise ValueError('chunk limit')
                batch=tokenizer([fragment],padding='max_length',max_length=64,truncation=False,return_tensors='pt')
                feature=normalized(model.get_text_features(**batch).pooler_output)[0]
                vectors.append(feature*(end-offset));chunks.append(dict(start=offset,end=end,utf16_start=len(text[:offset].encode('utf-16-le'))//2,utf16_end=len(text[:end].encode('utf-16-le'))//2,text=fragment,sha256=sha(fragment.encode()),tokens=len(tokens)))
                offset=end
            vector=normalized(torch.stack(vectors).sum(dim=0))
            texts.append(dict(key=item['key'],sha256=sha(text.encode()),chunks=chunks,vector=vector.tolist()))
        for item in request['images']:
            p=folder/item['filename']
            if p.parent!=folder or p.is_symlink():raise ValueError('private image path')
            content=p.read_bytes()
            if not content or len(content)>8000000 or sha(content)!=item['sha256']:raise ValueError('image bytes')
            with warnings.catch_warnings():
                warnings.simplefilter('error',Image.DecompressionBombWarning)
                with Image.open(p) as source:
                    if source.format not in ['PNG','JPEG','WEBP'] or getattr(source,'n_frames',1)!=1 or source.width*source.height>16000000 or max(source.size)>10000:raise ValueError('single-frame PNG/JPEG/WebP limit')
                    source.verify()
                with Image.open(p) as source:
                    source.load();image=ImageOps.exif_transpose(source).convert('RGB');size=list(image.size)
            batch=processor(images=[image],return_tensors='pt');vector=normalized(model.get_image_features(**batch).pooler_output)[0]
            image_rows.append(dict(key=item['key'],sha256=item['sha256'],size=size,vector=vector.tolist()))
    result=dict(input_sha256=sha(json.dumps(request,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()),model_revision=lock['revision'],versions=versions,device='cpu',threads=4,ended=True,texts=texts,images=image_rows,logit_scale=float(model.logit_scale.exp()),logit_bias=float(model.logit_bias),load_seconds=loaded-started,total_seconds=time.monotonic()-started)
    Path(output_path).write_text(json.dumps(result,ensure_ascii=False,allow_nan=False,separators=(',',':')))

if __name__=='__main__':main(sys.argv[1],sys.argv[2])
