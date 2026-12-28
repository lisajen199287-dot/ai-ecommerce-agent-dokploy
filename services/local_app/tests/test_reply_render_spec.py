"""Synthetic protocol/selection regression; no real speech generation or model call."""
import base64
import io
import unittest
import wave
from aiec.speech_runtime import validate_receipt,sha
from aiec.reply_delivery_spec import formats,text_for,IMAGE_NOTICE
from aiec.store import Failure


class ReplyRenderSpecTests(unittest.TestCase):
    def test_unknown_preference_preserves_requested_forms_not_fabricated_choice(self):
        cap=dict(formats=['text','image','voice'],image_types=['image/webp'],voice_types=['audio/wav']);selected,reasons=formats(['text','image','voice'],cap,None,'image/webp',True,False);self.assertEqual(selected,['text','image','voice']);self.assertIn('偏好未知',reasons[0]);self.assertEqual(text_for('Original wording',selected),'Original wording\n\n'+IMAGE_NOTICE)
    def test_explicit_preference_selects_known_form_and_unsupported_fallback_is_explicit(self):
        cap=dict(formats=['text','image','voice'],image_types=['image/webp'],voice_types=['audio/wav']);self.assertEqual(formats(['text','image','voice'],cap,['voice'],'image/webp',True,False)[0],['voice']);cap['formats']=['text'];self.assertEqual(formats(['image','voice'],cap,None,'image/webp',True,True)[0],['text'])
        with self.assertRaises(Failure):formats(['text','voice'],cap,None,None,True,False)
    def test_missing_renderer_or_unknown_image_does_not_invent_media(self):
        cap=dict(formats=['text','image','voice'],image_types=['image/png'],voice_types=['audio/wav']);selected,reasons=formats(['image','voice'],cap,None,None,False,True);self.assertEqual(selected,['text']);self.assertEqual(len(reasons),3)
        with self.assertRaises(Failure):formats(['voice'],dict(cap,formats=['voice']),None,None,False,True)
    def test_wave_receipt_binds_full_text_runtime_and_exact_bytes(self):
        out=io.BytesIO()
        with wave.open(out,'wb') as w:w.setnchannels(1);w.setsampwidth(2);w.setframerate(22050);w.writeframes(b'\x02\x00'*100)
        raw=out.getvalue();runtime=dict(method='explicit_test_double_not_speech');v=dict(runtime=runtime,source_text_sha256=sha(b'Original'),sample_rate=22050,frames=100,channels=1,sample_width=2,codec='pcm_s16le',wave_base64=base64.b64encode(raw).decode(),wave_sha256=sha(raw));self.assertEqual(validate_receipt(v,'Original',runtime),raw)
        for bad in [dict(v,source_text_sha256=sha(b'Other')),dict(v,frames=101),dict(v,wave_base64=base64.b64encode(raw+b'extra').decode()),dict(v,runtime={}),dict(v,codec='pretend_mp3'),dict(v,channels=True),dict(v,wave_base64=base64.b64encode(raw+b'extra').decode(),wave_sha256=sha(raw+b'extra'))]:
            with self.assertRaises(Failure):validate_receipt(bad,'Original',runtime)
