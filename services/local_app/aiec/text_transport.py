"""Bounded serialized inference, using only operator-specified fixed local assets."""
import fcntl
import json
import math
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import time
from .store import Failure,digest,encode

RUNNER=Path(__file__).with_name('text_infer.py')


class PinnedTextProcess:
    def __init__(self,python=None,assets=None,timeout=150):self.python,self.assets,self.timeout=python,assets,timeout

    def configured(self):
        if not self.python and not self.assets:return False
        if not self.python or not self.assets or not Path(self.python).is_file():raise RuntimeError('Text Python and fixed model directory are both required')
        from .selling_points import LOCK
        for item in LOCK['files']:
            p=Path(self.assets)/item['file']
            if p.is_symlink() or not p.is_file() or p.stat().st_size!=item['bytes'] or digest(p.read_bytes())!=item['sha256']:raise RuntimeError('Pinned local text assets changed or unavailable')
        from .selling_points import VERSIONS
        code='import importlib.metadata,json;print(json.dumps({n:importlib.metadata.version(n) for n in '+repr(list(VERSIONS))+'}))'
        try:
            version_check=subprocess.run([str(self.python),'-I','-c',code],capture_output=True,text=True,timeout=15)
            if version_check.returncode or json.loads(version_check.stdout)!=VERSIONS:raise ValueError('Text dependency versions differ')
        except (OSError,ValueError,subprocess.TimeoutExpired):raise RuntimeError('Pinned text inference dependency environment unavailable; inspect the operator setup') from None
        return True

    def run(self,text,definition,check):
        if not self.configured():raise Failure(503,'本地文本大模型未配置，原任务可保留后重试。','capability_unverified')
        from .selling_points import LOCK,VERSIONS
        if definition['lock']!=LOCK or definition['runtime_versions']!=VERSIONS:raise Failure(409,'固定文本模型实现已改变，未自动切换。','version_conflict')
        if not isinstance(text,str) or len(text.encode())>262144:raise Failure(413,'固定模型输入超过本机文本上限，未截断。')
        descriptor=os.open(Path(self.assets)/'.aiec-text-inference.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
        with os.fdopen(descriptor,'a+b') as lock:
            waiting=time.monotonic()
            while True:
                check()
                try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);break
                except BlockingIOError:
                    if time.monotonic()-waiting>self.timeout:raise Failure(503,'本机文本模型忙，未并发占用模型内存。','capability_unverified')
                    time.sleep(.1)
            with tempfile.TemporaryDirectory(prefix='aiec-text-') as directory:
                folder=Path(directory);folder.chmod(0o700);request=folder/'request.json'
                request.write_text(encode(dict(assets=str(Path(self.assets).absolute()),text=text,prompt=definition['prompt'],lock=definition['lock'],versions=definition['runtime_versions'])));request.chmod(0o600)
                environment=dict(PATH=os.environ.get('PATH',''),LANG='C.UTF-8',OMP_NUM_THREADS='8',MKL_NUM_THREADS='8',OPENBLAS_NUM_THREADS='1',MALLOC_ARENA_MAX='2')
                process=subprocess.Popen([str(self.python),str(RUNNER),str(request),str(folder)],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,env=environment,start_new_session=True);started=time.monotonic()
                try:
                    while process.poll() is None:
                        check()
                        if time.monotonic()-started>self.timeout:raise Failure(504,'文本模型超过150秒，未发布本次结果。','upstream_timeout')
                        time.sleep(.1)
                    check();p=folder/'response.json'
                    error=folder/'error.json'
                    if process.returncode==2 and error.is_file() and not error.is_symlink() and error.stat().st_size<1024:
                        try:issue=json.loads(error.read_text())
                        except (ValueError,UnicodeDecodeError,RecursionError):raise Failure(502,'模型错误记录不是完整JSON，未发布本次结果。','internal_error') from None
                        if not isinstance(issue,dict):raise Failure(502,'模型错误记录类型无效，未发布本次结果。','internal_error')
                        if issue.get('code')=='input_tokens_exceeded' and type(issue.get('input_tokens')) is int and issue['input_tokens']>4096 and issue.get('limit')==4096:raise Failure(422,'固定文本输入分词后超过4096 token，请精简后重新提交；原文未截断，未发布新结果。')
                    if process.returncode or p.is_symlink() or not p.is_file() or p.stat().st_size>65536:raise Failure(502,'固定文本模型失败、输入token过长或输出超限，原输入与旧产物已保留。','internal_error')
                    try:result=json.loads(p.read_text())
                    except (ValueError,UnicodeDecodeError,RecursionError):raise Failure(502,'模型响应不是完整JSON，未发布本次结果。','internal_error') from None
                    if not isinstance(result,dict) or not isinstance(result.get('raw'),str) or result.get('source_sha256')!=digest(text.encode()) or result.get('model_revision')!=definition['lock']['revision'] or result.get('versions')!=definition['runtime_versions'] or result.get('device')!='cpu' or result.get('ended') is not True:raise Failure(502,'模型响应依据不匹配或输出被截断，未发布本次结果。','internal_error')
                    validate_receipt(result,text,definition)
                    return result
                finally:
                    try:os.killpg(process.pid,signal.SIGTERM)
                    except ProcessLookupError:pass
                    try:process.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        try:os.killpg(process.pid,signal.SIGKILL)
                        except ProcessLookupError:pass
                        process.wait()


def validate_receipt(result,text,definition):
    if not isinstance(result,dict) or not isinstance(result.get('raw'),str) or result.get('source_sha256')!=digest(text.encode()) or result.get('model_revision')!=definition['lock']['revision'] or result.get('versions')!=definition['runtime_versions'] or result.get('device')!='cpu' or result.get('threads')!=8 or result.get('ended') is not True:
        raise Failure(502,'模型响应与固定输入、模型或完整结束依据不同。','internal_error')
    for key,maximum in [('input_tokens',4096),('output_tokens',512)]:
        if type(result.get(key)) is not int or not 1<=result[key]<=maximum:raise Failure(502,'模型token记录无效，未发布结果。','internal_error')
    for key in ['load_seconds','total_seconds']:
        if type(result.get(key)) not in [int,float] or not math.isfinite(result[key]) or result[key]<0:raise Failure(502,'模型计时记录无效，未发布结果。','internal_error')
    return result['raw']
