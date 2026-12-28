import copy
from io import BytesIO
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from PIL import Image,ImageDraw
from aiec.creative_render import render,TextLayout
from aiec.font_resources import FontResources,FontSet
from aiec.image_codec import png
from aiec.store import Failure

ASSETS=Path(os.environ['AIEC_TEST_CREATIVE_FONTS']) if os.environ.get('AIEC_TEST_CREATIVE_FONTS') else None


class CreativeRenderTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(ASSETS,'Pass explicit verified creative font resources; do not skip required rendering checks')
        self.data=FontResources(ASSETS).load();self.layout=dict(format='aiec-template-v1',canvas=dict(width=200,height=200,background='#FFFFFF'),layers=[
            dict(id='subject',kind='subject',x=20,y=20,width=80,height=80),
            dict(id='headline',kind='text',role='headline',x=110,y=20,width=80,height=50,font_size=14,color='#000000',align='left'),
            dict(id='body',kind='text',role='body',x=110,y=80,width=80,height=60,font_size=12,color='#000000',align='left'),
            dict(id='cta',kind='text',role='cta',x=110,y=145,width=80,height=40,font_size=10,color='#000000',align='center')])
        self.copy=dict(language='en',headline='Cup',body='304 steel.',cta='View')
        image=Image.new('RGBA',(100,50));ImageDraw.Draw(image).rectangle((0,0,49,49),fill=(255,0,0,255));self.subject=png(image)

    def test_actual_png_has_exact_canvas_and_alpha_subject_fit_without_source_metadata(self):
        result=render(self.layout,self.copy,self.subject,self.data);self.assertEqual(result['dimensions'],dict(width=200,height=200));self.assertEqual(result['placements'][0],dict(layer_id='subject',kind='subject',x=20,y=40,width=80,height=40))
        with Image.open(BytesIO(result['content'])) as image:
            self.assertEqual(image.size,(200,200));self.assertEqual(image.info,{});self.assertEqual(image.getpixel((40,60)),(255,0,0,255));self.assertEqual(image.getpixel((90,60)),(255,255,255,255));self.assertEqual(image.getpixel((60,25)),(255,255,255,255));self.assertTrue(any(p!=(255,255,255,255) for p in image.crop((110,20,190,70)).get_flattened_data()))

    def test_chinese_combining_accent_and_color_zwj_emoji_keep_all_original_clusters(self):
        value=dict(self.copy,language='zh-CN',headline='折叠杯👩🏽\u200d💻',body='Cafe\u0301');result=render(self.layout,value,self.subject,self.data);self.assertEqual(result['font_face_index'],2)
        for item in result['placements'][1:]:self.assertEqual(''.join(v['text'] for v in item['lines']),value[item['field']])
        image=Image.open(BytesIO(result['content']));pixels=list(image.crop((110,20,190,70)).get_flattened_data());self.assertGreater(sum(r!=g or g!=b for r,g,b,a in pixels),5)
        if os.environ.get('AIEC_RENDER_TEST_IMAGE'):image.save(os.environ['AIEC_RENDER_TEST_IMAGE'])

    def test_overflow_fails_and_absent_optional_action_text_is_explicitly_blank(self):
        with self.assertRaises(Failure) as error:render(self.layout,dict(self.copy,body='Long text '*500),self.subject,self.data)
        self.assertEqual(error.exception.status,422)
        value={k:v for k,v in self.copy.items() if k!='cta'}
        result=render(self.layout,value,self.subject,self.data);action=result['placements'][-1];self.assertEqual(action['binding_state'],'optional_empty');self.assertEqual(action['lines'],[])

    def test_unsupported_glyph_is_an_explicit_error_instead_of_a_missing_character_box(self):
        with self.assertRaises(Failure) as error:render(self.layout,dict(self.copy,headline='\U0010ffff'),self.subject,self.data)
        self.assertEqual(error.exception.status,422);self.assertIn('U+10FFFF',str(error.exception))

    def test_opaque_source_and_cancellation_are_not_published_as_success(self):
        with self.assertRaises(Failure) as error:render(self.layout,self.copy,png(Image.new('RGB',(50,50),'blue')),self.data)
        self.assertEqual(error.exception.status,422)
        def cancel():raise RuntimeError('stopped before rendering')
        with self.assertRaisesRegex(RuntimeError,'stopped'):render(self.layout,self.copy,self.subject,self.data,cancel)

    def test_font_lock_and_license_hashes_are_required_and_resources_do_not_fall_back_to_host(self):
        self.assertFalse(FontResources(None).configured())
        with tempfile.TemporaryDirectory() as temp:
            for file in ASSETS.iterdir():shutil.copyfile(file,Path(temp)/file.name)
            (Path(temp)/'COPYRIGHT-emoji.txt').write_text('changed')
            with self.assertRaises(Failure):FontResources(temp).load()
        fonts=FontSet(self.data,'ja');self.assertEqual(fonts.index,0);fonts=FontSet(self.data,'zh-Hant');self.assertEqual(fonts.index,3)


if __name__=='__main__':unittest.main()
