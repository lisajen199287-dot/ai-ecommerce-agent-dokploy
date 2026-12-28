"""Product details -> saved selling points -> three reviewed draft alternatives."""
import re
from fastapi import Request, Response
from starlette.concurrency import run_in_threadpool

from . import guided_copy as copy, model_gateway as gateway
from .store import Failure, digest
from .text_codec import text_content


def register_guided_copy(app, http, selling, reader, publish_page, templates, images):
    store = http.store
    root = '/local/workspaces/{workspace}/guided-copy'

    def guard(db, request, w):
        http.access(db, request, w)
        selling.authority(db, w)

    async def payload(request, w, keys):
        http.query(request, [])
        with store.connection() as db:
            guard(db, request, w)
        body = await http.json_body(request)
        if not isinstance(body, dict) or set(body) != set(keys) or any(not isinstance(x,str) for x in body.values()):
            raise Failure(422, '请检查提交的商品或文案内容。')
        return body

    @app.post(root+'/creative')
    async def creative(workspace: str, request: Request):
        body = await payload(request, workspace, ['prompt','style'])
        prompt, style = body['prompt'].strip(), body['style']
        if not prompt or len(prompt)>12000 or style not in copy.STYLES:
            raise Failure(422, '请输入创意提示词并选择文案风格。')
        # Prompt-only creation does not extract, save or require product selling points.
        words = await run_in_threadpool(copy.infer, 'creative', dict(创意提示词=prompt,文案风格=style))
        if not words['title'] or not words['text']:
            raise Failure(502, '文本模型返回的文案不完整，请重试。')
        with store.connection() as db:
            guard(db,request,workspace)
            checks = copy.review(selling,db,workspace,[words['title'],words['text']])
            return http.envelope(workspace, dict(**words, style=style, risks=checks[0]+checks[1]))

    def product_pixels(db, w, identifier):
        if not identifier:
            return None
        result, _ = store.object(db, w, identifier, 'image_result')
        artifact = result['result']['data']['transparent_image']
        source, model, quality, permission = artifact['source_versions']
        auth = images.authorization(db, w, dict(source_image=result['source_image'],
                                                model_version=model, quality_policy_version=quality))
        if (source != result['source_image']['version'] or not auth or not auth['active']
                or auth['version'] != permission):
            raise Failure(403, '这张图的处理授权已失效，请重新上传。')
        ref = artifact['version']
        saved, content = store.object(db, w, ref['id'], 'artifact', ref)
        if (saved != artifact or not content or digest(content) != ref['sha256']
                or saved['media_type'] != 'image/png'):
            raise Failure(409, '抠图结果无法读取，请重新上传。')
        return content

    def design_inputs(db, w, identifier, version):
        if identifier in gateway.PRESETS:
            width, height, placement = gateway.PRESETS[identifier]
            return gateway.TONES[identifier]+'。'+placement, width, height, None
        record = templates.detail(db, w, identifier)
        template = record['template']
        if record['head']['archived'] or template['version']['id'] != version:
            raise Failure(409, '模板已变更，请重新选择。')
        layout = record['layout']
        canvas = layout['canvas']
        width, height = canvas['width'], canvas['height']
        refs = template['layout_artifact']['source_versions']
        background = images.source(db, w, refs[0])[1] if refs else None
        direction = ['风格为'+'、'.join(template['style_tags'])+'，画布底色'+canvas['background']+'。']
        for layer in layout['layers']:
            role = {'headline':'主标题', 'body':'正文', 'cta':'行动文字', 'subject':'主体'}[layer.get('role','subject')]
            x = (layer['x'] + layer['width']/2) / width
            y = (layer['y'] + layer['height']/2) / height
            direction.append(f'{role}中心距左{x:.0%}、距顶{y:.0%}，占画面宽度约{layer["width"]/width:.0%}。')
            if layer.get('color'):
                direction.append('文字颜色'+layer['color']+'。')
        return ''.join(direction), width, height, background

    @app.post(root+'/visual')
    async def visual(workspace: str, request: Request):
        body = await payload(request,workspace,['prompt','title','text','cutoutId','templateId','templateVersion'])
        prompt, title, text = (body[k].strip() for k in ('prompt','title','text'))
        if not text or len(prompt)>12000 or max(len(title),len(text))>2000:
            raise Failure(422,'请检查海报文案长度。')
        with store.connection() as db:
            db.execute('BEGIN')
            guard(db,request,workspace)
            product = product_pixels(db,workspace,body['cutoutId'])
            direction,width,height,template = design_inputs(db,workspace,body['templateId'],body['templateVersion'])
        image = await run_in_threadpool(gateway.visual,prompt or title or text,title,text,direction,
                                        width,height,product,template)
        with store.connection() as db:
            guard(db,request,workspace)
        return Response(content=image, media_type='image/png', headers={
            'Cache-Control':'private, no-store','X-AIEC-Image-Model':gateway.IMAGE_MODEL})

    @app.post(root+'/extract')
    async def extract(workspace: str, request: Request):
        w = workspace
        value = (await payload(request, w, ['source']))['source'].strip()
        if not value:
            raise Failure(422, '请粘贴商品详情或商品链接。')

        def check():
            with store.connection() as db:
                guard(db, request, w)

        page = None
        if re.match(r'^https?://', value, re.I):
            with store.connection() as db:
                row = db.execute('SELECT id FROM product_heads WHERE workspace=? AND anchor=?',
                                 (w, digest(['product-page-url', value]))).fetchone()
                expected = selling.head(db,w,row[0])['latest_version'] if row else None
            try:
                page = await run_in_threadpool(reader.read, value, check)
            except Failure as err:
                if err.status in (413,422,502,504):
                    raise Failure(err.status, '无法读取该商品详情。请使用公开的 HTTPS 商品详情页，或直接粘贴商品文字。') from None
                raise
            text = page['details']
        else:
            text = text_content(value.encode())
        answer = await run_in_threadpool(copy.infer, 'extract', text)
        with store.transaction() as db:
            guard(db, request, w)
            if page:
                product = publish_page(db, w, dict(url=value, expected_version=expected), page)['product']
            else:
                title = answer['商品名称']
                if not title or title not in text or len(title)>100:
                    title = re.split(r'[\n，。；,;]', text, maxsplit=1)[0].strip()[:60] or text[:40]
                product = copy.text_product(selling, db, w, text, title)
            saved = copy.save_points(selling, db, w, product, text, answer)
            return http.envelope(w, copy.summary(saved))

    @app.post(root+'/generate')
    async def generate(workspace: str, request: Request):
        w = workspace
        body = await payload(request, w, ['id','version'])
        def current(db):
            guard(db, request, w)
            product = selling.read(db, w, body['id'])['product']
            if product['version']['id'] != body['version'] or not product.get('selling_points_version'):
                raise Failure(409, '商品卖点已变更，请重新选择商品。')
            return product
        with store.connection() as db:
            product = current(db)
            data = dict(商品名称=product['title'])
            for label, category in copy.FIELDS.items():
                claims = [p['claim'] for p in product['selling_points'] if p['category']==category]
                if claims:
                    data[label] = claims
        result = await run_in_threadpool(copy.infer, 'write', data)
        texts = [result[style] for style in copy.STYLES]
        if len(set(texts)) != len(texts) or any(not t for t in texts):
            raise Failure(502, '没有生成三条不同的文案，请重试。')
        with store.connection() as db:
            current(db)
            issues = copy.review(selling, db, w, texts)
            return http.envelope(w, [dict(style=style, text=text, risks=risks)
                                     for style,text,risks in zip(copy.STYLES, texts, issues)])

    @app.post(root+'/check')
    async def check_edit(workspace: str, request: Request):
        text = (await payload(request, workspace, ['text']))['text']
        if len(text)>2000 or '\0' in text:
            raise Failure(422, '文案最多 2000 字。')
        with store.connection() as db:
            guard(db, request, workspace)
            return http.envelope(workspace, copy.review(selling, db, workspace, [text])[0])
