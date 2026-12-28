"""Serialized cancellable process boundary; never imports model libraries in API."""
import fcntl
import json
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import time
from .content_features import LOCK,VERSIONS,validate
from .store import Failure,digest,encode

class ContentEncoder:
    def __init__(self,python=None,assets=None,timeout=180):self.python,self.assets,self.timeout=python,assets,timeout
    def configured(self):
        if not self.python and not self.assets:return False
        if not self.python or not self.assets or not Path(self.python).is_file():raise RuntimeError('Content Python and model assets are both required')
        for item in LOCK['files']:
            p=Path(self.assets)/item['file']
            if p.is_symlink() or not p.is_file() or p.stat().st_size!=item['bytes'] or digest(p.read_bytes())!=item['sha256']:raise RuntimeError('Pinned content model assets differ')
        code='import importlib.metadata,json;print(json.dumps({n:importlib.metadata.version(n) for n in '+repr(list(VERSIONS))+'}))'
        try:
            r=subprocess.run([str(self.python),'-I','-c',code],capture_output=True,text=True,timeout=15)
            if r.returncode or json.loads(r.stdout)!=VERSIONS:raise ValueError()
        except (OSError,ValueError,subprocess.TimeoutExpired):raise RuntimeError('Pinned content model dependency environment differs') from None
        return True
    def run(self,texts,images,check):
        if not self.configured():raise Failure(503,'图文模型未配置，固定任务和原输入已保留。','capability_unverified')
        if not 1<=len(texts)<=31 or not 1<=len(images)<=30 or sum(len(v['text'].encode()) for v in texts)>65536 or sum(len(v['content']) for v in images)>32000000:raise Failure(413,'本机图文提取最多30商品、64KiB文字及32MB图片，未截断。')
        fd=os.open(Path(self.assets)/'.aiec-content-inference.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'a+b') as lock:
            started=time.monotonic()
            while True:
                check()
                try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);break
                except BlockingIOError:
                    if time.monotonic()-started>self.timeout:raise Failure(503,'本机图文模型忙，未并发加载。','capability_unverified')
                    time.sleep(.1)
            with tempfile.TemporaryDirectory(prefix='aiec-content-') as directory:
                folder=Path(directory);folder.chmod(0o700);request=dict(assets=str(Path(self.assets).absolute()),texts=texts,images=[])
                for index,item in enumerate(images):
                    filename=str(index)+'.image';p=folder/filename;p.write_bytes(item['content']);p.chmod(0o600);request['images'].append(dict(key=item['key'],filename=filename,sha256=digest(item['content'])))
                source=folder/'request.json';source.write_text(encode(request));source.chmod(0o600)
                env=dict(PATH=os.environ.get('PATH',''),LANG='C.UTF-8',OMP_NUM_THREADS='4',MKL_NUM_THREADS='4',OPENBLAS_NUM_THREADS='1',MALLOC_ARENA_MAX='2',HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1')
                process=subprocess.Popen([str(self.python),str(Path(__file__).with_name('content_infer.py')),str(source),str(folder/'response.json')],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,env=env,start_new_session=True);started=time.monotonic()
                try:
                    while process.poll() is None:
                        check()
                        if time.monotonic()-started>self.timeout:raise Failure(504,'图文编码超过本机时限，未发布部分结果。','upstream_timeout')
                        time.sleep(.1)
                    check();output=folder/'response.json'
                    if process.returncode or output.is_symlink() or not output.is_file() or output.stat().st_size>8000000:raise Failure(502,'图文编码失败、图片无效或结果超限；原输入已保留。','internal_error')
                    try:result=json.loads(output.read_text())
                    except (ValueError,UnicodeDecodeError,RecursionError):raise Failure(502,'图文编码结果不是完整JSON。','internal_error') from None
                    validate(result,request)
                    return dict(receipt=result,request=request)
                finally:
                    try:os.killpg(process.pid,signal.SIGTERM)
                    except ProcessLookupError:pass
                    try:process.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        try:os.killpg(process.pid,signal.SIGKILL)
                        except ProcessLookupError:pass
                        process.wait()
