"""Fingerprint and validate the optional existing offline speech renderer."""
from pathlib import Path
import base64
import hashlib
import io
import json
import platform
import sys
import wave

from .store import Failure

MAX_TEXT=800
MAX_WAVE=3*1024*1024
METHOD='espeak_ng_fixed_en_pcm_v1'


def sha(raw):return hashlib.sha256(raw).hexdigest()


def descriptor(library,data,python=None):
    try:
        lib=Path(library).resolve(strict=True);root=Path(data).resolve(strict=True);interpreter=Path(python or sys.executable).resolve(strict=True)
        if not lib.is_file() or not root.is_dir() or not all((root/n).is_file() for n in ['phondata','phonindex','phontab']):raise ValueError('Missing renderer data')
        if not 1<=lib.stat().st_size<=32*1024*1024 or not interpreter.is_file() or not 1<=interpreter.stat().st_size<=128*1024*1024:raise ValueError('Renderer library bounds')
        files={};size=0
        for p in sorted(root.rglob('*')):
            if not p.is_file():continue
            if not p.resolve().is_relative_to(root) or p.stat().st_size>32*1024*1024:raise ValueError('Renderer data bounds')
            size+=p.stat().st_size
            if size>128*1024*1024 or len(files)>=4096:raise ValueError('Renderer data bounds')
            files[p.relative_to(root).as_posix()]=sha(p.read_bytes())
        if not files:raise ValueError('Empty renderer data')
        source={n:sha(Path(__file__).with_name(n).read_bytes()) for n in ['speech_runtime.py','speech_infer.py','speech_transport.py']}
        return dict(method=METHOD,library=str(lib),library_sha256=sha(lib.read_bytes()),version='1.52.0',python_executable=str(interpreter),python_sha256=sha(interpreter.read_bytes()),python_version=platform.python_version(),data_dir=str(root),data_manifest_sha256=sha(json.dumps(files,sort_keys=True,separators=(',',':')).encode()),data_files=len(files),data_bytes=size,voice='en',rate=175,encoding='utf-8',maximum_characters=MAX_TEXT,maximum_wave_bytes=MAX_WAVE,source_sha256=source,neural_model=False,network=False,quality_pass=False)
    except (OSError,ValueError,TypeError,RuntimeError):raise Failure(503,'固定本机语音库或数据未核验，未用音调或模板冒充语音。','capability_unverified') from None


def validate_text(text):
    if not isinstance(text,str) or not 1<=len(text.strip())<=MAX_TEXT or any(ord(c)<32 and c not in '\n\t' or 0xd800<=ord(c)<=0xdfff for c in text):raise Failure(422,'固定语音输入需1至800字符的完整正文；超限不截断。')


def validate_receipt(value,text,runtime):
    validate_text(text)
    keys={'runtime','source_text_sha256','sample_rate','frames','channels','sample_width','codec','wave_base64','wave_sha256'}
    try:
        if not isinstance(value,dict) or set(value)!=keys or value['runtime']!=runtime or value['source_text_sha256']!=sha(text.encode()):raise ValueError('Speech source mismatch')
        if any(type(value[k]) is not int for k in ['channels','sample_width','sample_rate','frames']):raise ValueError('Speech numeric protocol mismatch')
        if value['channels']!=1 or value['sample_width']!=2 or value['codec']!='pcm_s16le' or not isinstance(value['wave_base64'],str) or len(value['wave_base64'])>4*MAX_WAVE//3+4:raise ValueError('Speech protocol mismatch')
        raw=base64.b64decode(value['wave_base64'],validate=True)
        if not 44<len(raw)<=MAX_WAVE or sha(raw)!=value['wave_sha256']:raise ValueError('Speech bytes mismatch')
        with wave.open(io.BytesIO(raw),'rb') as wav:
            rate,frames=wav.getframerate(),wav.getnframes();pcm=wav.readframes(frames+1)
            if wav.getcomptype()!='NONE' or wav.getnchannels()!=1 or wav.getsampwidth()!=2 or rate!=value['sample_rate'] or frames!=value['frames'] or not 8000<=rate<=48000 or not 0<frames<=rate*90 or len(pcm)!=2*frames or len(raw)!=44+len(pcm) or not any(pcm):raise ValueError('Speech waveform mismatch')
        return raw
    except (ValueError,TypeError,KeyError,OverflowError,wave.Error,EOFError):raise Failure(502,'语音响应的原文、固定引擎或WAV字节未核验，未发布媒体。','internal_error') from None
