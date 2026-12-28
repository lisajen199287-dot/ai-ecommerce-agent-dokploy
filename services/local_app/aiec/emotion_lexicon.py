"""Owned preview phrase dictionary, lossless raw spans and explicit negation features."""
import re
SOURCE=dict(path='apps/design-workbench/src/understanding-model.ts',sha256='b84a8d37248537841bb249ed9e7210f65774dcf9edb2bf4ac2648226e68d52d2',scope='existing preview terms adapted to native source-span features;not approved business dictionary')
TERMS={
'happy':['happy','glad','delighted','高兴','开心'],
'satisfied':['satisfied','works perfectly','满意','很合适'],
'neutral':['neutral','情绪中性'],
'dissatisfied':['disappointed','frustrated','unhappy','dissatisfied','失望','不满','不满意'],
'angry':['angry','furious','outraged','愤怒','生气']}
VALENCE=dict(happy='positive',satisfied='positive',neutral='neutral',dissatisfied='negative',angry='negative')
NEGATION=re.compile(r'\b(?:not|never|no)\b|并非|没有|不是|不',re.I)
def position(text,a,z):return dict(start=len(text[:a].encode('utf-16-le'))//2,end=len(text[:z].encode('utf-16-le'))//2,offset_unit='utf16_code_unit')
def features(text):
    hits=[]
    for label,terms in TERMS.items():
        for term in terms:
            pattern=(r'(?<![A-Za-z0-9_])'+re.escape(term)+r'(?![A-Za-z0-9_])') if term.isascii() else re.escape(term)
            for m in re.finditer(pattern,text,re.I):hits.append(dict(label=label,text=m.group(),start=m.start(),end=m.end()))
    # Avoid reading 满意 inside the longer literal 不满意 as an independent positive cue.
    chosen=[]
    for item in sorted(hits,key=lambda v:(-(v['end']-v['start']),v['start'],v['label'])):
        if any(item['start']<v['end'] and item['end']>v['start'] for v in chosen):continue
        chosen.append(item)
    negations=[dict(text=m.group(),position=position(text,m.start(),m.end())) for m in NEGATION.finditer(text)]
    values=[]
    for v in sorted(chosen,key=lambda x:(x['start'],x['end'])):
        before=text[max(0,v['start']-24):v['start']];negated=bool(NEGATION.search(before))
        values.append(dict(label=v['label'],text=v['text'],position=position(text,v['start'],v['end']),negated=negated))
    return dict(mentions=values,negations=negations,scope='literal_phrase_features_only;negation_window24characters;not sentiment facts')
def combine(candidates,lexicon):
    if len(candidates)!=1:return dict(label='mixed' if len(candidates)>1 else 'unknown',reason='multiple_model_candidates' if candidates else 'no_model_candidate')
    label=candidates[0];active={VALENCE[v['label']] for v in lexicon['mentions'] if not v['negated']}
    incompatible=bool(active and (VALENCE[label]=='neutral' and active!={'neutral'} or VALENCE[label]=='positive' and 'negative' in active or VALENCE[label]=='negative' and 'positive' in active))
    return dict(label='unknown' if incompatible else label,reason='model_dictionary_disagreement' if incompatible else 'single_model_candidate_with_literal_features',dictionary_valence=sorted(active))
