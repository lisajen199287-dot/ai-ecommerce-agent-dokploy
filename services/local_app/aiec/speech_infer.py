"""One isolated synchronous eSpeak NG render; no playback or network access.

ABI: espeak-ng 1.52.0 src/include/espeak-ng/speak_lib.h (API revision 12).
"""
import base64
import ctypes
import io
import json
import sys
import wave

from .speech_runtime import descriptor,validate_text,sha,MAX_WAVE


def synthesize(payload):
    if not isinstance(payload,dict) or set(payload)!={'text','runtime'}:raise ValueError('Unknown speech input')
    text=payload['text'];validate_text(text);expected=payload['runtime'];runtime=descriptor(expected['library'],expected['data_dir'])
    if expected!=runtime or sys.byteorder!='little':raise ValueError('Speech runtime changed')
    lib=ctypes.CDLL(runtime['library']);lib.espeak_Info.argtypes=[ctypes.POINTER(ctypes.c_char_p)];lib.espeak_Info.restype=ctypes.c_char_p
    path=ctypes.c_char_p()
    if lib.espeak_Info(ctypes.byref(path)).decode('ascii')!=runtime['version']:raise ValueError('Unsupported speech ABI version')
    lib.espeak_Initialize.argtypes=[ctypes.c_int,ctypes.c_int,ctypes.c_char_p,ctypes.c_int];lib.espeak_Initialize.restype=ctypes.c_int
    rate=lib.espeak_Initialize(2,0,str(__import__('pathlib').Path(runtime['data_dir']).parent).encode(),0x8000)
    if not 8000<=rate<=48000:raise ValueError('Speech initialization failed')
    pcm=bytearray();overflow=False
    callback_type=ctypes.CFUNCTYPE(ctypes.c_int,ctypes.POINTER(ctypes.c_short),ctypes.c_int,ctypes.c_void_p)
    @callback_type
    def collect(samples,count,events):
        nonlocal overflow
        if count<0 or count>rate or len(pcm)+2*count>MAX_WAVE-44 or len(pcm)+2*count>rate*90*2:overflow=True;return 1
        if samples and count:pcm.extend(ctypes.string_at(samples,2*count))
        return 0
    lib.espeak_SetSynthCallback.argtypes=[callback_type];lib.espeak_SetSynthCallback.restype=None;lib.espeak_SetSynthCallback(collect)
    lib.espeak_SetVoiceByName.argtypes=[ctypes.c_char_p];lib.espeak_SetVoiceByName.restype=ctypes.c_int
    lib.espeak_SetParameter.argtypes=[ctypes.c_int,ctypes.c_int,ctypes.c_int];lib.espeak_SetParameter.restype=ctypes.c_int
    if lib.espeak_SetVoiceByName(runtime['voice'].encode())!=0 or lib.espeak_SetParameter(1,runtime['rate'],0)!=0:raise ValueError('Fixed speech voice unavailable')
    lib.espeak_Synth.argtypes=[ctypes.c_void_p,ctypes.c_size_t,ctypes.c_uint,ctypes.c_int,ctypes.c_uint,ctypes.c_uint,ctypes.POINTER(ctypes.c_uint),ctypes.c_void_p];lib.espeak_Synth.restype=ctypes.c_int
    raw=text.encode('utf-8')+b'\0';buffer=ctypes.create_string_buffer(raw);identifier=ctypes.c_uint()
    # Plain UTF-8 only: SSML/phoneme flags are deliberately absent.
    result=lib.espeak_Synth(buffer,len(raw),0,1,0,1,ctypes.byref(identifier),None)
    lib.espeak_Terminate.argtypes=[];lib.espeak_Terminate.restype=ctypes.c_int;lib.espeak_Terminate()
    if result!=0 or overflow or not pcm or not any(pcm):raise ValueError('Incomplete speech output')
    out=io.BytesIO()
    with wave.open(out,'wb') as wav:wav.setnchannels(1);wav.setsampwidth(2);wav.setframerate(rate);wav.writeframes(bytes(pcm))
    content=out.getvalue()
    if descriptor(runtime['library'],runtime['data_dir'])!=runtime:raise ValueError('Speech runtime changed during rendering')
    return dict(runtime=runtime,source_text_sha256=sha(text.encode()),sample_rate=rate,frames=len(pcm)//2,channels=1,sample_width=2,codec='pcm_s16le',wave_base64=base64.b64encode(content).decode('ascii'),wave_sha256=sha(content))


def main():
    raw=sys.stdin.buffer.read(20001)
    if len(raw)>20000:raise ValueError('Speech input too large')
    value=synthesize(json.loads(raw));sys.stdout.write(json.dumps(value,ensure_ascii=False,separators=(',',':')))


if __name__=='__main__':main()
