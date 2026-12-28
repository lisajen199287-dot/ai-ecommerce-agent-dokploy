"""Versioned operator source statements over immutable copy; no automatic fact verdict."""
import json

from .store import Failure,digest,encode,now

WARNING='本记录是运营人员对固定来源的逐句复核声明，仅供本机草稿；不证明商品事实、自动模型准确率或广告/平台批准。'


def units(copy):
    result=[]
    for field in ['headline','body','cta']:
        text=copy.get(field,'');offsets=[0]
        for char in text:offsets.append(offsets[-1]+len(char.encode('utf-16-le'))//2)
        start=0
        def append(end):
            nonlocal start
            left,right=start,end
            while left<right and text[left].isspace():left+=1
            while right>left and text[right-1].isspace():right-=1
            if left<right:
                a,b=offsets[left],offsets[right]
                result.append(dict(id=f'{field}:{a}:{b}',field=field,quote=text[left:right],position=dict(start=a,end=b,offset_unit='utf16_code_unit')))
            start=end
        for i,char in enumerate(text):
            if char in '\n。！？!?;；' or char=='.' and not(i>0 and i+1<len(text) and text[i-1].isdigit() and text[i+1].isdigit()):append(i+1)
        append(len(text))
    if len(result)>1000:raise Failure(413,'文案超过1000句段核对上限，请另存较短版本；未生成部分审核。')
    return result


class CopySourceReviews:
    def __init__(self,copies):
        self.copies,self.store,self.selling=copies,copies.store,copies.selling

    def initialize(self):
        with self.store.connection() as db:
            db.execute('CREATE TABLE IF NOT EXISTS copy_source_review_heads(workspace TEXT NOT NULL,copy TEXT NOT NULL,ref TEXT NOT NULL,PRIMARY KEY(workspace,copy))')

    def fixed(self,db,w,ref,kind):
        value,content=self.store.object(db,w,ref['id'],kind,ref)
        actual=digest(content) if content is not None else digest({k:v for k,v in value.items() if k!='version'})
        if actual!=ref['sha256']:raise Failure(409,'文案或来源固定内容摘要不同，未继续审核。','version_conflict')
        return value

    def basis(self,db,w,identifier):
        record=self.copies.read_copy(db,w,identifier);copy=record['copy'];self.fixed(db,w,copy['version'],'copy')
        source=self.fixed(db,w,record['selling_points_version'],'selling_points');source,product=self.copies.source(db,w,source['version']);self.fixed(db,w,product['version'],'canonical_product')
        if source['input_product_version']!=copy['product_version']:raise Failure(409,'文案与卖点不是同一商品版本。','version_conflict')
        collection=self.fixed(db,w,record['collection_version'],'copy_set')
        if collection['selling_points_version']!=source['version']:raise Failure(409,'文案集合与固定卖点不同。','version_conflict')
        root=record;seen=set()
        while root['parent_version']:
            if root['copy']['version']['id'] in seen or len(seen)>=100:raise Failure(413,'编辑版本链超过100项核对上限或含循环，未部分认可。')
            seen.add(root['copy']['version']['id']);parent=root['parent_version'];root=self.copies.read_copy(db,w,parent['id']);self.fixed(db,w,parent,'copy')
            if root['selling_points_version']!=source['version'] or root['collection_version']!=record['collection_version'] or root['copy']['product_version']!=product['version']:raise Failure(409,'编辑版本的原始来源不同。','version_conflict')
        if root['copy'] not in collection['copies']:raise Failure(409,'文案缺少原模型集合的固定依据。','version_conflict')
        refs=[copy['version'],source['version'],product['version'],record['collection_version']]
        self.selling.lineage(db,w,refs)
        return dict(copy=copy,selling_points_version=source['version'],product_version=product['version'],collection_version=record['collection_version'],source=source,product=product,units=units(copy),source_versions=refs)

    def head(self,db,w,identifier):
        row=db.execute('SELECT ref FROM copy_source_review_heads WHERE workspace=? AND copy=?',(w,identifier)).fetchone()
        return json.loads(row[0]) if row else None

    def context(self,db,w,identifier):
        value=self.basis(db,w,identifier);ref=self.head(db,w,identifier)
        review=self.read(db,w,ref['id']) if ref else None
        if review and (review['version']!=ref or review['copy_version']!=value['copy']['version']):raise Failure(409,'当前审核指针与文案绑定不同。','version_conflict')
        return dict(value,review_version=ref,current_review=review,warning=WARNING,evaluation_only=True)

    def check(self,db,w,p):
        ctx=self.basis(db,w,p['copy_version']['id'])
        if ctx['copy']['version']!=p['copy_version'] or ctx['selling_points_version']!=p['selling_points_version']:raise Failure(409,'审核需绑定所选文案和卖点的完整固定版本。','version_conflict')
        expected=self.head(db,w,p['copy_version']['id'])
        if expected:
            previous=self.read(db,w,expected['id'])
            if previous['version']!=expected or previous['copy_version']!=ctx['copy']['version']:raise Failure(409,'当前审核指针与文案绑定不同。','version_conflict')
        if expected!=p['expected_review_version']:raise Failure(409,'来源审核已有新版本，请刷新核对后提交。','version_conflict')
        wanted={u['id']:u for u in ctx['units']};entries=p['entries']
        if len(entries)!=len(wanted) or len({e['unit_id'] for e in entries})!=len(entries) or {e['unit_id'] for e in entries}!=set(wanted):raise Failure(422,'每个完整句段必须且只能有一条审核记录，未接受遗漏、重复或无关句段。')
        saved=[];blockers=[]
        for item in entries:
            state=item['disposition'];evidence=item['evidence'];note=item['note']
            if '\x00' in note:raise Failure(422,'审核理由不能包含NUL。')
            if state!='unknown' and not note.strip():raise Failure(422,'已判定句段需填写核对理由；未核对可明确保存为未知。')
            if state=='supported' and not evidence:raise Failure(422,'有来源支持的句段需至少一条固定卖点引用。')
            if state=='rhetoric' and evidence:raise Failure(422,'无事实性表达单独记录理由，不混入事实支持引用。')
            if len({encode(e) for e in evidence})!=len(evidence):raise Failure(422,'同一句段含重复来源引用。')
            for e in evidence:
                if e['point_index']>=len(ctx['source']['selling_points']):raise Failure(422,'来源卖点索引不存在。')
                text=ctx['source']['selling_points'][e['point_index']]['claim'];pos=e['position'];raw=text.encode('utf-16-le')
                try:quote=raw[pos['start']*2:pos['end']*2].decode('utf-16-le')
                except UnicodeDecodeError:raise Failure(422,'来源引用切断了Unicode字符。') from None
                if pos['end']<=pos['start'] or pos['end']*2>len(raw) or not e['quote'].strip() or quote!=e['quote']:raise Failure(422,'来源引用与该固定卖点的UTF16原文片段不同。')
            if state in ['unknown','unsupported']:blockers.append(dict(unit_id=item['unit_id'],reason='尚未核对' if state=='unknown' else '来源不支持，需编辑另存或补充依据'))
            saved.append(dict(unit=wanted[item['unit_id']],disposition=state,evidence=evidence,note=note))
        for field in ['language_assessment','style_assessment']:
            if p[field]!='matches_request':blockers.append(dict(field=field,reason='语言/风格尚未确认符合本次请求'))
        if not p['limitations_checked']:blockers.append(dict(field='limitations_checked',reason='原卖点中的否定、数字、适用人群和使用限定尚未核对'))
        return ctx,saved,blockers

    def precheck(self,db,actor,w,p,key):
        self.basis(db,w,p['copy_version']['id'])
        old=db.execute("SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation='reviewCopySources' AND key=?",(w,actor,key)).fetchone()
        if old:self.read(db,w,json.loads(old[0])['version']['id'])
        else:self.check(db,w,p)

    def create(self,db,actor,w,p):
        ctx,entries,blockers=self.check(db,w,p)
        body=dict(copy_version=p['copy_version'],selling_points_version=p['selling_points_version'],product_version=ctx['product_version'],entries=entries,language_assessment=p['language_assessment'],style_assessment=p['style_assessment'],limitations_checked=p['limitations_checked'],state='changes_required' if blockers else 'reviewed_for_local_draft',blockers=blockers,reviewed_by=actor,reviewed_at=now(),previous_review_version=p['expected_review_version'],facts_verified=False,advertising_approved=False,automatic_factuality_passed=False,source_support_is_operator_statement=True,evaluation_only=True,warning=WARNING,source_versions=ctx['source_versions'])
        raw=encode(body).encode()
        if len(raw)>2*1024*1024:raise Failure(413,'来源审核记录超过2MiB本机上限，未截断保存。')
        artifact=self.selling.artifact(db,w,raw,'application/json',ctx['source_versions']);value=self.store.put(db,w,'copy_source_review',dict(body,artifact=artifact,source_versions=ctx['source_versions']+[artifact['version']]))
        db.execute('INSERT OR REPLACE INTO copy_source_review_heads VALUES(?,?,?)',(w,p['copy_version']['id'],encode(value['version'])))
        self.store.audit(db,actor,w,'copy.sources_reviewed',value['version']['id']);return value

    def read(self,db,w,identifier):
        value=self.store.object(db,w,identifier,'copy_source_review')[0];self.fixed(db,w,value['version'],'copy_source_review');self.selling.lineage(db,w,[value['version']]);ctx=self.basis(db,w,value['copy_version']['id'])
        if ctx['copy']['version']!=value['copy_version'] or ctx['selling_points_version']!=value['selling_points_version'] or ctx['product_version']!=value['product_version']:raise Failure(409,'审核记录的文案和来源绑定不同。','version_conflict')
        artifact=self.fixed(db,w,value['artifact']['version'],'artifact')
        _,content=self.store.object(db,w,artifact['version']['id'],'artifact',artifact['version'])
        if artifact!=value['artifact'] or artifact['download_state']!='ready' or artifact['byte_length']!=len(content):raise Failure(409,'审核附件内容或状态与固定记录不同。','version_conflict')
        return value

    def draft(self,db,w,identifier):
        ctx=self.basis(db,w,identifier);ref=self.head(db,w,identifier)
        if not ref:raise Failure(409,'当前固定文案尚无逐句来源审核，不能作为已复核草稿。','version_conflict')
        review=self.read(db,w,ref['id'])
        if review['version']!=ref or review['copy_version']!=ctx['copy']['version']:raise Failure(409,'草稿审核指针与该固定文案不同。','version_conflict')
        if review['state']!='reviewed_for_local_draft':raise Failure(409,'最新来源审核仍有未知、无依据或待修改内容，不能作为已复核草稿。','version_conflict')
        return dict(copy=ctx['copy'],review_version=ref,selling_points_version=ctx['selling_points_version'],facts_verified=False,advertising_approved=False,automatic_factuality_passed=False,evaluation_only=True,warning=WARNING)

    def history(self,db,actor,w,identifier,limit,cursor):
        self.basis(db,w,identifier)
        ids=[r[0] for r in db.execute("SELECT id FROM objects WHERE workspace=? AND kind='copy_source_review' AND json_extract(body,'$.copy_version.id')=? ORDER BY created DESC,id DESC",(w,identifier))]
        page=self.store.page(db,actor,w,encode(dict(resource='copy_source_reviews_v1',copy=identifier,limit=limit)),ids,dict(id=w,revision=1,sha256=digest(ids)),limit,cursor)
        page['items']=[self.read(db,w,i) for i in page['items']];return page

    def artifact_access(self,db,w,value):
        for row in db.execute("SELECT id FROM objects WHERE workspace=? AND kind='copy_source_review' AND json_extract(body,'$.artifact.version.id')=?",(w,value['version']['id'])):self.read(db,w,row[0])
