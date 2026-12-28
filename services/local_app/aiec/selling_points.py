"""Single-product versions, a fixed text-model producer and grounded atomic writes."""
import json
import math
from pathlib import Path
from urllib.parse import urlsplit
from .access import PolicyAccess
from .service import Service
from .store import Failure,digest,encode,now
from .text_codec import PROMPT,grounded_points,text_content

ROOT=Path(__file__).resolve().parents[3]
LOCK=json.loads((ROOT/'experiments/text-runtime/model-lock.json').read_text())
VERSIONS=dict(torch='2.15.0+cpu',transformers='4.57.6',tokenizers='0.22.2',safetensors='0.8.0')


def runtime_definition():
    return dict(algorithm='qwen3-grounded-product-v1',lock=LOCK,prompt=PROMPT,runtime_versions=VERSIONS,
        source_sha256={n:digest(Path(__file__).with_name(n).read_bytes()) for n in ['text_codec.py','text_infer.py','text_runner.py','text_transport.py']},
        decoding=dict(device='cpu',threads=8,do_sample=False,max_input_tokens=4096,max_new_tokens=512,enable_thinking=False),
        publication='exact_source_quote_unconfirmed_utf16_v1',training=False)


class SellingPoints:
    def __init__(self,store,contracts):self.store,self.contracts=store,contracts;self.service=Service(store,contracts)

    def initialize(self,enabled=False):
        with self.store.connection() as db:
            db.executescript('''CREATE TABLE IF NOT EXISTS product_heads(workspace TEXT NOT NULL,id TEXT NOT NULL,anchor TEXT NOT NULL,body TEXT NOT NULL,
                PRIMARY KEY(workspace,id),UNIQUE(workspace,anchor));
                CREATE TABLE IF NOT EXISTS text_artifacts(workspace TEXT NOT NULL,id TEXT NOT NULL,PRIMARY KEY(workspace,id));
                CREATE TABLE IF NOT EXISTS text_attempts(workspace TEXT NOT NULL,job TEXT NOT NULL,body TEXT NOT NULL,PRIMARY KEY(workspace,job));''')
        with self.store.transaction() as db:
            for w in self.store.context(db)['workspaces']:
                key='text_profile:'+w['id'];old=db.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone();ref=json.loads(old[0]) if old else None
                if not ref or self.store.object(db,w['id'],ref['id'],'text_model',ref)[0]['definition']!=runtime_definition():
                    ref=self.store.put(db,w['id'],'text_model',dict(definition=runtime_definition(),created_at=now(),evaluation_only=True))['version']
                    db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',(key,encode(ref)))
            db.execute("INSERT OR REPLACE INTO settings VALUES('text_runtime',?)",(encode(dict(enabled=enabled)),))

    def authority(self,db,workspace):return PolicyAccess(self.store).authority(db,workspace)

    def artifact(self,db,workspace,content,media_type,sources=(),origin='first_party'):
        value=self.service.artifact(db,workspace,content,media_type,sources,origin)
        db.execute('INSERT INTO text_artifacts VALUES(?,?)',(workspace,value['version']['id']));return value

    def artifact_access(self,db,workspace,value):
        if db.execute('SELECT 1 FROM text_artifacts WHERE workspace=? AND id=?',(workspace,value['version']['id'])).fetchone():self.lineage(db,workspace,[value['version']])

    def lineage(self,db,workspace,refs):
        self.authority(db,workspace);seen=set();pending=list(refs)
        while pending:
            ref=pending.pop();key=encode(ref)
            if key in seen:continue
            if len(seen)>200:raise Failure(422,'商品来源链超过本机核对上限。')
            seen.add(key);value,_=self.store.object(db,workspace,ref['id'],version=ref)
            if self.store.origin(db,workspace,ref['id']) not in ['fictional','vendor_sample','vendor_test_api','first_party','unverified_upload']:
                raise Failure(403,'当前商品或详情来源不可用于本地试算。','policy_unconfirmed')
            pending.extend(value.get('source_versions',[]))
            if 'snapshot' in value:
                if value['snapshot']['state']=='quarantined':raise Failure(403,'隔离商品来源不能用于提取。','policy_unconfirmed')
                pending.extend(value['snapshot']['input_versions'])
            if 'source_version' in value:pending.append(value['source_version'])
            if value.get('details_artifact'):pending.append(value['details_artifact']['version'])
            if value.get('selling_points_version'):pending.append(value['selling_points_version'])
            if value.get('input_product_version'):pending.append(value['input_product_version'])
            pending.extend(x['version'] for x in value.get('provenance',{}).get('inputs',[]))
        return seen

    def setup(self,db,workspace):
        self.authority(db,workspace);ref=json.loads(db.execute('SELECT value FROM settings WHERE key=?',('text_profile:'+workspace,)).fetchone()[0])
        return dict(enabled=json.loads(db.execute("SELECT value FROM settings WHERE key='text_runtime'").fetchone()[0])['enabled'],model_version=ref,model_name='Qwen3-1.7B / 固定CPU大模型',purpose='analytics',calculation_mode='evaluation',training=False,review_required=True,
            limits=dict(text_bytes=65536,text_characters=12000,input_tokens=4096),gaps=['仅公开或虚构资料的本机试算；模型引句不证明商品事实。','卖点保持待核实；广告用途及业务质量未确认。'])

    def details(self,db,workspace,payload):
        self.contracts.definition('local-text.schema.json','DetailsInput',payload);self.authority(db,workspace)
        if payload['confirmed_public_or_fictional'] is not True:raise Failure(403,'需明确核对详情为允许本机保存的公开或虚构资料。','policy_unconfirmed')
        try:content=payload['text'].encode('utf-8')
        except UnicodeEncodeError:raise Failure(422,'详情含无效Unicode字符。') from None
        text_content(content)
        return self.artifact(db,workspace,content,'text/plain',origin='unverified_upload')

    def product(self,db,workspace,ref):
        value,_=self.store.object(db,workspace,ref['id'],'canonical_product',ref);self.lineage(db,workspace,[ref])
        if digest({k:v for k,v in value.items() if k!='version'})!=ref['sha256']:raise Failure(409,'固定商品内容摘要不同。','version_conflict')
        return value

    def head(self,db,workspace,identifier):
        row=db.execute('SELECT body FROM product_heads WHERE workspace=? AND id=?',(workspace,identifier)).fetchone()
        if not row:raise Failure(404,'商品不可访问。','not_found')
        return json.loads(row[0])

    def read(self,db,workspace,identifier,fixed=False):
        if fixed:
            value,_=self.store.object(db,workspace,identifier,'canonical_product');value=self.product(db,workspace,value['version']);head=self.head(db,workspace,value['product_id'])
        else:
            head=self.head(db,workspace,identifier);value=self.product(db,workspace,head['latest_version'])
        return dict(product=value,head=head)

    def create_product(self,db,workspace,payload):
        self.contracts.definition('local-text.schema.json','ProductInput',payload);self.lineage(db,workspace,[payload['source_version']]);source,_=self.store.object(db,workspace,payload['source_version']['id'],'dataset',payload['source_version'])
        if source['snapshot']['base_kind']!='product':raise Failure(422,'请选择商品资料中的一条固定记录。')
        row=next((r for r in source['records'] if r['record_id']==payload['record_id']),None)
        if not row:raise Failure(404,'固定商品记录不存在。','not_found')
        cells={c['field_id']:c['cell'] for c in row['cells']}
        def known(field):
            cell=cells.get(field)
            if not cell or cell['state']!='known' or not isinstance(cell['value'],str) or not cell['value'].strip():raise Failure(422,'商品身份、名称或所选详情字段仍为未知。')
            return cell['value']
        mapping=self.service.policy_ref(db,workspace,source['snapshot']['mapping_version'],'field_mapping')['definition'];identity={field:known(field) for field in mapping['identity_fields']}
        if not identity:raise Failure(422,'商品来源没有共同唯一键定义。')
        matches=0
        for candidate in source['records']:
            values={c['field_id']:c['cell'] for c in candidate['cells']}
            if all(values.get(field,{}).get('state')=='known' and values[field].get('value')==value for field,value in identity.items()):matches+=1
        if matches!=1:raise Failure(422,'该商品身份在固定来源中有重复记录，请先标准化并处理冲突，再选择商品。')
        title=known(payload['title_field'])
        if len(title)>500:raise Failure(422,'商品名称最多500字符。')
        anchor=digest([payload['source_version'],payload['record_id']]);old=db.execute('SELECT id FROM product_heads WHERE workspace=? AND anchor=?',(workspace,anchor)).fetchone()
        selection={k:payload[k] for k in ['title_field','details_field','url_field']}
        if old:
            current=self.read(db,workspace,old[0])
            if current['product']['source_selection']!=selection:raise Failure(409,'该固定记录已有商品，所选名称或详情字段不同，未静默替换。','version_conflict')
            return current
        details=None;url=None
        if payload['details_field']:
            content=known(payload['details_field']).encode();text_content(content);details=self.artifact(db,workspace,content,'text/plain',[payload['source_version']],self.store.origin(db,workspace,payload['source_version']['id']))
        if payload['url_field']:
            url=known(payload['url_field']);parts=urlsplit(url)
            if parts.scheme not in ['http','https'] or not parts.hostname or parts.username or parts.password or len(url)>2000:raise Failure(422,'所选商品链接不是允许保存的HTTP(S)地址。')
        value=self.store.put(db,workspace,'canonical_product',dict(product_id=None,title=title,identity=identity,source_version=payload['source_version'],source_record_id=row['record_id'],source_selection=selection,details_artifact=details,source_url=url,selling_points_version=None,selling_points=[],created_at=now(),evaluation_only=True),origin=self.store.origin(db,workspace,payload['source_version']['id']))
        # The root id is generated by the store, then included in the canonical body hash.
        value['product_id']=value['version']['id'];body={k:v for k,v in value.items() if k!='version'};value['version']['sha256']=digest(body);db.execute('UPDATE objects SET body=? WHERE id=?',(encode(value),value['version']['id']))
        head=dict(product_id=value['product_id'],latest_version=value['version'],revision=1);db.execute('INSERT INTO product_heads VALUES(?,?,?,?)',(workspace,value['product_id'],anchor,encode(head)))
        return dict(product=value,head=head)

    def text_source(self,db,workspace,artifact):
        value,content=self.store.object(db,workspace,artifact['version']['id'],'artifact',artifact['version']);self.lineage(db,workspace,[artifact['version']])
        if value!=artifact or value['media_type']!='text/plain' or digest(content)!=artifact['version']['sha256']:raise Failure(409,'详情附件的类型、字节或固定摘要不符。','version_conflict')
        return text_content(content)

    def prepare(self,db,workspace,payload,current=True):
        if payload.get('calculation_mode','business')!='evaluation' or payload.get('purpose','advertising')!='analytics':raise Failure(403,'广告业务用途尚未核验；请明确选择本地evaluation/analytics试算。','policy_unconfirmed')
        setup=self.setup(db,workspace)
        if not setup['enabled']:raise Failure(503,'本地文本大模型环境未配置。','capability_unverified')
        model,_=self.store.object(db,workspace,payload['model_version']['id'],'text_model',payload['model_version'])
        if model['definition']!=runtime_definition() or payload['model_version']!=setup['model_version']:raise Failure(409,'固定文本模型版本已改变，请重新核对。','version_conflict')
        product=self.product(db,workspace,payload['product_version']);head=self.head(db,workspace,product['product_id'])
        if current and head['latest_version']!=payload['product_version']:raise Failure(409,'商品已有新版本，未覆盖新的编辑。','version_conflict')
        artifact=payload['details_artifact']
        if artifact is None:
            if not payload['product_url'] or payload['product_url']!=product['source_url'] or not product['details_artifact']:raise Failure(422,'该链接没有已保存的授权详情，请提供固定详情文本；不会任意抓取外部网址。')
            artifact=product['details_artifact']
        elif payload['product_url'] and payload['product_url']!=product['source_url']:raise Failure(409,'商品链接与固定来源不一致。','version_conflict')
        text=self.text_source(db,workspace,artifact)
        return dict(product=product,model=model,artifact=artifact,text=text)

    def record_attempt(self,db,workspace,job,payload,prepared,state):
        refs=[payload['product_version'],payload['model_version']]
        context=self.prepare(db,workspace,payload,current=False);refs.append(context['artifact']['version'])
        try:content=encode(prepared).encode()
        except (ValueError,UnicodeEncodeError):raise Failure(502,'模型响应无法有界保存。','internal_error') from None
        if len(content)>65536:raise Failure(502,'模型响应超过保存上限，原输入保留。','internal_error')
        response=self.artifact(db,workspace,content,'application/json',refs)
        db.execute('INSERT INTO text_attempts VALUES(?,?,?)',(workspace,job,encode(dict(job_id=job,state=state,raw_response=response,input_versions=refs,created_at=now()))))
        return response

    def publish(self,db,workspace,payload,prepared,job):
        context=self.prepare(db,workspace,payload);raw=prepared['raw']
        if not isinstance(raw,str) or prepared.get('source_sha256')!=digest(context['text'].encode()) or prepared.get('model_revision')!=LOCK['revision'] or prepared.get('versions')!=VERSIONS or prepared.get('device')!='cpu' or prepared.get('threads')!=8 or prepared.get('ended') is not True:raise Failure(502,'模型响应的固定原文/模型/运行依据不同，原商品未改写。','internal_error')
        for name,maximum in [('input_tokens',4096),('output_tokens',512)]:
            if type(prepared.get(name)) is not int or not 1<=prepared[name]<=maximum:raise Failure(502,'模型token记录无效，原商品未改写。','internal_error')
        for name in ['load_seconds','total_seconds']:
            if type(prepared.get(name)) not in [int,float] or not math.isfinite(prepared[name]) or prepared[name]<0:raise Failure(502,'模型计时记录无效，原商品未改写。','internal_error')
        refs=[payload['product_version'],payload['model_version'],context['artifact']['version']];provenance=self.service.provenance(db,workspace,refs);provenance['model_version']=payload['model_version'];provenance['gaps'].append('原文引句精确不等于商品事实已确认；卖点均待核实，不授予广告用途。')
        source=next(s for s in provenance['inputs'] if s['version']==context['artifact']['version']);points=grounded_points(raw,context['text'],source)
        for point in points:self.contracts.definition('common.schema.json','SellingPoint',point)
        response=self.record_attempt(db,workspace,job,payload,prepared,'succeeded')
        output=self.store.put(db,workspace,'selling_points',dict(input_product_version=payload['product_version'],model_version=payload['model_version'],details_artifact=context['artifact'],selling_points=points,raw_response=response,provenance=provenance,created_at=now(),evaluation_only=True),origin=self.store.origin(db,workspace,payload['product_version']['id']))
        body={k:v for k,v in context['product'].items() if k!='version'};body.update(details_artifact=context['artifact'],selling_points_version=output['version'],selling_points=points,created_at=now())
        product=self.store.put(db,workspace,'canonical_product',body,origin=self.store.origin(db,workspace,payload['product_version']['id']),revision=payload['product_version']['revision']+1)
        head=self.head(db,workspace,product['product_id']);head.update(latest_version=product['version'],revision=head['revision']+1);db.execute('UPDATE product_heads SET body=? WHERE workspace=? AND id=?',(encode(head),workspace,product['product_id']))
        result=dict(requirement_id='REQ-015',operation_id='extractSellingPoints',data=dict(product_version=product['version'],selling_points=points,provenance=provenance));self.contracts.definition('marketing.schemas.json','extractSellingPointsResult',result)
        return result,output['version']
