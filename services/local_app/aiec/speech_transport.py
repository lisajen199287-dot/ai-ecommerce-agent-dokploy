"""Bounded isolated speech process with parent permission/cancellation checks."""
from pathlib import Path
import json
import os
import subprocess
import tempfile
import time

from .speech_runtime import descriptor,validate_text,validate_receipt,MAX_WAVE
from .store import Failure


class PinnedSpeechProcess:
    def __init__(self,python=None,library=None,data_dir=None):self.python,self.library,self.data_dir=python,library,data_dir
    @property
    def configured(self):return all([self.python,self.library,self.data_dir])
    def describe(self):
        if not self.configured:raise Failure(503,'本机语音渲染尚未配置，文字回退需明确规则。','capability_unverified')
        return descriptor(self.library,self.data_dir,self.python)
    def render(self,text,check):
        validate_text(text);runtime=self.describe();check();root=Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory(prefix='aiec-speech-') as folder:
            outpath=Path(folder)/'response';errpath=Path(folder)/'error'
            with outpath.open('wb') as out,errpath.open('wb') as err:
                process=subprocess.Popen([str(self.python),'-m','aiec.speech_infer'],cwd=root,env=dict(os.environ,PYTHONPATH=str(root)),stdin=subprocess.PIPE,stdout=out,stderr=err)
                try:
                    process.stdin.write(json.dumps(dict(text=text,runtime=runtime),ensure_ascii=False).encode());process.stdin.close();deadline=time.monotonic()+30
                    while process.poll() is None:
                        check()
                        if time.monotonic()>deadline or outpath.stat().st_size>2*MAX_WAVE or errpath.stat().st_size>65536:raise Failure(503,'固定语音处理超时或输出超限，未补造媒体。','capability_unverified')
                        time.sleep(.1)
                    check()
                    if process.returncode!=0:raise Failure(503,'固定语音处理未完成，原任务保留失败，未补造媒体。','capability_unverified')
                finally:
                    if process.poll() is None:process.terminate();process.wait(timeout=5)
            if self.describe()!=runtime:raise Failure(409,'语音处理期间固定库或数据变化，未沿用旧引擎。','version_conflict')
            try:value=json.loads(outpath.read_bytes())
            except (ValueError,UnicodeError,RecursionError):raise Failure(502,'固定语音响应协议无效，未发布媒体。','internal_error') from None
            raw=validate_receipt(value,text,runtime)
            return dict(receipt={k:v for k,v in value.items() if k!='wave_base64'},content=raw)
