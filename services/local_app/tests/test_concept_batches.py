import json,unittest
from unittest.mock import patch
import regex
from aiec.concept_batches import batches,combine,model_text
from aiec.concept_codec import analyze,prepare
from aiec.selling_points import LOCK,VERSIONS
from aiec.store import digest,Failure
from test_concept_codec import source,dictionary,WINDOW,cell

DEFINITION=dict(lock=LOCK,runtime_versions=VERSIONS)
def receipt(batch,candidates):return dict(raw=json.dumps(dict(candidates=candidates)),source_sha256=digest(model_text(batch).encode()),model_revision=LOCK['revision'],versions=VERSIONS,device='cpu',threads=8,input_tokens=100,output_tokens=50,ended=True,load_seconds=0,total_seconds=0)


class ConceptBatchTests(unittest.TestCase):
 def test_more_than_eight_complete_posts_use_bounded_model_batches(self):
  src=source();template=src['records'][0]
  import copy
  for i in range(10):
   row=copy.deepcopy(template);row.update(record_id='extra'+str(i));next(v['cell'] for v in row['cells'] if v['field_id']=='post_id')['value']='extra'+str(i);src['records'].append(row)
  context=prepare(src,dictionary(),WINDOW);self.assertEqual(len(context['posts']),13);groups=batches(context);self.assertGreater(len(groups),1);self.assertEqual(len([c for b in groups for c in b]),13)
  for group in groups:self.assertLessEqual(len(group),4);self.assertLessEqual(len(model_text(group).encode()),2300)

 def test_long_post_chunks_overlap_on_complete_graphemes_without_losing_cross_cut_phrase(self):
  src=source();cell(src,0,'text')['value']='x '*2000;context=prepare(src,dictionary(),WINDOW);groups=batches(context);first=next(c for b in groups for c in b if c['parent_record_id']=='a');cut=first['end'];text='x '*(cut//2-3)+'refill loops'+' y'*1200+' 👩🏽‍💻 cafe\u0301';cell(src,0,'text')['value']=text;context=prepare(src,dictionary(),WINDOW);chunks=[c for b in batches(context) for c in b if c['parent_record_id']=='a'];self.assertTrue(any('refill loops' in c['text'] for c in chunks));boundaries={0,*[m.end() for m in regex.finditer(r'\X',text)]}
  for c in chunks:self.assertIn(c['start'],boundaries);self.assertIn(c['end'],boundaries);self.assertEqual(text[c['start']:c['end']],c['text'])

 def test_chunk_aliases_map_back_to_parent_before_document_and_full_text_counts(self):
  src=source();cell(src,0,'text')['value']='x '*800+'refill loops '+'y '*800;context=prepare(src,dictionary(),WINDOW);groups=batches(context);receipts=[]
  for group in groups:
   candidates=[dict(record_id=c['record_id'],term='refill loops') for c in group if 'refill loops' in c['text']];receipts.append(receipt(group,candidates))
  raw=combine(context,groups,receipts,DEFINITION);result=analyze(raw,context);term=result['accepted'][0];self.assertEqual(term['document_frequency'],2);self.assertEqual(term['occurrence_count'],2)
  bad=receipt(groups[0],[dict(record_id='not-a-chunk-alias',term='refill loops')]);receipts[0]=bad
  with self.assertRaises(Failure):combine(context,groups,receipts,DEFINITION)

 def test_missing_batches_budget_and_cancellation_fail_without_truncating(self):
  src=source();cell(src,0,'text')['value']='x '*2000;context=prepare(src,dictionary(),WINDOW);groups=batches(context)
  with self.assertRaises(Failure):combine(context,groups,[],DEFINITION)
  with patch('aiec.concept_batches.MAX_CHUNKS',1):
   with self.assertRaises(Failure):batches(context)
  class Cancelled(Exception):pass
  def cancel():raise Cancelled()
  with self.assertRaises(Cancelled):batches(context,cancel)
