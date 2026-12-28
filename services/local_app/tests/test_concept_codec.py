import copy,json,unittest
from aiec.concept_codec import prepare,analyze
from aiec.store import Failure


FIELDS=['platform','post_id','published_at','market','text']
WINDOW=dict(start='2026-10-16T00:00:00Z',end='2026-10-23T00:00:00Z',time_zone='UTC',market='US')
def dictionary(terms=(),minimum=2):
 return dict(kind='concept_baseline',terms=list(terms),fields={k:k for k in FIELDS},minimum_documents=minimum,comparison='nfkc_casefold_literal',baseline_window=dict(WINDOW,start='2026-10-09T00:00:00Z',end='2026-10-16T00:00:00Z'),minimum_share_ratio='2.0')
def source():
 rows=[('a','2026-10-17T12:00:00Z','US','👩🏽‍💻 Café refill loops, refill loops.'),('b','2026-10-18T12:00:00Z','US','We share REFILL LOOPS and pocket repair kits.'),('c','2026-10-19T12:00:00Z','US','Our pocket repair kits are tiny.'),('outside','2026-10-23T00:00:00Z','US','refill loops'),('other-market','2026-10-18T12:00:00Z','GB','refill loops')]
 records=[]
 for i,(id,at,market,text) in enumerate(rows):
  values=dict(platform='explicit_fictional_community',post_id=id,published_at=at,market=market,text=text);records.append(dict(record_id=id,source_position=str(i),cells=[dict(field_id=k,cell=dict(state='known',value=values[k],type='text')) for k in FIELDS]))
 for id,at,text in [('base-a','2026-10-10T12:00:00Z','quiet luxury and traditional travel bags'),('base-b','2026-10-12T12:00:00Z','small accessories and traditional bottle refills')]:
  values=dict(platform='explicit_fictional_community',post_id=id,published_at=at,market='US',text=text);records.append(dict(record_id=id,source_position=str(len(records)),cells=[dict(field_id=k,cell=dict(state='known',value=values[k],type='text')) for k in FIELDS]))
 return dict(snapshot=dict(base_kind='ugc',state='ready',fields=[dict(id=k,type='text',label=k) for k in FIELDS]),records=records)
def raw(*items):return json.dumps(dict(candidates=[dict(record_id=id,term=term) for id,term in items]),ensure_ascii=False)
def cell(src,row,key):return next(c['cell'] for c in src['records'][row]['cells'] if c['field_id']==key)
def utf16_slice(text,start,end):return text.encode('utf-16-le')[start*2:end*2].decode('utf-16-le')


class ConceptCodecTests(unittest.TestCase):
 def test_actual_post_frequency_occurrences_and_fixed_baseline_are_separate_from_model_assertions(self):
  context=prepare(source(),dictionary(['pocket repair kits']),WINDOW);result=analyze(raw(('a','refill loops'),('b','REFILL LOOPS'),('b','pocket repair kits')),context)
  self.assertEqual(len(context['posts']),3);self.assertEqual(len(context['ignored']),2);self.assertEqual(len(result['accepted']),1);term=result['accepted'][0];self.assertEqual(term['normalized'],'refill loops');self.assertEqual((term['document_frequency'],term['occurrence_count']),(2,3));self.assertEqual(len(term['occurrences']),3)
  for match in term['occurrences']:self.assertEqual(utf16_slice(context['corpus'],match['position']['start'],match['position']['end']).casefold(),'refill loops');self.assertEqual(match['position']['offset_unit'],'utf16_code_unit')
  self.assertEqual(next(c for c in result['candidates'] if c['normalized']=='pocket repair kits')['disposition'],'baseline')

 def test_combining_unicode_casefold_and_english_word_edges_keep_original_positions(self):
  src=source();cell(src,0,'text')['value']='👩🏽‍💻 Café loops / café loops';cell(src,1,'text')['value']='cafe\u0301 LOOPS';cell(src,2,'text')['value']='preCafé loopsuffix';result=analyze(raw(('a','Café loops')),prepare(src,dictionary(),WINDOW));term=result['accepted'][0];self.assertEqual((term['document_frequency'],term['occurrence_count']),(2,3))
  context=prepare(src,dictionary(),WINDOW);quotes=[utf16_slice(context['corpus'],m['position']['start'],m['position']['end']) for m in term['occurrences']];self.assertIn('cafe\u0301 LOOPS',quotes);self.assertTrue(all('suffix' not in q for q in quotes))

 def test_single_post_repetition_does_not_meet_distinct_document_threshold(self):
  src=source();cell(src,1,'text')['value']='different topic';result=analyze(raw(('a','refill loops')),prepare(src,dictionary(minimum=2),WINDOW));self.assertEqual(result['accepted'],[]);self.assertEqual(result['candidates'][0]['document_frequency'],1);self.assertEqual(result['candidates'][0]['occurrence_count'],2);self.assertEqual(result['candidates'][0]['disposition'],'insufficient_documents')

 def test_unknown_or_estimated_source_cells_ambiguous_ids_and_bad_windows_fail_explicitly(self):
  for field in FIELDS:
   src=source();cell(src,0,field).update(state='unknown',value=None)
   with self.assertRaises(Failure):prepare(src,dictionary(),WINDOW)
  for marker in [dict(derivation='imputed'),dict(model_version=dict(id='model'))]:
   src=source();cell(src,0,'text').update(marker)
   with self.assertRaises(Failure):prepare(src,dictionary(),WINDOW)
  src=source();cell(src,1,'post_id')['value']='a'
  with self.assertRaises(Failure):prepare(src,dictionary(),WINDOW)
  for patch in [dict(start=WINDOW['end']),dict(time_zone='unknown/zone'),dict(end='2026-10-23T00:00:00-00:00')]:
   with self.assertRaises(Failure):prepare(source(),dictionary(),dict(WINDOW,**patch))

 def test_nanosecond_window_boundaries_are_exact_and_input_is_not_silently_truncated(self):
  src=source();cell(src,0,'published_at')['value']='2026-10-17T12:00:00.000000001Z';cell(src,1,'published_at')['value']='2026-10-17T12:00:00.000000002Z';window=dict(WINDOW,start='2026-10-17T12:00:00.000000001Z',end='2026-10-17T12:00:00.000000002Z');reference=dictionary(minimum=1);reference['baseline_window']=dict(window,start='2026-10-17T11:00:00.000000001Z',end='2026-10-17T11:00:00.000000002Z');context=prepare(src,reference,window);self.assertEqual([p['record_id'] for p in context['posts']],['a'])
  src=source();cell(src,0,'text')['value']='a'*100_000
  with self.assertRaises(Failure):prepare(src,dictionary(),WINDOW)

 def test_model_output_must_be_bounded_strict_json_and_source_literal(self):
  context=prepare(source(),dictionary(),WINDOW)
  for output in ['not json','{"candidates":[],"candidates":[]}',json.dumps(dict(candidates=[dict(term='refill loops',record_id='outside')])),raw(('a','invented phrasing')),json.dumps(dict(candidates=[dict(record_id='a',term='refill loops',confidence=.9)]))]:
   with self.assertRaises(Failure):analyze(output,context)
  result=analyze(raw(),context);self.assertEqual(result['accepted'],[]);self.assertEqual(result['state'],'model_empty')

 def test_corpus_and_counts_are_stable_across_input_and_candidate_order(self):
  src=source();other=copy.deepcopy(src);other['records'].reverse();a=prepare(src,dictionary(),WINDOW);b=prepare(other,dictionary(),WINDOW);self.assertEqual(a['corpus'],b['corpus']);out1=analyze(raw(('a','refill loops'),('b','pocket repair kits')),a);out2=analyze(raw(('b','pocket repair kits'),('a','refill loops')),b);self.assertEqual(out1,out2)

 def test_no_data_and_cancellation_have_explicit_outcomes(self):
  reference=dictionary();reference['baseline_window']['market']='FR';context=prepare(source(),reference,dict(WINDOW,market='FR'));self.assertEqual(context['posts'],[]);self.assertEqual(analyze(raw(),context)['state'],'no_data')
  class Cancelled(Exception):pass
  def cancel():raise Cancelled()
  with self.assertRaises(Cancelled):prepare(source(),dictionary(),WINDOW,cancel)
  with self.assertRaises(Cancelled):analyze(raw(('a','refill loops')),prepare(source(),dictionary(),WINDOW),cancel)

 def test_missing_baseline_never_becomes_first_in_sample_and_growth_is_exact_document_share(self):
  src=source();src['records']=src['records'][:5];result=analyze(raw(('a','refill loops')),prepare(src,dictionary(),WINDOW));self.assertEqual(result['accepted'],[]);self.assertEqual(result['candidates'][0]['disposition'],'insufficient_baseline')
  src=source();cell(src,5,'text')['value']='refill loops';low=dictionary();low['minimum_share_ratio']='1.333333';high=copy.deepcopy(low);high['minimum_share_ratio']='1.333334';result=analyze(raw(('a','refill loops')),prepare(src,low,WINDOW));self.assertEqual(result['accepted'][0]['novelty'],'rising_share');self.assertEqual(result['accepted'][0]['share_ratio'],'4/3');self.assertEqual(analyze(raw(('a','refill loops')),prepare(src,high,WINDOW))['accepted'],[])

 def test_reference_window_must_be_equal_length_prior_same_market_and_timezone(self):
  for patch in [dict(end='2026-10-17T00:00:00Z'),dict(market='GB'),dict(time_zone='Asia/Shanghai')]:
   reference=dictionary();reference['baseline_window'].update(patch)
   with self.assertRaises(Failure):prepare(source(),reference,WINDOW)
  reference=dictionary();reference['minimum_share_ratio']='1.0'
  with self.assertRaises(Failure):prepare(source(),reference,WINDOW)
