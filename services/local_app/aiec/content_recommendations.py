"""Versioned profile-to-catalog multimodal evaluation, with current lineage guards."""
import json
from pathlib import Path
from .content_features import LOCK,VERSIONS,WARNING,rank,validate
from .images import Images
from .selling_points import SellingPoints
from .store import Failure,digest,encode,now
from .supply_demand import SupplyDemand

LEGACY_WARNING_V1='本机流程验证候选，须人工核对；模型精度与排序效果待后续独立项目优化。偏好字段与商品图片关系由运营声明，相似度不是购买概率，未授予客服用途或向消费者发送。'

def implementation():
    names=['content_recommendations.py','content_features.py','content_transport.py','content_infer.py','content-model-lock.json']
    return dict(model='siglip2-base-patch16-224',lock=LOCK,versions=VERSIONS,source_sha256={n:digest(Path(__file__).with_name(n).read_bytes()) for n in names},training=False,purchase_probability=False,process_validation_only=True,model_quality_optimized=False,review_required=True)

class ContentRecommendations:
    def __init__(self,store,contracts):
        self.store,self.contracts=store,contracts;self.basis=SupplyDemand(store,contracts);self.access=self.basis.access;self.service=self.basis.service;self.products=SellingPoints(store,contracts);self.images=Images(store,contracts)
    def initialize(self,enabled=None):
        with self.store.transaction() as db:
            db.execute('CREATE TABLE IF NOT EXISTS recommendation_heads(workspace TEXT,kind TEXT,id TEXT,ref TEXT NOT NULL,PRIMARY KEY(workspace,kind,id))')
            if enabled is not None:db.execute("INSERT OR REPLACE INTO settings VALUES('content_runtime',?)",(encode(dict(enabled=enabled)),))
            if enabled:
                for w in self.store.context(db)['workspaces']:
                    key='content_model:'+w['id'];old=db.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone();ref=json.loads(old[0]) if old else None
                    if ref is None or self.basis.object(db,w['id'],ref,'content_model')[0]['definition']!=implementation():
                        v=self.store.put(db,w['id'],'content_model',dict(definition=implementation(),created_at=now(),evaluation_only=True));db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',(key,encode(v['version'])))
    def object(self,db,actor,w,ref,kind=None):
        self.basis.lineage(db,actor,w,[ref]);return self.basis.object(db,w,ref,kind)[0]
    def model(self,db,actor,w,ref,current=True,runtime=True):
        value=self.object(db,actor,w,ref,'content_model')
        if self.store.origin(db,w,ref['id'])!='first_party':raise Failure(403,'模型来源未核验。','policy_unconfirmed')
        if current:
            row=db.execute('SELECT value FROM settings WHERE key=?',('content_model:'+w,)).fetchone()
            if not row or json.loads(row[0])!=ref:raise Failure(409,'固定图文模型已更新，请重新载入。','version_conflict')
        if runtime:
            row=db.execute("SELECT value FROM settings WHERE key='content_runtime'").fetchone()
            if not row or not json.loads(row[0])['enabled']:raise Failure(503,'本机图文模型未启用。','capability_unverified')
            if value['definition']!=implementation():raise Failure(409,'图文模型实现已改变，未自动换版。','version_conflict')
        return value
    def head(self,db,w,kind,identifier):
        r=db.execute('SELECT ref FROM recommendation_heads WHERE workspace=? AND kind=? AND id=?',(w,kind,identifier)).fetchone();return json.loads(r[0]) if r else None
    def version(self,db,actor,w,ref,kind,current=True):
        v=self.object(db,actor,w,ref,'recommendation_'+kind);head=self.head(db,w,kind,v['logical_id'])
        if head is None:raise Failure(404,'推荐准备内容不可访问。','not_found')
        if current and (head!=ref or not v['definition']['active']):raise Failure(409,'商品目录或提取规则已更新/暂停。','version_conflict')
        return v
    def catalog(self,db,actor,w,definition,current):
        entries=definition['entries'];result=[];seen=set();total=0
        if not isinstance(entries,list) or not 1<=len(entries)<=30:raise Failure(422,'需1至30份商品及明确绑定的图片。')
        for entry in entries:
            if not isinstance(entry,dict) or set(entry)!={'product_version','image_version'}:raise Failure(422,'每项需固定商品版本和图片附件版本。')
            self.basis.lineage(db,actor,w,list(entry.values()));product=self.products.product(db,w,entry['product_version']);self.basis.lineage(db,actor,w,[product['source_version']]+([product['details_artifact']['version']] if product['details_artifact'] else []))
            if product['product_id'] in seen:raise Failure(422,'同一商品不能以多个版本重复推荐。')
            seen.add(product['product_id'])
            if current and self.products.head(db,w,product['product_id'])['latest_version']!=entry['product_version']:raise Failure(409,'商品已有新版本，请重新核对目录和图片关系。','version_conflict')
            artifact,content,metadata=self.images.source(db,w,entry['image_version']);size=metadata['dimensions'];total+=len(content)
            if artifact['media_type'] not in ['image/png','image/jpeg','image/webp'] or len(content)>8000000 or size['width']*size['height']>16000000 or max(size.values())>10000:raise Failure(413,'推荐图片限单帧PNG/JPEG/WebP、8MB/1600万像素及每边10000。')
            details=self.products.text_source(db,w,product['details_artifact']) if product['details_artifact'] else ''
            result.append(dict(entry,product_id=product['product_id'],title=product['title'],text=product['title']+('\n'+details if details else ''),image=content))
        if total>32000000:raise Failure(413,'商品图片合计超过32MB，未截断。')
        return result
    def save(self,db,actor,w,kind,identifier,p):
        authority=self.access.guard(db,actor,w,'policy.prepare');self.contracts.definition('common.schema.json','Id',identifier)
        common={'expected_version','active','confirmed_local_processing'}
        if kind=='catalog':keys=common|{'entries','confirmed_image_relations'}
        elif kind=='scheme':keys=common|{'record_id','preference_fields','weights','excluded_product_ids','confirmed_preference_semantics'}
        else:raise Failure(404,'推荐准备类型不存在。','not_found')
        if not isinstance(p,dict) or set(p)!=keys or type(p['active']) is not bool or p['confirmed_local_processing'] is not True:raise Failure(422,'请完整保存推荐准备和明确的本机处理确认。')
        refs=[authority['authority_version']]
        if kind=='catalog':
            if p['confirmed_image_relations'] is not True:raise Failure(422,'需核对图片与商品的绑定。')
            entries=self.catalog(db,actor,w,p,True)
            for item in entries:refs.extend([item['product_version'],item['image_version']])
        else:
            if p['confirmed_preference_semantics'] is not True or not isinstance(p['record_id'],str) or not 1<=len(p['record_id'])<=500:raise Failure(422,'需精确选择消费者记录并确认历史偏好字段含义。')
            fields=p['preference_fields'];weights=p['weights'];excluded=p['excluded_product_ids']
            if not isinstance(fields,list) or not 1<=len(fields)<=20 or any(not isinstance(x,str) or not 1<=len(x)<=200 for x in fields) or len(set(fields))!=len(fields):raise Failure(422,'偏好需1至20个不同字段。')
            if not isinstance(weights,dict) or set(weights)!={'text','image'} or any(type(v) is not int or not 1<=v<=99 for v in weights.values()) or sum(weights.values())!=100:raise Failure(422,'文本与图像权重均须正整数且合计100。')
            if not isinstance(excluded,list) or len(excluded)>100 or any(not isinstance(v,str) for v in excluded) or len(set(excluded))!=len(excluded):raise Failure(422,'排除商品列表无效。')
            for identifier_excluded in excluded:self.contracts.definition('common.schema.json','Id',identifier_excluded)
        old=self.head(db,w,kind,identifier)
        if old!=p['expected_version']:raise Failure(409,'准备内容已有更新，请载入当前版本。','version_conflict')
        if old:self.version(db,actor,w,old,kind,False)
        if db.execute('SELECT count(*) FROM objects WHERE workspace=? AND kind=?',(w,'recommendation_'+kind)).fetchone()[0]>=2000:raise Failure(413,'每类推荐准备最多2000历史版本。')
        v=self.store.put(db,w,'recommendation_'+kind,dict(logical_id=identifier,definition={k:v for k,v in p.items() if k!='expected_version'},usage_policy_ref=authority['authority_version'],source_versions=refs,created_at=now(),created_by=actor,evaluation_only=True),revision=old['revision']+1 if old else 1)
        db.execute('INSERT OR REPLACE INTO recommendation_heads VALUES(?,?,?,?)',(w,kind,identifier,encode(v['version'])));return v
    def prepare(self,db,actor,w,p,current=True,runtime=True):
        self.contracts.input('recommendProducts',p)
        if p.get('calculation_mode','business')!='evaluation' or p.get('purpose','customer_service')!='analytics':raise Failure(403,'客服用途未核验；本机分析需明确evaluation/analytics，不能自动降级。','policy_unconfirmed')
        self.access.guard(db,actor,w,'policy.read');refs=[p[k] for k in ['profile_version','product_snapshot','feature_version','model_version']];self.basis.lineage(db,actor,w,refs)
        profile=self.object(db,actor,w,p['profile_version'],'dataset');s=profile['snapshot']
        if s['kind']!='profile' or s['base_kind']!='consumer' or s['created_for']!='analytics' or s['state'] not in ['ready','partial']:raise Failure(422,'需实际画像生产者生成的可用分析画像。')
        catalog=self.version(db,actor,w,p['product_snapshot'],'catalog',current);scheme=self.version(db,actor,w,p['feature_version'],'scheme',current);model=self.model(db,actor,w,p['model_version'],current,runtime);entries=self.catalog(db,actor,w,catalog['definition'],current)
        d=scheme['definition'];matches=[r for r in profile['records'] if r['record_id']==d['record_id']]
        if len(matches)!=1:raise Failure(422,'画像中没有唯一匹配的消费者记录。')
        fields={v['id']:v for v in s['fields']};cells={c['field_id']:c['cell'] for c in matches[0]['cells']};parts=[]
        for field in d['preference_fields']:
            cell=cells.get(field)
            if field not in fields or fields[field]['type']!='text' or not cell or cell['state']!='known' or not isinstance(cell.get('value'),str) or not cell['value'].strip():raise Failure(422,'所选历史偏好字段未知或不是文本原文；身份标识不能当偏好，未猜测或补零。')
            parts.append(dict(field_id=field,value=cell['value']))
        preference='\n'.join(v['value'] for v in parts)
        if len(preference.encode())>8192:raise Failure(413,'历史偏好原文超过8KiB，未截断。')
        excluded=[e for e in entries if e['product_id'] in d['excluded_product_ids']];entries=[e for e in entries if e['product_id'] not in d['excluded_product_ids']]
        if not entries:raise Failure(422,'目录商品已全部明确排除，未运行模型。')
        texts=[dict(key='preference',text=preference)]+[dict(key=e['product_version']['id'],text=e['text']) for e in entries]
        if sum(len(v['text'].encode()) for v in texts)>65536:raise Failure(413,'偏好和商品原文合计超过64KiB，未截断。')
        return dict(refs=refs,profile=profile,catalog=catalog,scheme=scheme,model=model,entries=entries,excluded_product_ids=[v['product_id'] for v in excluded],preference_parts=parts,texts=texts,images=[dict(key=e['product_version']['id'],content=e['image']) for e in entries])
    def capacity(self,db,w):
        if db.execute("SELECT count(*) FROM jobs WHERE workspace=? AND json_extract(body,'$.operation_id')='recommendProducts' AND json_extract(body,'$.state') IN ('queued','running')",(w,)).fetchone()[0]>=5:raise Failure(409,'当前空间已有5个推荐任务。','version_conflict')
    def submit(self,db,actor,w,p):
        self.access.guard(db,actor,w,'policy.prepare');self.capacity(db,w);ctx=self.prepare(db,actor,w,p);return self.store.new_job(db,actor,w,'recommendProducts',p,ctx['refs'])
    def calculate(self,ctx,encoder,check):
        return encoder.run(ctx['texts'],ctx['images'],check)
    def publish(self,db,actor,w,p,prepared):
        ctx=self.prepare(db,actor,w,p);request=prepared['request'];expected_images=[dict(key=e['product_version']['id'],filename=str(i)+'.image',sha256=digest(e['image'])) for i,e in enumerate(ctx['entries'])]
        if set(request)!={'assets','texts','images'} or request['texts']!=ctx['texts'] or request['images']!=expected_images:raise Failure(502,'提取请求与固定画像、商品或图片不同。','internal_error')
        validate(prepared['receipt'],request);analysis=rank(prepared['receipt'],ctx['entries'],ctx['scheme']['definition']['weights'],p['maximum_count']);analysis['explicitly_excluded_product_ids']=ctx['excluded_product_ids']
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='recommendation_result'",(w,)).fetchone()[0]>=2000:raise Failure(413,'推荐结果最多2000份，未删除历史。')
        refs=ctx['refs'];provenance=self.service.provenance(db,w,refs,p['model_version']);provenance['gaps'].append(WARNING)
        ledger=self.service.artifact(db,w,encode(dict(input=p,preference_parts=ctx['preference_parts'],features=prepared,analysis=analysis,source_versions=refs)).encode(),'application/json',refs)
        weights=ctx['scheme']['definition']['weights'];public_items=[dict(subject_id=v['product_id'],score=dict(state='known',value=v['score']),reasons=[WARNING,'固定商品原名：'+v['title'],f"文本余弦 {v['text_cosine']:.6f}、图像余弦 {v['image_cosine']:.6f}；固定文本/图像权重 {weights['text']}/{weights['image']}。",'所选偏好字段：'+'、'.join(ctx['scheme']['definition']['preference_fields'])+'；完整原文、分段和特征见账本。'],evidence=provenance['inputs']) for v in analysis['items']]
        value=self.store.put(db,w,'recommendation_result',dict(payload=p,analysis=analysis,public_items=public_items,artifact=ledger,provenance=provenance,source_versions=refs+[ledger['version']],created_at=now(),evaluation_only=True))
        result=self.public(value);self.contracts.definition('support.schemas.json','recommendProductsResult',result);return result,value['version']
    def public(self,value):
        items=value.get('public_items')
        if items is None:items=[dict(subject_id=v['product_id'],score=dict(state='known',value=v['score']),reasons=[LEGACY_WARNING_V1,'文本余弦与图像余弦按固定规则加权；原值、阈值、排除项及完整分段见特征账本。'],evidence=value['provenance']['inputs']) for v in value['analysis']['items']]
        return dict(requirement_id='REQ-051',operation_id='recommendProducts',data=dict(recommendation_version=value['version'],items=items,provenance=value['provenance']))
    def read(self,db,actor,w,identifier):
        value,_=self.store.object(db,w,identifier,'recommendation_result');self.object(db,actor,w,value['version'],'recommendation_result');ctx=self.prepare(db,actor,w,value['payload'],False,False)
        model_head=db.execute('SELECT value FROM settings WHERE key=?',('content_model:'+w,)).fetchone()
        current=all(self.head(db,w,k,ctx[k]['logical_id'])==ctx[k]['version'] and ctx[k]['definition']['active'] for k in ['catalog','scheme']) and all(self.products.head(db,w,e['product_id'])['latest_version']==e['product_version'] for e in ctx['entries']) and bool(model_head and json.loads(model_head[0])==ctx['model']['version']) and ctx['model']['definition']==implementation()
        return dict(value,result=self.public(value),applicability='fixed_current' if current else 'historical',warning=WARNING)
    def guard_job(self,db,actor,w,job):
        row,current=self.store.job(db,w,job['id']);ctx=self.prepare(db,actor,w,json.loads(row['input']),False,False)
        if ctx['refs']!=current['input_versions']:raise Failure(409,'推荐任务与原输入不同。','version_conflict')
        if current['output_version']:
            value=self.read(db,actor,w,current['output_version']['id'])
            if value['version']!=current['output_version'] or value['result']!=json.loads(row['result']):raise Failure(409,'推荐任务与固定结果不同。','version_conflict')
        return current
    def artifact_access(self,db,actor,w,value):
        row=db.execute("SELECT id FROM objects WHERE workspace=? AND kind='recommendation_result' AND json_extract(body,'$.artifact.version.id')=?",(w,value['version']['id'])).fetchone()
        if row:
            v=self.read(db,actor,w,row[0]);artifact,content=self.basis.object(db,w,value['version'],'artifact')
            if artifact!=value or v['artifact']!=value or len(content)!=value['byte_length']:raise Failure(409,'推荐特征账本与固定结果不同。','version_conflict')
