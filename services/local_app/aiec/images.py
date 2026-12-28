"""Fixed image inputs, local-use attestations and atomic image result publication."""
import hashlib
import json
import math
from pathlib import Path
from .contracts import Contracts
from .image_codec import decode, preview, inspect_output, Rejected
from .service import Service
from .store import Failure, digest, encode, now

ROOT = Path(__file__).resolve().parents[3]
LOCK = json.loads((ROOT/'experiments/background-runtime/model-lock.json').read_text())
SAMPLES = json.loads((ROOT/'fixtures/image-samples-20261030/manifest.json').read_text())['samples']
VERSIONS = dict(onnx='1.23.2', onnxruntime='1.31.1', numpy='2.3.5')
GAPS = ['当前为本机公开或虚构图片的技术处理，未核验商家商品质量标准。',
        '模型可能保留手、工具和透明物内部背景；前景不等于运营人员指定的SKU。',
        '无自然alpha真值、精细修边或透明材质质量结论；结果必须人工复核。']


def require_image_context(payload):
    mode,purpose=payload.get('calculation_mode'),payload.get('purpose')
    if mode=='business' and purpose=='advertising':
        raise Failure(403,'真实广告素材用途尚未核验，请明确选择本地图片试算。','policy_unconfirmed')
    if mode!='evaluation' or purpose!='analytics':
        raise Failure(403,'本地图片试算需明确evaluation和analytics；不能改用途绕过广告来源核验。','policy_unconfirmed')


def runtime_definition():
    code = {n:digest(Path(__file__).with_name(n).read_bytes()) for n in ['image_codec.py','image_infer.py','image_runner.py']}
    return dict(algorithm='birefnet-lite-fixed-cpu-v1', lock=LOCK, provider='CPUExecutionProvider',
        runtime_versions=VERSIONS, source_sha256=code, training=False, production_default=False)


class Images:
    def __init__(self, store, contracts=None):
        self.store, self.contracts = store, contracts or Contracts()
        self.service = Service(store, self.contracts)

    def initialize(self, enabled=False):
        definitions = dict(model=runtime_definition(), quality=dict(algorithm='alpha-observation-v1',
            original_visible_rgb_preserved=True, existing_alpha_constrained=True,
            quantization='uint8 sigmoid; bilinear resize', confidence_calibrated=False,
            natural_alpha_ground_truth=False, business_thresholds=None, review_required=True,
            limits=dict(input_bytes=12_000_000, pixels=24_000_000, output_bytes=128_000_000)))
        with self.store.transaction() as db:
            for workspace in self.store.context(db)['workspaces']:
                w = workspace['id']; key = 'image_profile:' + w
                old = db.execute('SELECT value FROM settings WHERE key=?', (key,)).fetchone()
                refs = json.loads(old['value']) if old else None
                if not refs or not all(self.store.object(db,w,refs[k]['id'],'image_'+k,refs[k])[0]['definition']==v for k,v in definitions.items()):
                    refs = {k:self.store.put(db,w,'image_'+k,dict(definition=v,created_at=now(),evaluation_only=True))['version'] for k,v in definitions.items()}
                    db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',(key,encode(refs)))
            db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',('image_runtime',encode(dict(enabled=enabled,signature=digest(definitions['model'])))))

    def setup(self, db, workspace):
        refs = json.loads(db.execute('SELECT value FROM settings WHERE key=?',('image_profile:'+workspace,)).fetchone()[0])
        runtime = json.loads(db.execute("SELECT value FROM settings WHERE key='image_runtime'").fetchone()[0])
        return dict(enabled=runtime['enabled'], model_version=refs['model'],quality_policy_version=refs['quality'],
            model_name='BiRefNet_lite / 固定CPU静态图',purpose='analytics',training=False,review_required=True,
            limits=dict(bytes=12_000_000,pixels=24_000_000,output_bytes=128_000_000),gaps=GAPS,
            samples=[{k:v for k,v in s.items() if k!='cache_relative'} for s in SAMPLES])

    def upload(self, db, workspace, content, filename, sample=None):
        try: item = decode(content)
        except Rejected as error: raise Failure(422,str(error)) from None
        artifact = self.service.artifact(db,workspace,content,item.media_type,origin='unverified_upload')
        small = self.service.artifact(db,workspace,preview(item.image),'image/png',[artifact['version']],origin='unverified_upload')
        name = ''.join(c for c in filename.replace('\\','/').split('/')[-1] if c.isprintable())[:100] or '本地图片'
        self.store.put(db,workspace,'image_source',dict(artifact=artifact,preview=small,name=name,
            dimensions=dict(width=item.image.width,height=item.image.height),oriented=item.oriented,
            created_at=now(),sample=sample,source_classification='unverified_upload',evaluation_only=True))
        return artifact

    def source(self, db, workspace, ref):
        value,content = self.store.object(db,workspace,ref['id'],'artifact',ref)
        if value['media_type'] not in ['image/png','image/jpeg','image/webp']:
            raise Failure(422,'固定来源不是已解码的本地图片。')
        row=db.execute("SELECT body FROM objects WHERE workspace=? AND kind='image_source' AND json_extract(body,'$.artifact.version.id')=?",(workspace,ref['id'])).fetchone()
        if not row: raise Failure(403,'此图片没有本机上传校验依据。','policy_unconfirmed')
        metadata=json.loads(row[0])
        if digest(content)!=ref['sha256'] or metadata['artifact']!=value:
            raise Failure(409,'图片摘要或元数据已改变。','version_conflict')
        return value,content,metadata

    def authorization_key(self,payload):
        return digest([payload['source_image']['version'],payload['model_version'],payload['quality_policy_version']])

    def authorization(self,db,workspace,payload):
        row=db.execute('SELECT body FROM image_authorizations WHERE workspace=? AND context=?',(workspace,self.authorization_key(payload))).fetchone()
        return json.loads(row[0]) if row else None

    def validate_context(self,db,workspace,payload,current=True):
        require_image_context(payload)
        setup=self.setup(db,workspace)
        if not setup['enabled']: raise Failure(503,'本地图片模型环境尚未配置，原图片已保留。','capability_unverified')
        model,_=self.store.object(db,workspace,payload['model_version']['id'],'image_model',payload['model_version'])
        quality,_=self.store.object(db,workspace,payload['quality_policy_version']['id'],'image_quality',payload['quality_policy_version'])
        if current and (setup['model_version']!=payload['model_version'] or setup['quality_policy_version']!=payload['quality_policy_version']):
            raise Failure(409,'模型或质量协议已有新版本，请重新核对并确认。','version_conflict')
        if model['definition']!=runtime_definition(): raise Failure(409,'固定模型实现已改变，旧任务未自动切换算法。','version_conflict')
        artifact,content,source=self.source(db,workspace,payload['source_image']['version'])
        if artifact!=payload['source_image']: raise Failure(409,'图片附件引用的类型、字节数或版本不一致。','version_conflict')
        return model,quality,source,content

    def authorize(self,db,actor,workspace,payload):
        if payload.get('confirmed_public_or_fictional',False) is not True:
            raise Failure(403,'需确认当前为允许本地处理的公开或虚构测试图片。','policy_unconfirmed')
        self.validate_context(db,workspace,payload)
        context=self.authorization_key(payload)
        existing=self.authorization(db,workspace,payload)
        if existing and existing['active']:return existing
        value=self.store.put(db,workspace,'image_authorization',dict(context=context,source_image=payload['source_image']['version'],
            model_version=payload['model_version'],quality_policy_version=payload['quality_policy_version'],
            purpose='analytics',scope='local_public_or_fictional_image_only',execution_kind='image_inference',training=False,
            production_rights_verified=False,created_by=actor,created_at=now()))
        head=dict(version=value['version'],active=True,context=context)
        db.execute('INSERT OR REPLACE INTO image_authorizations VALUES(?,?,?)',(workspace,context,encode(head)))
        return head

    def revoke(self,db,workspace,identifier):
        auth,_=self.store.object(db,workspace,identifier,'image_authorization')
        row=db.execute('SELECT body FROM image_authorizations WHERE workspace=? AND context=?',(workspace,auth['context'])).fetchone()
        head=json.loads(row[0])
        if head['version']!=auth['version']: raise Failure(409,'此许可已有新版本，请核对当前来源。','version_conflict')
        head['active']=False
        db.execute('UPDATE image_authorizations SET body=? WHERE workspace=? AND context=?',(encode(head),workspace,auth['context']))
        return head

    def prepare(self,db,workspace,payload):
        self.validate_context(db,workspace,payload)
        auth=self.authorization(db,workspace,payload)
        if not auth or not auth['active'] or payload.get('_image_authorization') and payload['_image_authorization']!=auth['version']:
            raise Failure(403,'当前图片/模型/协议的本地处理许可缺失、撤回或已改变，请重新核对。','policy_unconfirmed')
        self.store.object(db,workspace,auth['version']['id'],'image_authorization',auth['version'])
        return [payload['source_image']['version'],payload['model_version'],payload['quality_policy_version'],auth['version']]

    def execution(self,db,workspace,payload):
        self.prepare(db,workspace,payload)
        model,quality,source,content=self.validate_context(db,workspace,payload)
        return dict(content=content,source=source,model=model,quality=quality)

    def publish(self,db,workspace,payload,prepared):
        execution=self.execution(db,workspace,payload)
        try: decoded=decode(execution['content']); output,measurements=inspect_output(decoded,prepared['transparent'],prepared['alpha'])
        except Rejected as error: raise Failure(502,str(error),'internal_error') from None
        observation=prepared['observation']
        if observation.get('algorithm')!='birefnet-lite-fixed-cpu-v1' or observation.get('source_sha256')!=payload['source_image']['version']['sha256'] or observation.get('model_sha256')!=LOCK['sha256'] or observation.get('provider')!='CPUExecutionProvider' or observation.get('runtime_versions')!=VERSIONS:
            raise Failure(502,'模型回执与固定输入/静态图/运行时不同，未发布产物。','internal_error')
        for key in ['inference_seconds','load_seconds','total_seconds','peak_rss_kib']:
            if isinstance(observation.get(key),bool) or not isinstance(observation.get(key),(int,float)) or not math.isfinite(observation[key]) or observation[key]<0:
                raise Failure(502,'模型回执含无效资源或时间记录。','internal_error')
        refs=self.prepare(db,workspace,payload);origin=self.store.origin(db,workspace,refs[0]['id'])
        artifact=self.service.artifact(db,workspace,prepared['transparent'],'image/png',refs,origin=origin)
        mask=self.service.artifact(db,workspace,prepared['alpha'],'image/png',refs,origin=origin)
        small=self.service.artifact(db,workspace,preview(output),'image/png',[artifact['version']],origin=origin)
        provenance=self.service.provenance(db,workspace,refs,payload['quality_policy_version']);provenance['model_version']=payload['model_version'];provenance['gaps']=GAPS
        provenance['inputs'][0]['policy_ref']=refs[-1]
        finished=now();window=dict(start=prepared['started_at'],end=finished,time_zone='UTC',market='local_image_test')
        sources=provenance['inputs'][:1];metrics=[]
        values={**measurements,'inference_seconds':observation['inference_seconds'],'subject_completeness':None}
        for k,v in values.items():
            value=dict(state='known',value=v) if v is not None else dict(state='unknown',value=None,reason='无确认商品样本和自然alpha真值，不能推导主体完整性得分。')
            metrics.append(dict(key=k,definition_version=payload['quality_policy_version'],value=value,
                unit='seconds' if k.endswith('seconds') else 'ratio' if k.endswith('fraction') or k=='foreground_fraction_at_128' else 'count' if k.startswith('alpha_') else 'score',
                currency=None,numerator=None,denominator=None,window=window,sources=sources))
        warnings=list(GAPS)
        if measurements['transparent_fraction']==0:warnings.append('未产生完全透明像素，请核对是否仍保留原背景。')
        if decoded.image.getchannel('A').getextrema()[0]<255:warnings.append('原图已有透明度，本次再次约束可能使软边二次衰减。')
        diagnostic=self.service.artifact(db,workspace,encode(dict(observation=observation,measurements=measurements,warnings=warnings,source_image=payload['source_image'],model_version=payload['model_version'],quality_policy_version=payload['quality_policy_version'],authorization=refs[-1],review_required=True,processed_at=finished)).encode(),'application/json',refs,origin=origin)
        result=dict(requirement_id='REQ-018',operation_id='removeImageBackground',data=dict(transparent_image=artifact,
            dimensions=dict(width=output.width,height=output.height),quality=metrics,review_required=True,provenance=provenance))
        self.contracts.definition('marketing.schemas.json','removeImageBackgroundResult',result)
        wrapper=self.store.put(db,workspace,'image_result',dict(result=result,source_image=payload['source_image'],
            preview=small,mask=mask,diagnostic=diagnostic,source_name=execution['source']['name'],created_at=finished,warnings=warnings),origin=origin)
        return result,wrapper['version']
