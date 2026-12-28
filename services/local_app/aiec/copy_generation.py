"""Fixed selling-point inputs and all-or-nothing persisted copy alternatives."""
import json
from pathlib import Path
from .copy_codec import PROMPT,WARNING,combinations,parse_copy
from .selling_points import SellingPoints,LOCK,VERSIONS
from .text_transport import validate_receipt
from .store import Failure,digest,encode,now


def runtime_definition():
    return dict(algorithm='qwen3-copy-candidates-v1',lock=LOCK,prompt=PROMPT,runtime_versions=VERSIONS,
        source_sha256={n:digest(Path(__file__).with_name(n).read_bytes()) for n in ['copy_codec.py','copy_generation.py','text_infer.py','text_transport.py']},
        decoding=dict(device='cpu',threads=8,do_sample=False,max_input_tokens=4096,max_new_tokens=512,enable_thinking=False),training=False,publication='model_authored_review_required_v1')


class CopyGeneration:
    def __init__(self,store,contracts):self.store,self.contracts=store,contracts;self.selling=SellingPoints(store,contracts)

    def initialize(self):
        with self.store.connection() as db:
            db.executescript('''CREATE TABLE IF NOT EXISTS copy_attempts(workspace TEXT NOT NULL,job TEXT NOT NULL,body TEXT NOT NULL,PRIMARY KEY(workspace,job));
                CREATE TABLE IF NOT EXISTS copy_records(workspace TEXT NOT NULL,id TEXT NOT NULL,body TEXT NOT NULL,PRIMARY KEY(workspace,id));''')
        with self.store.transaction() as db:
            for workspace in self.store.context(db)['workspaces']:
                w=workspace['id'];key='copy_profile:'+w;old=db.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone();ref=json.loads(old[0]) if old else None
                if not ref or self.store.object(db,w,ref['id'],'text_model',ref)[0]['definition']!=runtime_definition():
                    ref=self.store.put(db,w,'text_model',dict(definition=runtime_definition(),created_at=now(),evaluation_only=True))['version'];db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',(key,encode(ref)))
        from .copy_review_library import ReviewLibrary
        ReviewLibrary(self.store,self.contracts).initialize()

    def setup(self,db,w):
        self.selling.authority(db,w)
        return dict(enabled=json.loads(db.execute("SELECT value FROM settings WHERE key='text_runtime'").fetchone()[0])['enabled'],model_version=json.loads(db.execute('SELECT value FROM settings WHERE key=?',('copy_profile:'+w,)).fetchone()[0]),model_name='Qwen3-1.7B / 固定CPU文案模型',maximum_languages=10,maximum_styles=10,maximum_combinations=100,review_required=True,warning=WARNING)

    def source(self,db,w,ref):
        self.selling.lineage(db,w,[ref]);value,_=self.store.object(db,w,ref['id'],'selling_points',ref)
        if not value['selling_points']:raise Failure(422,'固定卖点中没有可生成文案的内容。')
        for point in value['selling_points']:self.contracts.definition('common.schema.json','SellingPoint',point)
        product=self.selling.product(db,w,value['input_product_version']);return value,product

    def prepare(self,db,w,payload):
        if payload.get('calculation_mode','business')!='evaluation' or payload.get('purpose','advertising')!='analytics':raise Failure(403,'文案广告业务用途未核验；请明确使用本机evaluation/analytics试算。','policy_unconfirmed')
        setup=self.setup(db,w)
        if not setup['enabled']:raise Failure(503,'固定文本模型运行环境未配置，原任务保留。','capability_unverified')
        model,_=self.store.object(db,w,payload['model_version']['id'],'text_model',payload['model_version'])
        if payload['model_version']!=setup['model_version'] or model['definition']!=runtime_definition():raise Failure(409,'文案模型版本已改变，未自动切换。','version_conflict')
        source,product=self.source(db,w,payload['selling_points_version']);pairs=combinations(payload)
        inputs=[dict(pair=pair,text=encode(dict(product_title=product['title'],selling_points=[dict(category=p['category'],claim=p['claim'],verification=p['verification']) for p in source['selling_points']],**pair))) for pair in pairs]
        return dict(source=source,product=product,model=model,inputs=inputs)

    def refs(self,payload):return [payload['selling_points_version'],payload['model_version']]

    def begin(self,db,w,job,payload,context):
        body=dict(job_id=job,state='running',requested_pairs=[i['pair'] for i in context['inputs']],responses=[],input_versions=self.refs(payload),started_at=now(),review_required=True)
        old=db.execute('SELECT body FROM copy_attempts WHERE workspace=? AND job=?',(w,job)).fetchone()
        previous=[]
        if old:
            value=self.attempt(db,w,job);previous=value.get('previous_runs',[])+[dict(state=value['state'],responses=value['responses'],started_at=value['started_at'])]
            if len(previous)>10:raise Failure(409,'该任务恢复次数过多，原处理记录保留，请显式创建重试任务。','version_conflict')
        body['previous_runs']=previous
        db.execute('INSERT OR REPLACE INTO copy_attempts VALUES(?,?,?)',(w,job,encode(body)))

    def attempt(self,db,w,job):
        row=db.execute('SELECT body FROM copy_attempts WHERE workspace=? AND job=?',(w,job)).fetchone()
        if not row:raise Failure(404,'该任务尚无可读取的模型处理记录。','not_found')
        value=json.loads(row[0]);self.selling.lineage(db,w,value['input_versions'])
        for run in [value,*value.get('previous_runs',[])]:
            for item in run['responses']:self.selling.lineage(db,w,[item['raw_response']['version']])
        return value

    def record(self,db,w,job,payload,pair,response):
        self.prepare(db,w,payload);body=self.attempt(db,w,job);content=encode(response).encode()
        if len(content)>65536:raise Failure(502,'模型响应超过有界保存上限。','internal_error')
        artifact=self.selling.artifact(db,w,content,'application/json',self.refs(payload));body['responses'].append(dict(pair=pair,raw_response=artifact,received_at=now()));db.execute('UPDATE copy_attempts SET body=? WHERE workspace=? AND job=?',(encode(body),w,job))

    def state(self,db,w,job,state):
        row=db.execute('SELECT body FROM copy_attempts WHERE workspace=? AND job=?',(w,job)).fetchone()
        if not row:return
        body=json.loads(row[0]);body.update(state=state,finished_at=now());db.execute('UPDATE copy_attempts SET body=? WHERE workspace=? AND job=?',(encode(body),w,job))

    def generate(self,context,transport,check,record):
        values=[]
        for item in context['inputs']:
            check();response=transport.run(item['text'],context['model']['definition'],check);check();record(item['pair'],response)
            raw=validate_receipt(response,item['text'],context['model']['definition']);values.append(dict(copy=parse_copy(raw,item['pair']),response=response))
        return values

    def publish(self,db,w,payload,values,job):
        context=self.prepare(db,w,payload);attempt=self.attempt(db,w,job)
        if len(values)!=len(context['inputs']) or len(attempt['responses'])!=len(values):raise Failure(502,'文案组合未全部完成，未保存半组。','internal_error')
        provenance=self.selling.service.provenance(db,w,self.refs(payload)+[context['product']['version']]);provenance['model_version']=payload['model_version'];provenance['gaps'].append(WARNING);copies=[]
        for item,value,received in zip(context['inputs'],values,attempt['responses']):
            copy=parse_copy(validate_receipt(value['response'],item['text'],context['model']['definition']),item['pair'])
            if copy!=value['copy'] or received['pair']!=item['pair']:raise Failure(502,'固定组合与处理记录不符，未保存文案。','internal_error')
            p=dict(provenance);p['inputs']=list(provenance['inputs'])+self.selling.service.provenance(db,w,[received['raw_response']['version']])['inputs']
            saved=self.store.put(db,w,'copy',dict(copy,product_version=context['product']['version'],provenance=p),origin=self.store.origin(db,w,payload['selling_points_version']['id']));self.contracts.definition('common.schema.json','CopyVersion',saved);copies.append(saved)
        collection=self.store.put(db,w,'copy_set',dict(selling_points_version=payload['selling_points_version'],model_version=payload['model_version'],copies=copies,raw_responses=attempt['responses'],provenance=provenance,created_at=now(),review_required=True,quality_state='unknown',evaluation_only=True),origin=self.store.origin(db,w,payload['selling_points_version']['id']))
        for saved in copies:db.execute('INSERT INTO copy_records VALUES(?,?,?)',(w,saved['version']['id'],encode(dict(collection_version=collection['version'],selling_points_version=payload['selling_points_version'],parent_version=None,creation='model_generation',review_required=True,quality_state='unknown'))))
        from .copy_review import CopyReview
        reviewer=CopyReview(self.store,self.contracts)
        for saved in copies:reviewer.automatic(db,w,saved,'model_generation')
        result=dict(requirement_id='REQ-016',operation_id='generateCopy',data=dict(copies=copies,provenance=provenance));self.contracts.definition('marketing.schemas.json','generateCopyResult',result);self.state(db,w,job,'succeeded');return result,collection['version']

    def read_copy(self,db,w,identifier):
        value,_=self.store.object(db,w,identifier,'copy');self.selling.lineage(db,w,[value['version']]);row=db.execute('SELECT body FROM copy_records WHERE workspace=? AND id=?',(w,identifier)).fetchone()
        if not row:raise Failure(404,'文案版本不可访问。','not_found')
        return dict(copy=value,**json.loads(row[0]))

    def collection(self,db,w,identifier):
        value,_=self.store.object(db,w,identifier,'copy_set');self.selling.lineage(db,w,[value['version']])
        for copy in value['copies']:
            current=self.read_copy(db,w,copy['version']['id'])
            if current['copy']!=copy:raise Failure(409,'文案集合与固定文案内容不符。','version_conflict')
        return value

    def edit_input(self,db,w,payload):
        self.contracts.definition('local-copy.schema.json','CopyEdit',payload);parent=self.read_copy(db,w,payload['parent_version']['id'])
        if payload['parent_version']!=parent['copy']['version']:raise Failure(409,'编辑依据与固定文案版本不同。','version_conflict')
        fields=['headline','body']+(['cta'] if 'cta' in payload else [])
        if not payload['headline'].strip() or any('\x00' in payload[k] for k in fields):raise Failure(422,'标题需非空，文案不能含NUL。')
        try:
            for field in fields:payload[field].encode('utf-8')
        except UnicodeEncodeError:raise Failure(422,'编辑文字含无效Unicode字符。') from None
        return parent

    def edit(self,db,w,payload):
        parent=self.edit_input(db,w,payload);old=parent['copy'];provenance=self.selling.service.provenance(db,w,[old['version']]);provenance['model_version']=old['provenance']['model_version'];provenance['gaps']+=[WARNING,'此版本为运营人员编辑另存，未重新调用模型或取得事实/广告批准。']
        content=dict(product_version=old['product_version'],language=old['language'],style=old['style'],headline=payload['headline'],body=payload['body'],provenance=provenance)
        if 'cta' in payload or 'cta' in old:content['cta']=payload.get('cta',old.get('cta',''))
        saved=self.store.put(db,w,'copy',content,origin=self.store.origin(db,w,old['version']['id']),revision=old['version']['revision']+1);self.contracts.definition('common.schema.json','CopyVersion',saved)
        metadata={k:v for k,v in parent.items() if k not in ['copy','automatic_review']};metadata.update(parent_version=old['version'],creation='operator_edit');db.execute('INSERT INTO copy_records VALUES(?,?,?)',(w,saved['version']['id'],encode(metadata)))
        from .copy_review import CopyReview
        record=CopyReview(self.store,self.contracts).automatic(db,w,saved,'operator_edit');metadata['automatic_review']=record['version']
        return dict(copy=saved,**metadata)
