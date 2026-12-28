"""One bounded image inference process, serialized across workers sharing model assets."""
import fcntl
import json
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import time
from .image_codec import MAX_OUTPUT_BYTES
from .store import Failure, digest, encode, now

RUNNER = Path(__file__).with_name('image_infer.py')


class ImageRunner:
    def __init__(self, python=None, assets=None, timeout=90):
        if python is None and assets is None:
            python = os.environ.get('AIEC_IMAGE_PYTHON')
            assets = os.environ.get('AIEC_IMAGE_ASSETS_DIR')
        self.python, self.assets, self.timeout = python, assets, timeout

    def configured(self):
        if not self.python and not self.assets: return False
        if not self.python or not self.assets or not Path(self.python).is_file():
            raise RuntimeError('Both image Python and fixed asset directory are required')
        from .images import LOCK
        for name, expected in [('model.onnx', LOCK['sha256']), ('preprocessor_config.json', LOCK['processor_sha256'])]:
            p=Path(self.assets)/name
            if p.is_symlink() or not p.is_file() or digest(p.read_bytes())!=expected:
                raise RuntimeError('Fixed image assets are unavailable or have changed')
        return True

    def run(self,value,check):
        if not self.configured():
            raise Failure(503,'本地图片模型环境未配置，原任务可在配置后重试。','capability_unverified')
        from .images import runtime_definition
        if value['model']['definition']!=runtime_definition():
            raise Failure(409,'固定图片模型实现已改变，未自动替换。','version_conflict')
        # The asset directory is operator-controlled; the request never chooses a path.
        descriptor=os.open(Path(self.assets)/'.aiec-inference.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
        with os.fdopen(descriptor,'a+b') as lock:
            waiting=time.monotonic()
            while True:
                check()
                try: fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);break
                except BlockingIOError:
                    if time.monotonic()-waiting>self.timeout:raise Failure(503,'本机模型正被另一任务使用，未并发占用模型内存。','capability_unverified')
                    time.sleep(.1)
            with tempfile.TemporaryDirectory(prefix='aiec-image-') as directory:
                folder=Path(directory);os.chmod(folder,0o700);source=folder/'source';source.write_bytes(value['content']);source.chmod(0o600)
                model=value['model']['definition'];request=folder/'request.json'
                request.write_text(encode(dict(assets=str(Path(self.assets).absolute()),source=str(source),source_sha256=digest(value['content']),lock=model['lock'],versions=model['runtime_versions'])));request.chmod(0o600)
                environment=dict(PATH=os.environ.get('PATH',''),LANG='C.UTF-8',OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1',MALLOC_ARENA_MAX='2')
                started_at=now();started=time.monotonic()
                process=subprocess.Popen([str(self.python),str(RUNNER),str(request),str(folder)],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,env=environment,start_new_session=True)
                try:
                    while process.poll() is None:
                        check()
                        if time.monotonic()-started>self.timeout:raise Failure(504,'本次图片模型超过90秒，未发布产物。','upstream_timeout')
                        time.sleep(.1)
                    check();sizes={'transparent.png':MAX_OUTPUT_BYTES,'alpha.png':MAX_OUTPUT_BYTES,'observation.json':65536}
                    if process.returncode or any(not (folder/n).is_file() or (folder/n).is_symlink() or (folder/n).stat().st_size>limit for n,limit in sizes.items()):
                        raise Failure(502,'固定图片模型运行失败或产物超限，原输入已保留；没有切换云服务或其他模型。','internal_error')
                    return dict(transparent=(folder/'transparent.png').read_bytes(),alpha=(folder/'alpha.png').read_bytes(),observation=json.loads((folder/'observation.json').read_text()),started_at=started_at)
                finally:
                    # Only terminate children created by this invocation; no unrelated process is touched.
                    try:os.killpg(process.pid,signal.SIGTERM)
                    except ProcessLookupError:pass
                    try:process.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        try:os.killpg(process.pid,signal.SIGKILL)
                        except ProcessLookupError:pass
                        process.wait()
