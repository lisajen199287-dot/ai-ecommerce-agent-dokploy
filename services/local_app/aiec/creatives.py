"""Fixed image/template/copy/review inputs and recoverable image composition."""
from io import BytesIO
from datetime import datetime,timezone
import json
from pathlib import Path
from PIL import Image,features
from .copy_generation import CopyGeneration
from .copy_review import CopyReview
from .creative_render import render
from .image_codec import decode,Rejected,MAX_OUTPUT_BYTES
from .font_resources import FontResources,LOCK
from .templates import Templates
from .store import Failure,digest,encode,now

WARNING='本地公开或虚构资料的排版试算；文案及图片质量仍待复核，不代表事实、平台或广告批准。'


def definition():
    return dict(algorithm='pinned-fonts-grapheme-layout-png-v1',fonts=LOCK,
        source_sha256={n:digest(Path(__file__).with_name(n).read_bytes()) for n in ['creatives.py','creative_render.py','font_resources.py','image_codec.py','templates.py']},codec_versions={name:features.version(name) for name in ['zlib','webp']},
        text_binding=dict(headline='copy.headline',body='copy.body',cta='explicit copy.cta'),overflow='fail_without_truncation',subject_fit='contain_center',training=False)


class Creatives:
    def __init__(self,store,contracts,font_assets_dir=None):
        self.store,self.contracts=store,contracts;self.copies=CopyGeneration(store,contracts);self.reviews=CopyReview(store,contracts);self.templates=Templates(store,contracts);self.fonts=FontResources(font_assets_dir)

    def initialize(self):
        enabled=self.fonts.configured();value=definition()
        with self.store.transaction() as db:
            for workspace in self.store.context(db)['workspaces']:
                w=workspace['id'];key='creative_profile:'+w;old=db.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone();ref=json.loads(old[0]) if old else None
                if not ref or self.store.object(db,w,ref['id'],'render_profile',ref)[0]['definition']!=value:
                    ref=self.store.put(db,w,'render_profile',dict(definition=value,created_at=now(),evaluation_only=True))['version'];db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',(key,encode(ref)))
            db.execute("INSERT OR REPLACE INTO settings VALUES('creative_runtime',?)",(encode(dict(enabled=enabled)),))

    def setup(self,db,w):
        self.copies.selling.authority(db,w)
        return dict(enabled=json.loads(db.execute("SELECT value FROM settings WHERE key='creative_runtime'").fetchone()[0])['enabled'],renderer_version=json.loads(db.execute('SELECT value FROM settings WHERE key=?',('creative_profile:'+w,)).fetchone()[0]),warning=WARNING)

    def lineage(self,db,w,refs):
        seen=self.copies.selling.lineage(db,w,refs)
        for raw in seen:
            ref=json.loads(raw);row=db.execute("SELECT body FROM objects WHERE workspace=? AND id=? AND kind='image_authorization'",(w,ref['id'])).fetchone()
            if not row:continue
            auth=json.loads(row[0]);head=db.execute('SELECT body FROM image_authorizations WHERE workspace=? AND context=?',(w,auth['context'])).fetchone();head=json.loads(head[0]) if head else None
            if not head or not head['active'] or head['version']!=ref:raise Failure(403,'原图片处理许可已撤回或改变，不能继续读取或使用派生素材。','policy_unconfirmed')

    def image(self,db,w,ref):
        value,content=self.store.object(db,w,ref['id'],'artifact',ref)
        if value['media_type'] not in ['image/png','image/webp']:raise Failure(422,'合成需要透明PNG或WebP，请先处理背景或选择透明图。')
        if value['download_state']!='ready' or value['expires_at'] and datetime.fromisoformat(value['expires_at'])<=datetime.now(timezone.utc):raise Failure(403,'透明图片当前不可用或已过期，不能继续使用旧回执。','policy_unconfirmed')
        if not content or digest(content)!=ref['sha256'] or len(content)!=value['byte_length']:raise Failure(409,'商品图片字节数或摘要不同。','version_conflict')
        raw=db.execute("SELECT body FROM objects WHERE workspace=? AND kind='image_source' AND json_extract(body,'$.artifact.version.id')=?",(w,ref['id'])).fetchone()
        processed=db.execute("SELECT body FROM objects WHERE workspace=? AND kind='image_result' AND json_extract(body,'$.result.data.transparent_image.version.id')=?",(w,ref['id'])).fetchone()
        if not raw and not processed:raise Failure(403,'请使用已校验上传的透明图片或实际抠图产物。','policy_unconfirmed')
        refs=[ref]
        if processed:refs += [v['version'] for v in json.loads(processed[0])['result']['data']['provenance']['inputs']]
        self.lineage(db,w,refs)
        return value,content

    def refs(self,payload):return [payload['subject_image']['version'],payload['template_version'],payload['copy_version'],payload['review_version'],payload['render_profile_version']]

    def image_choices(self,db,actor,w,limit,cursor):
        self.copies.selling.authority(db,w);items=[];seen=set()
        for row in db.execute("SELECT kind,body FROM objects WHERE workspace=? AND kind IN ('image_source','image_result') ORDER BY created DESC,id DESC",(w,)):
            value=json.loads(row['body']);processed=row['kind']=='image_result';artifact=value['result']['data']['transparent_image'] if processed else value['artifact'];identifier=artifact['version']['id']
            if identifier in seen or artifact['media_type'] not in ['image/png','image/webp']:continue
            seen.add(identifier);items.append(dict(artifact=artifact,name=value['source_name'] if processed else value['name'],kind='background_result' if processed else 'uploaded',dimensions=value['result']['data']['dimensions'] if processed else value['dimensions'],review_required=True))
        version=dict(id=w,revision=1,sha256=digest(items));page=self.store.page(db,actor,w,encode(dict(resource='creative_image_choices_v1',limit=limit)),items,version,limit,cursor)
        for item in page['items']:self.image(db,w,item['artifact']['version'])
        return page

    def image_detail(self,db,w,identifier):
        value,_=self.store.object(db,w,identifier,'artifact');artifact,content=self.image(db,w,value['version'])
        try:decoded=decode(content,maximum=MAX_OUTPUT_BYTES)
        except Rejected as error:raise Failure(422,str(error)) from None
        minimum,maximum=decoded.image.getchannel('A').getextrema()
        return dict(artifact=artifact,dimensions=dict(width=decoded.image.width,height=decoded.image.height),alpha_min=minimum,alpha_max=maximum,has_transparency=minimum<255,review_required=True),content

    def template_detail(self,db,w,identifier):
        value=self.templates.detail(db,w,identifier,fixed=True);self.lineage(db,w,[value['template']['version'],value['template']['layout_artifact']['version']]);return value

    def freeze(self,db,w,payload):
        frozen=dict(payload,render_profile_version=self.setup(db,w)['renderer_version']);self.prepare(db,w,frozen);return frozen

    def prepare(self,db,w,payload,current=True,runtime=True,verify_fonts=True):
        if payload.get('calculation_mode','business')!='evaluation' or payload.get('purpose','advertising')!='analytics' or payload.get('confirmed_public_or_fictional') is not True:raise Failure(403,'合成需明确本机evaluation/analytics及公开或虚构图片确认，未授予广告用途。','policy_unconfirmed')
        self.copies.selling.authority(db,w)
        ref=payload['render_profile_version'];profile,_=self.store.object(db,w,ref['id'],'render_profile',ref)
        if digest({k:v for k,v in profile.items() if k!='version'})!=ref['sha256']:raise Failure(409,'排版实现版本摘要不同。','version_conflict')
        if runtime:
            setup=self.setup(db,w)
            if not setup['enabled']:raise Failure(503,'固定排版字体环境尚未配置，输入已保留。','capability_unverified')
            if setup['renderer_version']!=ref or profile['definition']!=definition():raise Failure(409,'排版实现已改变，旧任务没有自动切换。','version_conflict')
            if verify_fonts:self.fonts.load()
        image,content=self.image(db,w,payload['subject_image']['version'])
        if image!=payload['subject_image']:raise Failure(409,'透明图片附件引用不同。','version_conflict')
        template=self.templates.detail(db,w,payload['template_version']['id'],fixed=True)
        if template['template']['version']!=payload['template_version'] or digest({k:v for k,v in template['template'].items() if k!='version'})!=payload['template_version']['sha256']:raise Failure(409,'模板版本或摘要不同。','version_conflict')
        if payload['dimensions']!=template['template']['dimensions']:raise Failure(422,'目标尺寸与固定模板不同，请选择匹配尺寸的模板或另存模板修订。')
        copy=self.copies.read_copy(db,w,payload['copy_version']['id'])['copy'];review=self.reviews.for_composition(db,w,payload['review_version']['id'])
        if review['version']!=payload['review_version'] or copy['version']!=payload['copy_version'] or review['result']['data']['review']['content_version']!=payload['copy_version']:raise Failure(409,'文案与词库检查的固定版本不同，请重新检查所选文案。','version_conflict')
        changed=dict(copy_or_dictionary=review['applicability']['state']!='fixed_inputs_unchanged',template=template['head']['current_version']!=payload['template_version'] or template['head']['archived'])
        if current and any(changed.values()):raise Failure(409,'固定输入已有编辑、修订或归档；旧结果只供历史查看，请明确选择并重新检查当前版本。','version_conflict')
        if current and any(f['severity']=='blocking' for f in review['result']['data']['review']['findings']):raise Failure(422,'所选文案仍命中阻断词条，请另存修订并重新检查后合成。')
        refs=self.refs(payload)+[template['template']['layout_artifact']['version'],review['result']['data']['review']['dictionary_version']]
        self.lineage(db,w,refs)
        return dict(content=content,template=template,copy=copy,review=review,refs=refs,changed=changed)

    def execution(self,db,w,payload):
        value=self.prepare(db,w,payload);value['font_data']=self.fonts.load();return value

    def calculate(self,context,check):return render(context['template']['layout'],context['copy'],context['content'],context['font_data'],check)

    def publish(self,db,w,payload,prepared):
        context=self.prepare(db,w,payload);content=prepared['content']
        with Image.open(BytesIO(content)) as saved:
            saved.load()
            if saved.format!='PNG' or dict(width=saved.width,height=saved.height)!=payload['dimensions'] or saved.info or saved.getexif():raise Failure(502,'合成产物与约定尺寸或PNG协议不同，未发布。','internal_error')
        service=self.copies.selling.service;origin=self.store.origin(db,w,payload['subject_image']['version']['id']);artifact=service.artifact(db,w,content,'image/png',context['refs'],origin=origin);provenance=service.provenance(db,w,context['refs'],payload['render_profile_version']);provenance['gaps']+=[WARNING,'预览与下载读取同一PNG；输入修订后旧产物保留为历史，导出需重新核对。']
        if any(l['kind']=='text' and l['role']=='cta' for l in context['template']['layout']['layers']) and not context['copy'].get('cta'):provenance['gaps'].append('固定文案未提供行动文字，模板对应区域留空，没有自动补写。')
        value=self.store.put(db,w,'creative',dict(payload=payload,image=artifact,dimensions=payload['dimensions'],provenance=provenance,placements=prepared['placements'],font_face_index=prepared['font_face_index'],created_at=now(),review_required=True,quality_state='unknown',evaluation_only=True),origin=origin)
        result=dict(requirement_id='REQ-020',operation_id='composeCreative',data=dict(creative_version=value['version'],image=artifact,dimensions=payload['dimensions'],provenance=provenance));self.contracts.definition('marketing.schemas.json','composeCreativeResult',result);return result,value['version']

    def read(self,db,w,identifier,export=False):
        value,_=self.store.object(db,w,identifier,'creative')
        if digest({k:v for k,v in value.items() if k!='version'})!=value['version']['sha256']:raise Failure(409,'固定素材记录摘要不同。','version_conflict')
        self.lineage(db,w,[value['version'],value['image']['version']]);context=self.prepare(db,w,value['payload'],current=export,runtime=False)
        return dict(value,applicability=dict(state='historical_inputs' if any(context['changed'].values()) else 'fixed_inputs_unchanged',changed=context['changed'],explanation=WARNING))

    def artifact_access(self,db,w,artifact):
        row=db.execute("SELECT id FROM objects WHERE workspace=? AND kind='creative' AND json_extract(body,'$.image.version.id')=?",(w,artifact['version']['id'])).fetchone()
        if row:
            value=self.read(db,w,row['id'],export=True);current,content=self.store.object(db,w,artifact['version']['id'],'artifact',artifact['version'])
            if current!=value['image'] or artifact!=current or digest(content)!=artifact['version']['sha256'] or len(content)!=artifact['byte_length']:raise Failure(409,'合成图片内容或附件元数据不同，未导出。','version_conflict')
