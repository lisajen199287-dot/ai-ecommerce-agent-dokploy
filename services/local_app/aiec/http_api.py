"""Local HTTP identity, JSON/schema boundaries and consistent response envelopes."""
import json
import math
from fastapi.responses import JSONResponse
from jsonschema.exceptions import ValidationError
from .store import Failure,encode,now,uid


class LocalHttp:
    def __init__(self,store,contracts):
        self.store,self.contracts=store,contracts

    def token(self,request):
        if len(request.headers.getlist('authorization'))!=1:
            raise Failure(401,'需要唯一的本地会话身份。','unauthenticated')
        authorization = request.headers.get('authorization', '')
        if not authorization.startswith('Bearer '):
            raise Failure(401, '请先连接本地运行环境。', 'unauthenticated')
        return authorization[7:]

    def envelope(self,workspace, data):
        return dict(data=data, meta=dict(request_id=uid(), workspace_id=workspace, served_at=now()))

    def reply(self,operation, status, workspace, data):
        result = self.envelope(workspace, data)
        try:
            self.contracts.output(operation, status, result)
        except ValidationError:
            raise Failure(500, '服务结果不符合契约，未返回不完整结果。', 'internal_error')
        return JSONResponse(result, status)

    async def json_body(self,request):
        def reject_constant(value):
            raise ValueError('Non-finite JSON number')
        def finite_float(value):
            number = float(value)
            if not math.isfinite(number):
                raise ValueError('Non-finite JSON number')
            return number
        try:
            value=json.loads(await request.body(), parse_constant=reject_constant, parse_float=finite_float)
            encode(value).encode('utf-8')
            return value
        except (ValueError, UnicodeDecodeError, RecursionError):
            raise Failure(422, '需要有效JSON对象。')

    async def body(self,request, operation):
        value = await self.json_body(request)
        self.contracts.input(operation, value)
        return value

    def query(self,request, allowed):
        if set(request.query_params) - set(allowed) or len(request.query_params.multi_items()) != len(request.query_params):
            raise Failure(422, '试算查询参数不存在或重复。')

    def access(self,db, request, workspace):
        if request.query_params and ('/jobs/' in request.url.path or '/artifacts/' in request.url.path):
            raise Failure(422, '当前接口不接收额外查询参数。')
        actor = self.store.actor(db, self.token(request))
        self.store.authorize(db, actor, workspace)
        return actor
