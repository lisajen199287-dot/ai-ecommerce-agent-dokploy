"""Designer layouts with an optional uploaded background, using the shared template catalog."""
from fastapi import Request
from jsonschema.exceptions import ValidationError

from .store import Failure, encode
from .templates import MEDIA_TYPE, parse_layout


def register_creative_library(app, http, templates, images):
    store = http.store
    root = '/local/workspaces/{workspace}/creative-library'

    def card(db, w, detail):
        sources = detail['template']['layout_artifact']['source_versions']
        background = preview = None
        if sources:
            background, _, info = images.source(db, w, sources[0])
            preview = info['preview']
        return dict(id=detail['template_id'], name=detail['template']['name'],
                    tags=detail['template']['style_tags'], layout=detail['layout'],
                    revision=detail['head']['revision'], version=detail['template']['version'],
                    archived=detail['head']['archived'], background=background, preview=preview)

    @app.get(root)
    def catalog(workspace: str, request: Request, archived: bool=False, cursor: str | None=None):
        http.query(request, ['archived', 'cursor'])
        with store.transaction() as db:
            actor = http.access(db, request, workspace)
            page = templates.listing(db, actor, workspace, None, None, None, 24, cursor, archived, True)
            page['items'] = [card(db, workspace, templates.detail(db, workspace, r['head']['id']))
                             for r in page['items']]
            return http.envelope(workspace, page)

    @app.get(root+'/{identifier}')
    def get_current(workspace: str, identifier: str, request: Request):
        http.query(request, [])
        with store.connection() as db:
            db.execute('BEGIN')
            http.access(db, request, workspace)
            return http.envelope(workspace, card(db, workspace, templates.detail(db, workspace, identifier)))

    @app.put(root+'/{identifier}')
    async def save(workspace: str, identifier: str, request: Request):
        http.query(request, [])
        with store.connection() as db:
            http.access(db, request, workspace)
        data = await http.json_body(request)
        if not isinstance(data,dict) or set(data) != {'layout','name','tags','background','expected'}:
            raise Failure(422, '请检查模板名称、风格和排版。')
        raw = encode(data['layout']).encode()
        layout = parse_layout(raw)

        def publish(db, actor):
            refs = []
            ref = data['background']
            if ref is not None:
                if not isinstance(ref, dict) or not isinstance(ref.get('id'),str):
                    raise Failure(422,'请重新选择模板底图。')
                image, _, info = images.source(db, workspace, ref)
                size = info['dimensions']
                if any(size[k] != layout['canvas'][k] for k in ('width','height')):
                    raise Failure(422,'底图尺寸与模板不一致，请上传相同尺寸的图片。')
                refs.append(image['version'])
            artifact = templates.service.artifact(db,workspace,raw,MEDIA_TYPE,refs,origin='unverified_upload')
            payload = dict(name=data['name'], style_tags=data['tags'], expected_version=data['expected'],
                           dimensions={k:layout['canvas'][k] for k in ('width','height')},
                           layout_artifact=artifact, calculation_mode='evaluation', purpose='analytics')
            try:
                http.contracts.input('saveTemplate', payload)
            except ValidationError:
                raise Failure(422,'模板名称、风格或文件信息不完整，请检查后保存。') from None
            templates.save(db,actor,workspace,identifier,payload)
            return 200, card(db, workspace, templates.detail(db,workspace,identifier))

        _, saved = store.command(http.token(request),workspace,'saveCreativeLayout:'+identifier,
                                 request.headers.get('Idempotency-Key'),data,publish)
        return http.envelope(workspace, saved)

