"""Literal dictionary checks on immutable copy and policy versions."""
import json
import re
from .copy_generation import CopyGeneration
from .policies import Policies
from .store import Failure,digest,encode,now

WARNING='仅检查所选词库，不代表事实核验、平台审核或法律批准；文案仍待复核。'
ALGORITHM='literal-casefold-complete-boundaries-utf16-v2-action-text'


def validate_dictionary(definition):
    seen=set()
    for entry in definition['entries']:
        for key in ['term','reason','language']:
            value=entry[key]
            if not value.strip() or '\0' in value:raise Failure(422,'词条、语言及风险提示需非空且不能含NUL。')
            try:value.encode('utf-8')
            except UnicodeEncodeError:raise Failure(422,'词库含无效Unicode字符。') from None
        if not re.fullmatch(r'\*|[a-zA-Z]{2,8}(?:-[a-zA-Z0-9]{1,8})*',entry['language']):
            raise Failure(422,'词条语言使用en、zh-CN等标签或*；匹配时忽略标签大小写，不推断地区。')
        key=(entry['language'].lower(),entry['case_sensitive'],entry['term'] if entry['case_sensitive'] else entry['term'].casefold())
        if key in seen:raise Failure(422,'词库含相同语言、大小写设置下的重复词条。')
        seen.add(key)


def folded(value):
    text=[];boundaries={0:0};offset=0
    for index,char in enumerate(value):
        part=char.casefold();text.append(part);offset+=len(part);boundaries[offset]=index+1
    return ''.join(text),boundaries


def matches(text,term):
    start=0
    while True:
        found=text.find(term,start)
        if found<0:return
        yield found,found+len(term)
        start=found+1


def findings(copy,definition,source):
    result=[];language=copy['language'].lower()
    fields=['headline','body']+(['cta'] if 'cta' in copy else [])
    for field in fields:
        text=copy[field];fold,boundaries=folded(text);utf16=[0]
        for char in text:utf16.append(utf16[-1]+(2 if ord(char)>0xffff else 1))
        for index,entry in enumerate(definition['entries']):
            if entry['language'].lower() not in ['*',language]:continue
            sensitive=entry['case_sensitive'];needle=entry['term'] if sensitive else entry['term'].casefold()
            for start,end in matches(text if sensitive else fold,needle):
                if not sensitive:
                    if start not in boundaries or end not in boundaries:continue
                    start,end=boundaries[start],boundaries[end]
                result.append(dict(code='dictionary_entry_'+str(index+1),message=entry['reason'],severity='blocking' if entry['level']=='blocked' else 'review',
                    evidence=[dict(source=source,field=field,position=dict(start=utf16[start],end=utf16[end],offset_unit='utf16_code_unit'))]))
                if len(result)>1000:raise Failure(422,'命中超过1000处，未截断或保存部分检查；请细分文案或词库。')
    return sorted(result,key=lambda f:(fields.index(f['evidence'][0]['field']),f['evidence'][0]['position']['start'],f['evidence'][0]['position']['end'],int(f['code'].split('_')[-1])))


class CopyReview:
    def __init__(self,store,contracts):
        self.store,self.contracts=store,contracts;self.copies=CopyGeneration(store,contracts);self.policies=Policies(store,contracts)

    def prepare(self,db,w,payload):
        if payload.get('calculation_mode','business')!='evaluation' or payload.get('purpose','advertising')!='analytics':
            raise Failure(403,'广告业务检查用途未核验；请明确使用本机evaluation/analytics词库试算。','policy_unconfirmed')
        copy=self.copies.read_copy(db,w,payload['copy_version']['id'])['copy']
        if copy['version']!=payload['copy_version']:raise Failure(409,'文案版本或摘要不同。','version_conflict')
        dictionary,_=self.store.object(db,w,payload['dictionary_version']['id'],'policy',payload['dictionary_version'])
        if dictionary['definition']['kind']!='review_dictionary':raise Failure(422,'请选择review_dictionary词库版本。')
        self.policies.fixed(db,w,dictionary['version']['id']);self.copies.selling.lineage(db,w,[dictionary['version']])
        for value in [copy,dictionary]:
            if digest({k:v for k,v in value.items() if k!='version'})!=value['version']['sha256']:raise Failure(409,'检查输入内容摘要不符。','version_conflict')
        validate_dictionary(dictionary['definition']);return copy,dictionary

    def check_replay(self,db,w,payload,actor,key):
        self.prepare(db,w,payload)
        old=db.execute("SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation='reviewCopy' AND key=?",(w,actor,key)).fetchone()
        if not old:return
        ids=[r[0] for r in db.execute("SELECT id FROM objects WHERE workspace=? AND kind='copy_review' AND json_extract(body,'$.result_sha256')=?",(w,digest(json.loads(old[0]))))]
        if not ids:raise Failure(409,'检查回执缺少对应固定记录，请恢复完整检查历史。','version_conflict')
        for identifier in ids:self.read(db,w,identifier)

    def review(self,db,w,payload,automatic=None):
        copy,dictionary=self.prepare(db,w,payload);provenance=self.copies.selling.service.provenance(db,w,[copy['version'],dictionary['version']],dictionary['version'])
        provenance['gaps'] += [WARNING,'文字子串匹配；大小写不敏感使用Unicode casefold；仅匹配完全相同语言标签（忽略标签大小写）或*，不推断地区、词边界、拼写变体或语义。']
        review=dict(content_version=copy['version'],dictionary_version=dictionary['version'],findings=findings(copy,dictionary['definition'],provenance['inputs'][0]),checked_at=now(),scope='dictionary_check_not_platform_approval')
        result=dict(requirement_id='REQ-017',operation_id='reviewCopy',data=dict(review=review,provenance=provenance));self.contracts.definition('marketing.schemas.json','reviewCopyResult',result)
        record=self.store.put(db,w,'copy_auto_review' if automatic else 'copy_review',dict(result=result,result_sha256=digest(result),algorithm=ALGORITHM,created_at=review['checked_at'],review_required=True,quality_state='unknown',evaluation_only=True,**({'automatic':automatic} if automatic else {})),origin=self.store.origin(db,w,copy['version']['id']))
        return record if automatic else result

    def automatic(self,db,w,copy,trigger):
        from .copy_review_library import ReviewLibrary
        selection,_=ReviewLibrary(self.store,self.contracts).current(db,w)
        record=self.review(db,w,dict(copy_version=copy['version'],dictionary_version=selection['dictionary_version'],calculation_mode='evaluation',purpose='analytics'),
                           automatic=dict(trigger=trigger,library_revision=selection['revision']))
        row=db.execute('SELECT body FROM copy_records WHERE workspace=? AND id=?',(w,copy['version']['id'])).fetchone()
        metadata=json.loads(row[0]);metadata['automatic_review']=record['version'];db.execute('UPDATE copy_records SET body=? WHERE workspace=? AND id=?',(encode(metadata),w,copy['version']['id']))
        return record

    def read(self,db,w,identifier,automatic=False):
        value,_=self.store.object(db,w,identifier,'copy_auto_review' if automatic else 'copy_review');self.copies.selling.lineage(db,w,[value['version']])
        if digest({k:v for k,v in value.items() if k!='version'})!=value['version']['sha256'] or digest(value['result'])!=value['result_sha256']:
            raise Failure(409,'检查记录摘要不符。','version_conflict')
        review=value['result']['data']['review'];self.prepare(db,w,dict(copy_version=review['content_version'],dictionary_version=review['dictionary_version'],calculation_mode='evaluation',purpose='analytics'))
        dictionary=self.policies.fixed(db,w,review['dictionary_version']['id'])
        copy_changed=bool(db.execute("SELECT 1 FROM copy_records WHERE workspace=? AND json_extract(body,'$.parent_version.id')=? LIMIT 1",(w,review['content_version']['id'])).fetchone())
        dictionary_changed=dictionary['head']['latest_definition_version']!=review['dictionary_version']
        selection_changed=False
        if automatic:
            from .copy_review_library import ReviewLibrary
            selection,_=ReviewLibrary(self.store,self.contracts).current(db,w)
            selection_changed=selection['revision']!=value['automatic']['library_revision'] or selection['dictionary_version']!=review['dictionary_version']
        return dict(value,applicability=dict(state='historical_inputs' if copy_changed or dictionary_changed or selection_changed else 'fixed_inputs_unchanged',copy_has_later_edits=copy_changed,dictionary_has_later_version=dictionary_changed,automatic_selection_changed=selection_changed,explanation=WARNING))

    def for_composition(self,db,w,identifier):
        row=db.execute('SELECT kind FROM objects WHERE workspace=? AND id=?',(w,identifier)).fetchone()
        automatic=bool(row and row['kind']=='copy_auto_review')
        value=self.read(db,w,identifier,automatic=automatic)
        if automatic:
            copy=self.copies.read_copy(db,w,value['result']['data']['review']['content_version']['id'])
            if copy.get('automatic_review')!=value['version']:
                raise Failure(409,'自动检查与文案保存的检查引用不同。','version_conflict')
        return value

    def listing(self,db,actor,w,copy_id,limit,cursor):
        self.copies.selling.authority(db,w)
        if copy_id:self.copies.read_copy(db,w,copy_id)
        ids=[r[0] for r in db.execute("SELECT id FROM objects WHERE workspace=? AND kind='copy_review' AND (? IS NULL OR json_extract(body,'$.result.data.review.content_version.id')=?) ORDER BY created DESC,id DESC",(w,copy_id,copy_id))]
        page=self.store.page(db,actor,w,encode(dict(resource='copy_reviews_v1',copy_id=copy_id,limit=limit)),ids,dict(id=w,revision=1,sha256=digest(ids)),limit,cursor)
        page['items']=[self.read(db,w,identifier) for identifier in page['items']];return page
