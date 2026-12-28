"""Pinned operator font resources and Unicode coverage; no host fallback."""
from io import BytesIO
import functools
import hashlib
import importlib.metadata
import json
from pathlib import Path
from fontTools.ttLib import TTFont
from PIL import ImageFont,features
from .store import Failure

ROOT=Path(__file__).resolve().parents[3]
LOCK=json.loads((ROOT/'experiments/creative-runtime/font-lock.json').read_text())


@functools.lru_cache(maxsize=8)
def coverage(data,index):
    with TTFont(BytesIO(data),fontNumber=index,lazy=True) as font:
        return frozenset(font.getBestCmap() or {})


class FontResources:
    def __init__(self,path):self.path=Path(path).absolute() if path else None

    def load(self):
        if self.path is None:raise Failure(503,'固定排版字体资源尚未配置，输入保留。','capability_unverified')
        actual={name:importlib.metadata.version(name) for name in LOCK['runtime_versions']}
        linked={name:features.version(name) for name in LOCK['linked_versions']}
        if actual!=LOCK['runtime_versions'] or linked!=LOCK['linked_versions']:raise Failure(503,'排版运行库版本与固定协议不同。','capability_unverified')
        result={}
        try:
            marker=self.path/'font-lock.json'
            if marker.is_symlink() or json.loads(marker.read_text())!=LOCK:raise ValueError('font resource manifest differs')
            for entry in LOCK['fonts']:
                for filename,sha in [(entry['filename'],entry['sha256']),(entry['license_file'],entry['license_sha256'])]:
                    file=self.path/filename
                    if file.is_symlink() or not file.is_file() or file.resolve().parent!=self.path.resolve():raise ValueError('font resource path invalid')
                    data=file.read_bytes()
                    if hashlib.sha256(data).hexdigest()!=sha:raise ValueError('font resource checksum differs')
                    if filename==entry['filename']:
                        if len(data)!=entry['bytes']:raise ValueError('font resource size differs')
                        result[entry['id']]=data
        except (OSError,ValueError,KeyError,RecursionError):raise Failure(503,'固定字体、许可文件或资源清单缺失或摘要不同。','capability_unverified') from None
        return result

    def configured(self):
        if self.path is None:return False
        try:self.load()
        except Failure as error:raise RuntimeError(error.detail) from None
        return True

    @staticmethod
    def face(language):
        language=language.lower()
        if language=='ja' or language.startswith('ja-'):return 0
        if language=='ko' or language.startswith('ko-'):return 1
        if language=='zh-hk' or language.startswith('zh-hant-hk'):return 4
        if language.startswith('zh-hant') or language in ['zh-tw','zh-mo']:return 3
        return 2


class FontSet:
    def __init__(self,data,language):
        self.data=data;self.index=FontResources.face(language);self.cjk=coverage(data['cjk'],self.index);self.emoji=coverage(data['emoji'],0);self.fonts={}

    def font(self,size,emoji=False):
        key=(size,emoji)
        if key not in self.fonts:self.fonts[key]=ImageFont.truetype(BytesIO(self.data['emoji' if emoji else 'cjk']),109 if emoji else size,index=0 if emoji else self.index,layout_engine=ImageFont.Layout.RAQM)
        return self.fonts[key]

    def kind(self,cluster):
        if cluster in ['\n','\r','\r\n']:return 'newline'
        significant=[ord(c) for c in cluster if ord(c) not in [0xfe0e,0xfe0f,0x200d]]
        if not significant:raise Failure(422,'文案包含没有可见文字的独立格式字符，请核对后另存。')
        use_emoji=all(c in self.emoji for c in significant) and ('\ufe0f' in cluster or not all(c in self.cjk for c in significant))
        if use_emoji:
            font=self.font(109,True)
            if any(c in cluster for c in ['\u200d']) and font.getlength(cluster)>font.getlength('😀')*1.5:raise Failure(422,'固定字体不支持该组合表情，请核对文案后另存。')
            return 'emoji'
        if all(c in self.cjk for c in significant):return 'cjk'
        missing=next(c for c in significant if c not in self.cjk)
        raise Failure(422,f'固定字体缺少字形U+{missing:04X}，没有用方框或删字替代；请另存文案或补充字体资源。')
