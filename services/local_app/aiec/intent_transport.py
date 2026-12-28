"""Serialized cancellable process boundary; never imports model libraries in API."""
import fcntl
import json
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import time
from .intent_features import LOCK,VERSIONS,validate
from .store import Failure,digest,encode

class IntentEncoder:
    def __init__(self,python=None,assets=None,timeout=180):self.python,self.assets,self.timeout=python,assets,timeout
    def configured(self):
        if not self.python and not self.assets:return False
        if not self.python or not self.assets or not Path(self.python).is_file():raise RuntimeError('Intent Python and model assets are both required')
        for item in LOCK['files']:
            p=Path(self.assets)/item['file']
            if p.is_symlink() or not p.is_file() or p.stat().st_size!=item['bytes'] or digest(p.read_bytes())!=item['sha256']:raise RuntimeError('Pinned intent model assets differ')
        code='import importlib.metadata,json;print(json.dumps({n:importlib.metadata.version(n) for n in '+repr(list(VERSIONS))+'}))'
        try:
            r=subprocess.run([str(self.python),'-I','-c',code],capture_output=True,text=True,timeout=15)
            if r.returncode or json.loads(r.stdout)!=VERSIONS:raise ValueError()
        except (OSError,ValueError,subprocess.TimeoutExpired):raise RuntimeError('Pinned intent model dependency environment differs') from None
        return True
    def run(self,source,check):
        if not self.configured():raise Failure(503,'意图模型未配置，固定任务和原输入已保留。','capability_unverified')
        if not isinstance(source,dict) or len(encode(source).encode())>131072:raise Failure(413,'每次最多100条完整公开消息和64KiB原文，未截断。')
        fd=os.open(Path(self.assets)/'.aiec-intent-inference.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'a+b') as lock:
            started=time.monotonic()
            while True:
                check()
                try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);break
                except BlockingIOError:
                    if time.monotonic()-started>self.timeout:raise Failure(503,'本机意图模型忙，未并发加载。','capability_unverified')
                    time.sleep(.1)
            with tempfile.TemporaryDirectory(prefix='aiec-intent-') as directory:
                folder=Path(directory);folder.chmod(0o700);request=dict(assets=str(Path(self.assets).absolute()),source=source)
                source=folder/'request.json';source.write_text(encode(request));source.chmod(0o600)
                env=dict(PATH=os.environ.get('PATH',''),LANG='C.UTF-8',OMP_NUM_THREADS='4',MKL_NUM_THREADS='4',OPENBLAS_NUM_THREADS='1',MALLOC_ARENA_MAX='2',HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',HF_HUB_DISABLE_TELEMETRY='1',TOKENIZERS_PARALLELISM='false',CUDA_VISIBLE_DEVICES='')
                process=subprocess.Popen([str(self.python),str(Path(__file__).with_name('intent_infer.py')),str(source),str(folder/'response.json')],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,env=env,start_new_session=True);started=time.monotonic()
                try:
                    while process.poll() is None:
                        check()
                        if time.monotonic()-started>self.timeout:raise Failure(504,'意图编码超过本机时限，未发布部分结果。','upstream_timeout')
                        time.sleep(.1)
                    check();output=folder/'response.json'
                    error=folder/'error.json'
                    if process.returncode==2 and error.is_file() and not error.is_symlink() and error.stat().st_size<1024:
                        try:issue=json.loads(error.read_text())
                        except (ValueError,UnicodeDecodeError,RecursionError):issue=None
                        if isinstance(issue,dict) and issue.get('code')=='context_tokens_exceeded' and type(issue.get('input_tokens')) is int and issue['input_tokens']>512 and issue.get('limit')==512:raise Failure(422,'完整公开上下文超出固定模型512 token容量；未截取原话，请选择更短的明确上下文。')
                    if process.returncode or output.is_symlink() or not output.is_file() or output.stat().st_size>16000000:raise Failure(502,'意图编码失败、原文或模型回执无效或结果超限；原输入已保留。','internal_error')
                    try:result=json.loads(output.read_text())
                    except (ValueError,UnicodeDecodeError,RecursionError):raise Failure(502,'意图编码结果不是完整JSON。','internal_error') from None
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
