"""Validated layout files, immutable template versions and optimistic maintenance."""
import json
import re
from uuid import UUID
from .service import Service
from .store import Failure, digest, encode, now

MAX_LAYOUT_BYTES = 65536
MEDIA_TYPE = 'application/vnd.aiec.template+json'


def require_template_context(mode,purpose):
    if mode!='evaluation' or purpose!='analytics':
        raise Failure(403,'广告模板业务许可尚未核验；本机排版测试须明确evaluation与analytics，不授予广告用途。','policy_unconfirmed')


def invalid(path, message):
    raise Failure(422, '模板 '+path+'：'+message)


def keys(value, expected, path):
    if not isinstance(value, dict) or set(value) != set(expected):
        invalid(path, '字段须为 '+', '.join(expected)+'，不接收脚本、HTML或外部资源。')


def integer(value, minimum, maximum, path):
    if type(value) is not int or not minimum <= value <= maximum:
        invalid(path, f'须为{minimum}至{maximum}的整数。')


def color(value, path):
    if not isinstance(value,str) or not re.fullmatch(r'#[0-9a-fA-F]{6}',value):
        invalid(path, '须为#加6位十六进制颜色。')


def validate_layout(value):
    keys(value,['format','canvas','layers'],'文件')
    if value['format']!='aiec-template-v1':invalid('format','当前支持aiec-template-v1。')
    canvas=value['canvas'];keys(canvas,['width','height','background'],'canvas')
    for k in ['width','height']:integer(canvas[k],64,4096,'canvas.'+k)
    if canvas['width']*canvas['height']>16_000_000:invalid('canvas','最多1600万像素。')
    color(canvas['background'],'canvas.background')
    if not isinstance(value['layers'],list) or not 2<=len(value['layers'])<=12:invalid('layers','需要2至12个图文位置。')
    ids=set();roles=set()
    for n,layer in enumerate(value['layers']):
        path=f'layers[{n}]'
        if not isinstance(layer,dict):invalid(path,'需要位置对象。')
        kind=layer.get('kind')
        if kind not in ['subject','text']:invalid(path+'.kind','仅支持subject或text。')
        keys(layer,['id','kind','x','y','width','height']+(['role','font_size','color','align'] if kind=='text' else []),path)
        if not isinstance(layer['id'],str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{0,39}',layer['id']) or layer['id'] in ids:invalid(path+'.id','需要不重复的1至40位字母开头标识。')
        ids.add(layer['id'])
        for k in ['x','y']:integer(layer[k],0,4096,path+'.'+k)
        for k in ['width','height']:integer(layer[k],1,4096,path+'.'+k)
        if layer['x']+layer['width']>canvas['width'] or layer['y']+layer['height']>canvas['height']:invalid(path,'位置须完整位于画布内。')
        role='subject' if kind=='subject' else layer['role']
        if not isinstance(role,str) or role not in ['subject','headline','body','cta'] or role in roles:invalid(path+'.role','商品图、标题、说明、行动文字各最多一个。')
        roles.add(role)
        if kind=='text':
            if role not in ['headline','body','cta']:invalid(path+'.role','文字位置仅支持headline、body或cta，不能代替商品图。')
            integer(layer['font_size'],8,400,path+'.font_size');color(layer['color'],path+'.color')
            if layer['font_size']>layer['height']:invalid(path+'.font_size','字号不能高于文字区域。')
            if layer['align'] not in ['left','center','right']:invalid(path+'.align','仅支持left、center、right。')
    if not {'subject','headline'}<=roles:invalid('layers','至少包含商品图subject及标题headline。')
    return value


def parse_layout(content):
    if len(content)>MAX_LAYOUT_BYTES:raise Failure(413,'模板文件超过64KiB上限，原版本保留。')
    def unique(pairs):
        value={}
        for k,v in pairs:
            if k in value:raise ValueError('duplicate field')
            value[k]=v
        return value
    def constant(value):raise ValueError('non-finite')
    try:value=json.loads(content.decode('utf-8'),object_pairs_hook=unique,parse_constant=constant)
    except (ValueError,UnicodeDecodeError,RecursionError):invalid('文件','须为UTF-8 JSON，不能含重复字段、NaN或Infinity。')
    return validate_layout(value)


def starters():
    result=[]
    for name,w,h,bg,fg,tag in [('方形留白',1080,1080,'#FFFFFF','#163F46','简洁'),('竖版陈列',1080,1350,'#F3F6F5','#1D3034','陈列'),('横版图文',1200,628,'#163F46','#FFFFFF','对照')]:
        left=w//2;pad=48
        layout=dict(format='aiec-template-v1',canvas=dict(width=w,height=h,background=bg),layers=[
            dict(id='product',kind='subject',x=pad,y=pad,width=left-pad*2,height=h-pad*2),
            dict(id='title',kind='text',role='headline',x=left,y=pad*2,width=left-pad,height=160,font_size=56,color=fg,align='left'),
            dict(id='description',kind='text',role='body',x=left,y=pad*2+180,width=left-pad,height=120,font_size=28,color=fg,align='left')])
        result.append(dict(name=name,style_tags=[tag],layout=validate_layout(layout)))
    return result


class Templates:
    def __init__(self,store,contracts):
        self.store,self.contracts=store,contracts
        self.service=Service(store,contracts)

    def upload(self,db,workspace,content):
        parse_layout(content)
        return self.service.artifact(db,workspace,content,MEDIA_TYPE,origin='unverified_upload')

    def layout(self,db,workspace,artifact):
        value,content=self.store.object(db,workspace,artifact['version']['id'],'artifact',artifact['version'])
        if value!=artifact or not content or digest(content)!=artifact['version']['sha256']:raise Failure(409,'模板附件内容或元数据与固定版本不同。','version_conflict')
        if value['media_type']!=MEDIA_TYPE:raise Failure(422,'模板需通过template用途上传并校验JSON文件。')
        return parse_layout(content)

    def head(self,db,workspace,identifier):
        row=db.execute('SELECT body FROM templates WHERE workspace=? AND id=?',(workspace,identifier)).fetchone()
        if not row:raise Failure(404,'模板不可访问。','not_found')
        return json.loads(row[0])

    def record(self,db,workspace,ref):
        template,_=self.store.object(db,workspace,ref['id'],'template',ref)
        row=db.execute("SELECT body FROM objects WHERE workspace=? AND kind='template_record' AND json_extract(body,'$.template.version.id')=?",(workspace,ref['id'])).fetchone()
        if not row:raise Failure(404,'模板历史不可访问。','not_found')
        return json.loads(row[0]),template

    def detail(self,db,workspace,identifier,fixed=False):
        if fixed:
            template,_=self.store.object(db,workspace,identifier,'template')
            record,_=self.record(db,workspace,template['version']);head=self.head(db,workspace,record['template_id'])
        else:
            head=self.head(db,workspace,identifier);record,template=self.record(db,workspace,head['current_version'])
        return dict(template_id=head['id'],head=head,template=template,layout=self.layout(db,workspace,template['layout_artifact']),saved_at=record['saved_at'],sequence=record['sequence'])

    def save(self,db,actor,workspace,identifier,payload):
        require_template_context(payload['calculation_mode'],payload['purpose'])
        try:
            if str(UUID(identifier))!=identifier:raise ValueError()
        except ValueError:raise Failure(422,'模板标识须为标准UUID。')
        name=payload['name'].strip();tags=payload['style_tags']
        if not name or any(not t.strip() or len(t.strip())>80 for t in tags):raise Failure(422,'模板名称及风格标签不能为空白。')
        tags=list(dict.fromkeys(t.strip() for t in tags))
        layout=self.layout(db,workspace,payload['layout_artifact'])
        if payload['dimensions']!={k:layout['canvas'][k] for k in ['width','height']}:raise Failure(422,'模板尺寸与JSON画布不同，请核对后保存。')
        row=db.execute('SELECT body FROM templates WHERE workspace=? AND id=?',(workspace,identifier)).fetchone();old=json.loads(row[0]) if row else None
        if old and old['archived']:raise Failure(409,'模板已归档，请恢复后再保存；草稿保留。','version_conflict')
        if payload['expected_version']!=(old['current_version'] if old else None):raise Failure(409,'模板已有新版本，请查看最新版本并核对草稿。','version_conflict')
        if old is None and db.execute('SELECT count(*) FROM templates WHERE workspace=?',(workspace,)).fetchone()[0]>=500:raise Failure(413,'本机每个经营空间最多500个模板；已有版本可继续维护。')
        fields=dict(name=name,dimensions=payload['dimensions'],style_tags=tags,layout_artifact=payload['layout_artifact'])
        if old:
            previous,_=self.store.object(db,workspace,old['current_version']['id'],'template',old['current_version'])
            if all(previous[k]==v for k,v in fields.items()):return previous
        value=self.store.put(db,workspace,'template',fields)
        self.contracts.definition('common.schema.json','TemplateVersion',value)
        at=now();sequence=old['sequence']+1 if old else 1
        self.store.put(db,workspace,'template_record',dict(template_id=identifier,template=value,sequence=sequence,previous_version=old['current_version'] if old else None,saved_at=at,saved_by=actor,evaluation_only=True))
        head=dict(id=identifier,current_version=value['version'],sequence=sequence,revision=old['revision']+1 if old else 1,archived=False,created_at=old['created_at'] if old else at,updated_at=at)
        db.execute('INSERT OR REPLACE INTO templates VALUES(?,?,?)',(workspace,identifier,encode(head)))
        return value

    def archive(self,db,workspace,identifier,payload):
        head=self.head(db,workspace,identifier)
        if type(payload.get('expected_revision')) is not int or type(payload.get('archived')) is not bool or set(payload)!={'expected_revision','archived'}:raise Failure(422,'归档需当前整数修订及布尔archived。')
        if payload['expected_revision']!=head['revision']:raise Failure(409,'模板状态已改变，请刷新后核对。','version_conflict')
        if head['archived']!=payload['archived']:
            head.update(archived=payload['archived'],revision=head['revision']+1,updated_at=now());db.execute('UPDATE templates SET body=? WHERE workspace=? AND id=?',(encode(head),workspace,identifier))
        return head

    def listing(self,db,actor,workspace,width,height,style,limit,cursor,archived=False,local=False):
        items=[]
        for row in db.execute('SELECT body FROM templates WHERE workspace=? ORDER BY json_extract(body,\'$.updated_at\') DESC,id DESC',(workspace,)):
            head=json.loads(row[0])
            if head['archived']!=archived:continue
            template,_=self.store.object(db,workspace,head['current_version']['id'],'template',head['current_version'])
            if width is not None and template['dimensions']['width']!=width or height is not None and template['dimensions']['height']!=height or style is not None and style.casefold() not in [t.casefold() for t in template['style_tags']]:continue
            items.append(dict(head=head,template=template) if local else template)
        scope=encode(dict(resource='templates',width=width,height=height,style=style,limit=limit,archived=archived,local=local))
        ref=dict(id=workspace,revision=1,sha256=digest(items))
        return self.store.page(db,actor,workspace,scope,items,ref,limit,cursor)

    def history(self,db,actor,workspace,identifier,limit,cursor):
        self.head(db,workspace,identifier)
        items=[json.loads(row[0]) for row in db.execute("SELECT body FROM objects WHERE workspace=? AND kind='template_record' AND json_extract(body,'$.template_id')=? ORDER BY created DESC,id DESC",(workspace,identifier))]
        ref=dict(id=identifier,revision=1,sha256=digest(items));return self.store.page(db,actor,workspace,encode(dict(resource='template_history',id=identifier,limit=limit)),items,ref,limit,cursor)
