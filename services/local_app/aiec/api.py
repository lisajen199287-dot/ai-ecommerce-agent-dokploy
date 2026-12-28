import json
import math
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from jsonschema.exceptions import ValidationError
from starlette.exceptions import HTTPException

from .contracts import Contracts
from .http_api import LocalHttp
from .support_routes import register_support_routes
from .package_routes import register_package_routes
from .tag_knowledge_routes import register_tag_knowledge_routes
from .connections import Connections
from .pipeline import MAX_BYTES, parse_csv
from .profit import Profit
from .forecast import Forecast
from .sales_forecast import SalesForecast
from .event_calendar import Calendar
from .profiles import Profiles
from .profile_plans import ProfilePlans
from .audiences import Audiences, analysis_context
from .images import Images, SAMPLES
from .image_runner import ImageRunner
from .image_codec import MAX_IMAGE_BYTES
from .templates import Templates, MAX_LAYOUT_BYTES, starters, require_template_context
from .service import Service, require_analytics
from .policies import Policies
from .policy_actions import PolicyActions
from .selling_points import SellingPoints
from .text_runner import TextRunner
from .copy_generation import CopyGeneration
from .copy_review import CopyReview
from .creatives import Creatives
from .budget import Budget
from .concepts import Concepts
from .store import Failure, Store, digest, encode, now, problem, uid


class BodyLimit:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        size = 0
        limit = MAX_IMAGE_BYTES if scope.get('method') == 'POST' and scope.get('path', '').endswith('/artifacts') else MAX_BYTES
        if scope.get('method')=='POST' and scope.get('path','').startswith('/local/workspaces/') and scope.get('path','').endswith('/scenarios/events'):limit=8*1024*1024
        if scope.get('method')=='POST' and scope.get('path','').startswith('/v1/workspaces/') and scope.get('path','').endswith('/messages:ingest'):limit=8*1024*1024
        if scope.get('method')=='POST' and scope.get('path','').startswith('/local/workspaces/') and scope.get('path','').endswith('/support/fixtures/ingest'):limit=8*1024*1024

        if scope.get('method')=='POST' and scope.get('path','').startswith('/local/workspaces/') and scope.get('path','').endswith(('/care/answer','/care/product')):limit=5*1024*1024

        async def limited():
            nonlocal size
            message = await receive()
            size += len(message.get('body', b''))
            if size > limit + 65536:
                raise Failure(413, '请求超过本地文件上限。')
            return message
        await self.app(scope, limited, send)


def create_app(data_dir, shopify_credentials=None, forecast_python=None, image_python=None, image_assets_dir=None,text_python=None,text_assets_dir=None,creative_font_assets_dir=None,api_profiles=(),mysql_profiles=(),scenario_receiver_profile=None,support_adapter_profile=None,product_page_profile=None,notification_receiver_profile=None,risk_news_profile=None,content_python=None,content_assets_dir=None,review_python=None,review_assets_dir=None,entity_python=None,entity_assets_dir=None,intent_python=None,intent_assets_dir=None,meaning_python=None,meaning_assets_dir=None,emotion_python=None,emotion_assets_dir=None,speech_python=None,speech_library=None,speech_data_dir=None,package_authority_profile=None,*,bootstrap_store=None):
    app = FastAPI(title='AIEC local application', docs_url=None, redoc_url=None, openapi_url=None)
    store, contracts = bootstrap_store or Store(data_dir), Contracts()
    store.package_authority_profile=package_authority_profile
    http=LocalHttp(store,contracts)
    from .market_routes import register_market
    register_market(app,http)
    tag_knowledge=register_tag_knowledge_routes(app,http)
    from .notification_routes import register_notification_routes
    from .risk_news import RiskNewsReader
    risk_reader=RiskNewsReader(risk_news_profile)
    notifications=register_notification_routes(app,http,notification_receiver_profile,risk_reader);app.state.notifications=notifications
    from .supply_risk_routes import register_supply_risk_routes
    supply_risks=register_supply_risk_routes(app,http,notifications,risk_reader);app.state.supply_risks=supply_risks
    from .alert_routes import register_alert_routes
    app.state.alerts=register_alert_routes(app,http)
    from .report_export_routes import register_report_export_routes
    report_exports=register_report_export_routes(app,http,creative_font_assets_dir);app.state.report_exports=report_exports
    from .report_routes import register_report_routes
    reports=register_report_routes(app,http);app.state.reports=reports
    from .dashboard_routes import register_dashboard_routes
    app.state.dashboards=register_dashboard_routes(app,http)
    from .competitor_monitor_routes import register_competitor_monitor_routes
    app.state.competitor_monitors=register_competitor_monitor_routes(app,http)
    from .competitor_collection_routes import register_competitor_collection_routes
    competitor_collections=register_competitor_collection_routes(app,http,product_page_profile)
    app.state.competitor_collections=competitor_collections
    from .review_routes import register_review_routes
    review_analysis=register_review_routes(app,http,review_python,review_assets_dir);app.state.review_analysis=review_analysis
    from .differentiation_routes import register_differentiation_routes
    differentiation=register_differentiation_routes(app,http);app.state.differentiation=differentiation
    from .strategy_extensions import StrategyExtensions
    strategies=StrategyExtensions(app,http)
    from .marketing_routes import register_marketing_routes
    marketing=register_marketing_routes(app,http);app.state.marketing=marketing
    from .content_recommendation_routes import register_content_recommendation_routes
    content_recommendations=register_content_recommendation_routes(app,http,content_python,content_assets_dir);app.state.content_recommendations=content_recommendations
    from .recommendation_update_routes import register_recommendation_update_routes
    recommendation_updates=register_recommendation_update_routes(app,http);app.state.recommendation_updates=recommendation_updates
    from .product_potential_routes import register_product_potential_routes
    product_potential=register_product_potential_routes(app,http);app.state.product_potential=product_potential
    from .supply_demand_routes import register_supply_demand_routes
    supply_demand=register_supply_demand_routes(app,http);app.state.supply_demand=supply_demand
    token,envelope,reply=http.token,http.envelope,http.reply
    json_body,body,access=http.json_body,http.body,http.access
    profit_query=http.query
    service = Service(store, contracts);service.supply_risks=supply_risks
    connections = Connections(store, contracts)
    profit = Profit(store, contracts)
    profit.initialize()
    calendar = Calendar(store,contracts)
    calendar.initialize()
    profiles = Profiles(store, contracts)
    profile_plans = ProfilePlans(profiles)
    audiences = Audiences(store, contracts)
    image_assets_dir = Path(image_assets_dir) if image_assets_dir else None
    images = Images(store, contracts)
    images.initialize(ImageRunner(image_python,image_assets_dir).configured())
    templates = Templates(store, contracts)
    from .creative_library import register_creative_library
    register_creative_library(app, http, templates, images)
    forecast = Forecast(store, contracts)
    forecast.initialize()
    if shopify_credentials:
        connections.register_local(shopify_credentials)
    for path in api_profiles:
        connections.register_api_local(path)
    for path in mysql_profiles:
        connections.register_mysql_local(path)
    policies=Policies(store,contracts)
    policies.initialize()
    policy_actions=PolicyActions(store,contracts)
    policy_actions.initialize()
    selling=SellingPoints(store,contracts)
    selling.initialize(TextRunner(text_python,text_assets_dir).configured())
    from .product_page_routes import register_product_page_routes
    reader, publish_page = register_product_page_routes(app,http,selling,product_page_profile)
    from .guided_copy_routes import register_guided_copy
    register_guided_copy(app,http,selling,reader,publish_page,templates,images)
    copies=CopyGeneration(store,contracts);copies.initialize()
    copy_reviews=CopyReview(store,contracts)
    creatives=Creatives(store,contracts,creative_font_assets_dir);creatives.initialize()
    budget=Budget(store,contracts);budget.initialize()
    concepts=Concepts(store,contracts);concepts.initialize()
    packages=register_package_routes(app,store,contracts,http)
    from .seeds import Seeds
    seeds=Seeds(store,contracts);seeds.initialize()
    from .lookalike import Lookalike
    lookalike=Lookalike(store,contracts);lookalike.initialize()
    from .scenarios import Scenarios
    from .scenario_receiver import ReceiverClient
    scenarios=Scenarios(store,contracts,ReceiverClient(scenario_receiver_profile));scenarios.initialize()
    app.state.scenarios=scenarios
    from .guided_strategy_routes import register_guided_strategy
    register_guided_strategy(app,http,scenarios.look)
    from .support_context import SupportContext
    support_context=SupportContext(store,contracts,support_adapter_profile);support_context.initialize()
    app.state.support_context=support_context
    app.state.store = store
    app.add_middleware(BodyLimit)

    @app.middleware('http')
    async def local_boundary(request, call_next):
        try:
            host = urlsplit('http://' + request.headers.get('host', '')).hostname
        except ValueError:
            host = None
        origin = request.headers.get('origin')
        if host not in ['127.0.0.1', 'localhost'] or origin and origin not in [
                'http://127.0.0.1:5175', 'http://localhost:5175',
                'http://127.0.0.1:8787', 'http://localhost:8787']:
            return JSONResponse(problem(Failure(403, '只允许本机工作台访问。', 'forbidden')), 403)
        if request.headers.get('X-AIEC-Local') != '1':
            return JSONResponse(problem(Failure(403, '需要本地工作台请求标识。', 'forbidden')), 403)
        response = await call_next(request)
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        return response

    @app.exception_handler(Failure)
    async def failure_handler(request, error):
        return JSONResponse(problem(error), error.status)

    @app.exception_handler(ValidationError)
    async def schema_handler(request, error):
        return JSONResponse(problem(Failure(422, '字段或引用结构不符合接口契约；请核对输入。')), 422)

    @app.exception_handler(RequestValidationError)
    async def input_handler(request, error):
        return JSONResponse(problem(Failure(422, '路径或查询参数无效。')), 422)

    @app.exception_handler(HTTPException)
    async def http_handler(request, error):
        return JSONResponse(problem(Failure(error.status_code, '请求不可用。', 'not_found')), error.status_code)

    @app.exception_handler(Exception)
    async def unexpected_handler(request, error):
        return JSONResponse(problem(Failure(500, '内部处理失败，原输入已保留。', 'internal_error')), 500)








    @app.post('/local/session')
    def session():
        return store.session()

    @app.delete('/local/session')
    def logout(request: Request):
        with store.transaction() as db:
            store.actor(db, token(request))
            db.execute('DELETE FROM sessions WHERE hash=?', (digest(token(request).encode()),))
        return Response(status_code=204)

    @app.get('/local/workspaces/{workspace}/seeds/setup')
    def seed_setup(workspace: str, request: Request):
        profit_query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');actor=access(db,request,workspace)
            return envelope(workspace,seeds.setup(db,actor,workspace))

    @app.post('/local/workspaces/{workspace}/seeds/knowledge-bases')
    async def create_seed_base(workspace: str, request: Request):
        profit_query(request,[]);payload=await json_body(request)
        status,value=store.command(token(request),workspace,'createSeedKnowledgeBase',
            request.headers.get('Idempotency-Key'),payload,
            lambda db,actor:(200,seeds.create_base(db,actor,workspace,payload)),
            lambda db,actor:seeds.validate_base(db,actor,workspace,payload))
        return JSONResponse(envelope(workspace,value),status)

    @app.get('/local/workspaces/{workspace}/seeds/knowledge-bases')
    def list_seed_bases(workspace: str, request: Request, limit: int=20,cursor: str | None=None):
        profit_query(request,['limit','cursor'])
        if not 1<=limit<=100 or cursor is not None and len(cursor)>2000:
            raise Failure(422,'知识库分页为1至100，分页标记须有效。')
        with store.transaction() as db:
            actor=access(db,request,workspace)
            return envelope(workspace,seeds.list_bases(db,actor,workspace,limit,cursor))

    @app.get('/local/workspaces/{workspace}/seeds/knowledge-bases/{identifier}/imports')
    def list_seed_imports(workspace: str, identifier: str, request: Request, limit: int=20,cursor: str | None=None):
        profit_query(request,['limit','cursor'])
        if not 1<=limit<=100 or cursor is not None and len(cursor)>2000:
            raise Failure(422,'种子历史分页为1至100，分页标记须有效。')
        with store.transaction() as db:
            actor=access(db,request,workspace)
            kb=store.object(db,workspace,identifier,'seed_knowledge_base')[0]
            return envelope(workspace,seeds.imports(db,actor,workspace,kb['version'],limit,cursor))

    @app.get('/local/workspaces/{workspace}/seeds/knowledge-bases/{identifier}')
    def get_seed_base(workspace: str, identifier: str, request: Request):
        profit_query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');actor=access(db,request,workspace)
            kb=store.object(db,workspace,identifier,'seed_knowledge_base')[0]
            return envelope(workspace,seeds.base(db,actor,workspace,kb['version']))

    @app.get('/local/workspaces/{workspace}/seeds/versions/{identifier}')
    def get_seed_version(workspace: str, identifier: str, request: Request):
        profit_query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');actor=access(db,request,workspace)
            return envelope(workspace,seeds.read(db,actor,workspace,identifier))

    @app.get('/local/workspaces/{workspace}/seeds/attempts/{identifier}')
    def get_seed_attempt(workspace: str, identifier: str, request: Request):
        profit_query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');actor=access(db,request,workspace)
            return envelope(workspace,seeds.attempt(db,actor,workspace,identifier))

    @app.get('/local/workspaces/{workspace}/seeds/jobs')
    def seed_jobs(workspace: str, request: Request, limit: int=20,cursor: str | None=None,ids: str | None=None):
        profit_query(request,['limit','cursor','ids'])
        if not 1<=limit<=100 or cursor is not None and len(cursor)>2000:
            raise Failure(422,'种子任务分页为1至100，分页标记须有效。')
        with store.transaction() as db:
            actor=access(db,request,workspace);seeds.guard(db,actor,workspace)
            if ids is not None:
                identifiers=ids.split(',')
                if cursor or 'limit' in request.query_params or not 1<=len(identifiers)<=100 or len(set(identifiers))!=len(identifiers):
                    raise Failure(422,'一次核对1至100个不同种子任务，不混用分页。')
                page=dict(items=identifiers,page=dict(next_cursor=None,has_more=False,snapshot_version=dict(id=workspace,revision=1,sha256=digest(identifiers))))
            else:
                identifiers=[r[0] for r in db.execute("SELECT id FROM jobs WHERE workspace=? AND json_extract(body,'$.operation_id')='importSeeds' ORDER BY created DESC,id DESC",(workspace,))]
                snapshot=dict(id=workspace,revision=1,sha256=digest(identifiers))
                page=store.page(db,actor,workspace,encode(dict(resource='seed_job_control_metadata',limit=limit)),identifiers,snapshot,limit,cursor)
            values=[store.job(db,workspace,identifier)[1] for identifier in page['items']]
            if any(v['operation_id']!='importSeeds' for v in values):
                raise Failure(404,'指定记录不是种子导入任务。','not_found')
            # Local control metadata contains no input/output references, identities, files,
            # reports or counts. Data-bearing job/collection/artifact reads retain lineage guards.
            page['items']=[{k:v for k,v in item.items() if k in ['id','operation_id','state','revision','created_at','retry_of','cancel_requested','problems']} for item in values]
            return envelope(workspace,page)

    @app.post('/v1/workspaces/{workspace}/seed-imports')
    async def import_seeds(workspace: str, request: Request):
        profit_query(request,[]);operation='importSeeds';payload=await body(request,operation)
        status,value=store.command(token(request),workspace,operation,request.headers.get('Idempotency-Key'),payload,
            lambda db,actor:(202,store.new_job(db,actor,workspace,operation,payload,seeds.prepare(db,actor,workspace,payload)['refs'])),
            lambda db,actor:seeds.prepare(db,actor,workspace,payload))
        return reply(operation,status,workspace,value)

    from .copy_source_review_routes import register_copy_source_review_routes
    copy_source_reviews=register_copy_source_review_routes(app,copies,http)
    register_support_routes(app,support_context,http)
    from .care_routes import register_care
    register_care(app,http,support_context)
    from .service_metric_routes import register_service_metric_routes
    service_metrics=register_service_metric_routes(app,http,support_context);app.state.service_metrics=service_metrics
    from .entity_extraction_routes import register_entity_extraction_routes
    entity_extractions=register_entity_extraction_routes(app,http,support_context,entity_python,entity_assets_dir);app.state.entity_extractions=entity_extractions
    from .emotion_routes import register_emotion_routes
    emotions,emotion_trajectories=register_emotion_routes(app,http,support_context,emotion_python,emotion_assets_dir);app.state.emotions=emotions;app.state.emotion_trajectories=emotion_trajectories
    from .quick_reply_routes import register_quick_reply_routes
    quick_replies=register_quick_reply_routes(app,http,support_context);app.state.quick_replies=quick_replies
    from .reply_generation_routes import register_reply_generation_routes
    reply_generation=register_reply_generation_routes(app,http,support_context);app.state.reply_generation=reply_generation
    from .reply_revision_routes import register_reply_revision_routes
    reply_revisions=register_reply_revision_routes(app,http,reply_generation);app.state.reply_revisions=reply_revisions
    from .reply_delivery_routes import register_reply_delivery_routes
    reply_delivery=register_reply_delivery_routes(app,http,support_context,speech_python,speech_library,speech_data_dir);app.state.reply_delivery=reply_delivery
    from .attribution_routes import register_attribution_routes
    app.state.attribution=register_attribution_routes(app,http)
    from .handoff_timing_routes import register_handoff_timing_routes
    handoff_timings=register_handoff_timing_routes(app,http,support_context);app.state.handoff_timings=handoff_timings
    from .handoff_routes import register_handoff_routes
    handoffs=register_handoff_routes(app,http,support_context);app.state.handoffs=handoffs
    from .collaboration_metric_routes import register_collaboration_metric_routes
    collaboration_metrics=register_collaboration_metric_routes(app,http,service_metrics,handoffs);app.state.collaboration_metrics=collaboration_metrics
    from .purchase_intent_routes import register_purchase_intent_routes
    purchase_intents=register_purchase_intent_routes(app,http,support_context);app.state.purchase_intents=purchase_intents
    from .complex_issue_routes import register_complex_issue_routes
    complex_issues=register_complex_issue_routes(app,http,support_context);app.state.complex_issues=complex_issues
    from .meaning_routes import register_meaning_routes
    meanings=register_meaning_routes(app,http,support_context,meaning_python,meaning_assets_dir);app.state.meanings=meanings
    from .intent_classification_routes import register_intent_classification_routes
    intent_classifications=register_intent_classification_routes(app,http,support_context,intent_python,intent_assets_dir);app.state.intent_classifications=intent_classifications








    @app.get('/local/workspaces/{workspace}/scenarios/setup')
    def scenario_setup(workspace: str,request: Request):
        profit_query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');actor=access(db,request,workspace)
            return envelope(workspace,scenarios.setup(db,actor,workspace))

    @app.post('/local/workspaces/{workspace}/scenarios/events')
    @app.post('/local/workspaces/{workspace}/scenarios/rules')
    async def scenario_create(workspace: str,request: Request):
        profit_query(request,[]);payload=await json_body(request);events=request.url.path.endswith('/events')
        check=scenarios.validate_events if events else scenarios.validate_rule
        create=scenarios.create_events if events else scenarios.save_rule
        status,value=store.command(token(request),workspace,'createScenarioEvents' if events else 'saveScenarioRule',request.headers.get('Idempotency-Key'),payload,
            lambda db,actor:(200,create(db,actor,workspace,payload)),lambda db,actor:check(db,actor,workspace,payload))
        with store.connection() as db:
            db.execute('BEGIN');actor=access(db,request,workspace);scenarios.lineage(db,actor,workspace,[value['version']]);scenarios.object(db,workspace,value['version'],'scenario_events' if events else 'scenario_rule')
        return JSONResponse(envelope(workspace,value),status)

    @app.post('/v1/workspaces/{workspace}/scenarios:evaluate')
    async def scenario_evaluate(workspace: str,request: Request):
        profit_query(request,[]);operation='evaluateScenario';payload=await body(request,operation)
        status,value=store.command(token(request),workspace,operation,request.headers.get('Idempotency-Key'),payload,
            lambda db,actor:(202,store.new_job(db,actor,workspace,operation,payload,scenarios.prepare(db,actor,workspace,payload)['refs'])),
            lambda db,actor:scenarios.prepare(db,actor,workspace,payload))
        return reply(operation,status,workspace,value)

    @app.post('/local/workspaces/{workspace}/scenarios/dispatches')
    async def scenario_dispatch(workspace: str,request: Request):
        profit_query(request,[]);payload=await json_body(request)
        status,value=store.command(token(request),workspace,'dispatchScenarioLocal',request.headers.get('Idempotency-Key'),payload,
            lambda db,actor:(202,scenarios.dispatch(db,actor,workspace,payload)),lambda db,actor:scenarios.check_dispatch(db,actor,workspace,payload))
        return JSONResponse(envelope(workspace,value),status)

    @app.post('/local/workspaces/{workspace}/scenarios/deliveries/{identifier}:control')
    async def scenario_delivery_control(workspace: str,identifier: str,request: Request):
        profit_query(request,[]);payload=await json_body(request)
        def check(db,actor):
            contracts.definition('local-scenario.schema.json','DeliveryControl',payload)
            scenarios.delivery(db,actor,workspace,identifier,content=payload['action']!='cancel')
        status,value=store.command(token(request),workspace,'controlScenarioDelivery:'+identifier,request.headers.get('Idempotency-Key'),payload,
            lambda db,actor:(200,scenarios.control(db,actor,workspace,identifier,payload)),check)
        return JSONResponse(envelope(workspace,{k:value[k] for k in ['id','revision','state']}),status)

    @app.get('/local/workspaces/{workspace}/scenarios/{collection}/{identifier}')
    def scenario_object(workspace: str,collection: str,identifier: str,request: Request):
        profit_query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');actor=access(db,request,workspace);scenarios.guard(db,actor,workspace)
            if collection=='prediction-attempts':
                value=scenarios.prediction_attempt(db,actor,workspace,identifier)
                if value is None:raise Failure(404,'原任务尚无可读预测响应。','not_found')
            elif collection=='deliveries':value=scenarios.delivery(db,actor,workspace,identifier)[1]
            elif collection=='evaluations':value=scenarios.read(db,actor,workspace,identifier)
            elif collection in ['events','rules']:
                value=store.object(db,workspace,identifier,'scenario_events' if collection=='events' else 'scenario_rule')[0]
                scenarios.object(db,workspace,value['version'],'scenario_events' if collection=='events' else 'scenario_rule')
                scenarios.lineage(db,actor,workspace,[value['version']])
                if collection=='rules':
                    head=db.execute('SELECT version FROM scenario_heads WHERE workspace=? AND id=?',(workspace,value['scenario_id'])).fetchone()
                    value=dict(value,current=bool(head and json.loads(head[0])==value['version']))
            else:raise Failure(404,'场景资源不存在。','not_found')
            return envelope(workspace,value)

    @app.get('/local/workspaces/{workspace}/scenarios/{collection}')
    def scenario_list(workspace: str,collection: str,request: Request,limit: int=20,cursor: str | None=None):
        profit_query(request,['limit','cursor'])
        if not 1<=limit<=100 or cursor is not None and len(cursor)>2000:raise Failure(422,'场景分页无效。')
        with store.transaction() as db:
            actor=access(db,request,workspace);scenarios.guard(db,actor,workspace)
            if collection=='sources':return envelope(workspace,lookalike.listing(db,actor,workspace,'profile',limit,cursor))
            kinds={'rules':'scenario_rule','events':'scenario_events','evaluations':'scenario_evaluation'}
            if collection in ['deliveries','delivery-controls']:identifiers=[v[0] for v in db.execute('SELECT id FROM scenario_deliveries WHERE workspace=? ORDER BY rowid DESC',(workspace,))]
            elif collection=='jobs':identifiers=[v[0] for v in db.execute("SELECT id FROM jobs WHERE workspace=? AND json_extract(body,'$.operation_id')='evaluateScenario' ORDER BY created DESC,id DESC",(workspace,))]
            elif collection in kinds:identifiers=[v[0] for v in db.execute('SELECT id FROM objects WHERE workspace=? AND kind=? ORDER BY created DESC,id DESC',(workspace,kinds[collection]))]
            else:raise Failure(404,'场景资源不存在。','not_found')
            ids=[];values={};unavailable=False;cache={'refs':set(),'records':{}}
            for identifier in identifiers:
                try:
                    if collection=='delivery-controls':
                        value=scenarios.delivery(db,actor,workspace,identifier,content=False)[1]
                        value={k:value[k] for k in ['id','revision','state','created_at']}|{'can_cancel_before_send':value['state'] in ['queued','blocked'] and not value['attempts']}
                    elif collection=='deliveries':value=scenarios.delivery(db,actor,workspace,identifier,cache=cache)[1]
                    elif collection=='jobs':
                        value=store.job(db,workspace,identifier)[1]
                        scenarios.lineage(db,actor,workspace,value['input_versions']+([value['output_version']] if value['output_version'] else []),cache['refs'])
                        value={k:v for k,v in value.items() if k in ['id','operation_id','state','revision','created_at','retry_of','cancel_requested','problems']}
                    elif collection=='evaluations':value=scenarios.read(db,actor,workspace,identifier,cache)
                    else:
                        value=store.object(db,workspace,identifier,kinds[collection])[0]
                        scenarios.object(db,workspace,value['version'],kinds[collection]);scenarios.lineage(db,actor,workspace,[value['version']])
                    if collection=='events':value={k:v for k,v in value.items() if k!='events'}|{'event_count':len(value['events'])}
                    if collection=='evaluations':value={k:v for k,v in value.items() if k in ['version','job_id','scenario_id','created_at','matched_count','transport_capability','evaluation_only']}
                    if collection=='rules':
                        head=db.execute('SELECT version FROM scenario_heads WHERE workspace=? AND id=?',(workspace,value['scenario_id'])).fetchone()
                        value=dict(value,current=bool(head and json.loads(head[0])==value['version']))
                    ids.append(identifier);values[identifier]=value
                except Failure as e:
                    if e.status not in [403,404,409]:raise
                    unavailable=True
            page=store.page(db,actor,workspace,encode(dict(scope='scenario_'+collection,limit=limit)),ids,dict(id=workspace,revision=1,sha256=digest(ids)),limit,cursor)
            page['items']=[values[v] for v in page['items']];page['unavailable_history']=unavailable
            return envelope(workspace,page)

    @app.get('/local/workspaces/{workspace}/lookalikes/setup')
    def look_setup(workspace: str, request: Request):
        profit_query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');actor=access(db,request,workspace)
            return envelope(workspace,lookalike.setup(db,actor,workspace))

    @app.post('/local/workspaces/{workspace}/lookalikes/features')
    async def create_look_features(workspace: str, request: Request):
        profit_query(request,[]);payload=await json_body(request)
        status,value=store.command(token(request),workspace,'createLookalikeFeatures',request.headers.get('Idempotency-Key'),payload,
            lambda db,actor:(200,lookalike.create_feature(db,actor,workspace,payload)),
            lambda db,actor:lookalike.validate_feature(db,actor,workspace,payload))
        return JSONResponse(envelope(workspace,value),status)

    @app.post('/local/workspaces/{workspace}/lookalikes/algorithms')
    async def create_look_algorithm(workspace: str, request: Request):
        profit_query(request,[]);payload=await json_body(request)
        status,value=store.command(token(request),workspace,'createLookalikeAlgorithm',request.headers.get('Idempotency-Key'),payload,
            lambda db,actor:(200,lookalike.create_algorithm(db,actor,workspace,payload)),
            lambda db,actor:lookalike.validate_algorithm(db,actor,workspace,payload))
        return JSONResponse(envelope(workspace,value),status)

    @app.get('/local/workspaces/{workspace}/lookalikes/attempts/{identifier}')
    def look_attempt(workspace: str, identifier: str, request: Request):
        profit_query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');actor=access(db,request,workspace)
            return envelope(workspace,lookalike.attempt(db,actor,workspace,identifier))

    @app.get('/local/workspaces/{workspace}/lookalikes/jobs')
    def look_jobs(workspace: str, request: Request, limit: int=20,cursor: str | None=None,ids: str | None=None):
        profit_query(request,['limit','cursor','ids'])
        if not 1<=limit<=100 or cursor is not None and len(cursor)>2000:raise Failure(422,'相似扩展任务分页或游标无效。')
        with store.transaction() as db:
            actor=access(db,request,workspace);lookalike.guard(db,actor,workspace)
            if ids is not None:
                identifiers=ids.split(',')
                if cursor or 'limit' in request.query_params or not 1<=len(identifiers)<=100 or len(set(identifiers))!=len(identifiers):raise Failure(422,'一次核对1至100个不同扩展任务，不混用分页。')
                page=dict(items=identifiers,page=dict(next_cursor=None,has_more=False,snapshot_version=dict(id=workspace,revision=1,sha256=digest(identifiers))))
            else:
                identifiers=[r[0] for r in db.execute("SELECT id FROM jobs WHERE workspace=? AND json_extract(body,'$.operation_id')='expandLookalike' ORDER BY created DESC,id DESC",(workspace,))]
                page=store.page(db,actor,workspace,encode(dict(scope='lookalike_control_metadata',limit=limit)),identifiers,dict(id=workspace,revision=1,sha256=digest(identifiers)),limit,cursor)
            values=[store.job(db,workspace,i)[1] for i in page['items']]
            if any(v['operation_id']!='expandLookalike' for v in values):raise Failure(404,'指定记录不是相似扩展任务。','not_found')
            page['items']=[{k:v for k,v in item.items() if k in ['id','operation_id','state','revision','created_at','retry_of','cancel_requested','problems']} for item in values]
            return envelope(workspace,page)

    @app.get('/local/workspaces/{workspace}/lookalikes/{collection}/{identifier}')
    def look_object(workspace: str,collection: str,identifier: str,request: Request):
        profit_query(request,[])
        kinds=dict(sources='dataset',features='lookalike_features',algorithms='lookalike_algorithm',results='lookalike_result')
        if collection not in kinds:raise Failure(404,'相似扩展资源不存在。','not_found')
        with store.connection() as db:
            db.execute('BEGIN');actor=access(db,request,workspace)
            value=store.object(db,workspace,identifier,kinds[collection])[0]
            if collection=='sources':
                v,q,keys=lookalike.source(db,actor,workspace,value['version'])
                value=dict(version=v['version'],name=v['snapshot']['name'],fields=v['snapshot']['fields'],consumer_namespace=q['consumer_namespace'],identity_fields=keys,mapping_version=v['snapshot']['mapping_version'],window=q['window'],behavior_data_as_of=q['behavior_data_as_of'],state=v['snapshot']['state'])
            elif collection=='results':value=lookalike.read(db,actor,workspace,identifier)
            else:lookalike.lineage(db,actor,workspace,[value['version']])
            return envelope(workspace,value)

    @app.get('/local/workspaces/{workspace}/lookalikes/{collection}')
    def look_list(workspace: str,collection: str,request: Request,limit: int=20,cursor: str | None=None):
        profit_query(request,['limit','cursor']);kinds=dict(sources='profile',features='lookalike_features',algorithms='lookalike_algorithm',results='lookalike_result')
        if collection not in kinds:raise Failure(404,'相似扩展资源不存在。','not_found')
        if not 1<=limit<=100 or cursor is not None and len(cursor)>2000:raise Failure(422,'相似扩展分页或游标无效。')
        with store.transaction() as db:
            actor=access(db,request,workspace)
            return envelope(workspace,lookalike.listing(db,actor,workspace,kinds[collection],limit,cursor))

    @app.post('/v1/workspaces/{workspace}/lookalikes:expand')
    async def expand_lookalike(workspace: str,request: Request):
        profit_query(request,[]);operation='expandLookalike';payload=await body(request,operation)
        status,value=store.command(token(request),workspace,operation,request.headers.get('Idempotency-Key'),payload,
            lambda db,actor:(202,store.new_job(db,actor,workspace,operation,payload,lookalike.prepare(db,actor,workspace,payload)['refs'])),
            lambda db,actor:lookalike.prepare(db,actor,workspace,payload))
        return reply(operation,status,workspace,value)

    @app.get('/local/workspaces/{workspace}/shopify')
    def local_shopify(workspace: str, request: Request):
        with store.connection() as db:
            db.execute('BEGIN')
            access(db, request, workspace)
            return envelope(workspace, connections.setup(db, workspace))

    @app.get('/local/workspaces/{workspace}/forecast/setup')
    def local_forecast_setup(workspace: str, request: Request):
        if request.query_params:
            raise Failure(422, '回测依据不接收查询参数。')
        with store.connection() as db:
            access(db, request, workspace)
            return envelope(workspace, dict(forecast.setup(db, workspace), runtime_enabled=bool(forecast_python)))

    @app.post('/local/workspaces/{workspace}/forecast/sales/inspect')
    async def sales_inspect(workspace: str,request: Request):
        payload=await json_body(request)
        if request.query_params:raise Failure(422,'销量文件检查不接收额外查询参数。')
        with store.connection() as db:
            access(db,request,workspace)
            return envelope(workspace,SalesForecast(store,contracts).inspect(db,workspace,payload))

    @app.post('/local/workspaces/{workspace}/forecast/sales')
    async def create_sales(workspace: str,request: Request):
        payload=await json_body(request)
        if request.query_params:raise Failure(422,'销量来源保存不接收额外查询参数。')
        status,result=store.command(token(request),workspace,'localSalesSource',request.headers.get('Idempotency-Key'),payload,
            lambda db,actor:(200,SalesForecast.summary(SalesForecast(store,contracts).create(db,workspace,payload))))
        return JSONResponse(envelope(workspace,result),status)

    @app.get('/local/workspaces/{workspace}/forecast/sales')
    def list_sales(workspace: str,request: Request):
        if request.query_params:raise Failure(422,'销量来源列表不接收额外查询参数。')
        with store.connection() as db:
            access(db,request,workspace)
            return envelope(workspace,dict(items=SalesForecast(store,contracts).list(db,workspace)))

    @app.get('/local/workspaces/{workspace}/forecast/sales/{identifier}/setup')
    def setup_sales(workspace: str,identifier: str,request: Request,grain: str,horizon: int):
        if set(request.query_params)!={'grain','horizon'} or len(request.query_params.multi_items())!=2:raise Failure(422,'预测参数无效或重复。')
        with store.connection() as db:
            access(db,request,workspace)
            return envelope(workspace,dict(SalesForecast(store,contracts).setup(db,workspace,identifier,grain,horizon),runtime_enabled=bool(forecast_python)))

    @app.get('/local/workspaces/{workspace}/calendar')
    @app.get('/local/workspaces/{workspace}/calendar/versions/{identifier}')
    def local_calendar(workspace: str, request: Request, identifier: str = ''):
        if request.query_params:
            raise Failure(422,'日历读取不接收额外查询参数。')
        with store.connection() as db:
            access(db,request,workspace)
            value = store.object(db,workspace,identifier,'event_calendar')[0] if identifier else calendar.current(db,workspace)
            return envelope(workspace,calendar.read(db,workspace,value['version']))

    @app.get('/local/workspaces/{workspace}/calendar/events/{identifier}/occurrences')
    def calendar_occurrences(workspace: str,identifier: str,request: Request,calendar_version: str | None = None):
        profit_query(request,{'calendar_version'})
        with store.connection() as db:
            access(db,request,workspace)
            return envelope(workspace,calendar.preview(db,workspace,identifier,calendar_version))

    @app.get('/local/workspaces/{workspace}/calendar/versions')
    def calendar_versions(workspace: str, request: Request, cursor: str | None = None):
        if set(request.query_params)-{'cursor'} or len(request.query_params.multi_items())!=len(request.query_params):
            raise Failure(422,'日历历史查询参数不存在或重复。')
        with store.transaction() as db:
            actor=access(db,request,workspace)
            ids=[r['id'] for r in db.execute("SELECT id FROM objects WHERE workspace=? AND kind='event_calendar' ORDER BY created DESC,id DESC",(workspace,))]
            version=dict(id=workspace,revision=1,sha256=digest(ids))
            page=store.page(db,actor,workspace,'event_calendars_v1',ids,version,20,cursor)
            values=[calendar.read(db,workspace,store.object(db,workspace,identifier,'event_calendar')[0]['version']) for identifier in page['items']]
            page['items']=[dict(version=v['version'],sequence=v.get('sequence',1),created_at=v['created_at'],event_count=len(v['entries']),enabled_count=sum(e['enabled'] for e in v['entries'])) for v in values]
            return envelope(workspace,page)

    @app.put('/v1/workspaces/{workspace}/events/{identifier}/versions')
    async def save_event(workspace: str, identifier: str, request: Request):
        operation='saveEvent';payload=await body(request,operation)
        key=request.headers.get('Idempotency-Key','')
        if not 16<=len(key)<=200:
            raise Failure(422,'事件保存需要16至200字符的提交标识。')
        if request.query_params:
            raise Failure(422,'事件保存不接收额外查询参数。')
        def save(db,actor):
            event,_=calendar.save(db,workspace,identifier,payload)
            return 200,dict(requirement_id='REQ-025',operation_id=operation,data=dict(event=event))
        status,result=store.command(token(request),workspace,operation+':'+identifier,key,payload,save,
            precheck=lambda db,actor:calendar.cached_guard(db,actor,workspace,operation+':'+identifier,key))
        return reply(operation,status,workspace,result)

    @app.post('/local/workspaces/{workspace}/calendar/events/{identifier}:set-enabled')
    async def set_event_enabled(workspace: str, identifier: str, request: Request):
        payload=await json_body(request)
        if not isinstance(payload,dict) or set(payload)!={'expected_version','enabled'} or type(payload['enabled']) is not bool or request.query_params:
            raise Failure(422,'需要明确启停状态与当前事件版本。')
        contracts.definition('common.schema.json','VersionRef',payload['expected_version'])
        def save(db,actor):
            _,current=calendar.save(db,workspace,identifier,payload,enabled=payload['enabled'])
            return 200,current
        status,result=store.command(token(request),workspace,'localEventEnabled:'+identifier,request.headers.get('Idempotency-Key'),payload,save,
            precheck=lambda db,actor:calendar.cached_guard(db,actor,workspace,'localEventEnabled:'+identifier,request.headers.get('Idempotency-Key')))
        return JSONResponse(envelope(workspace,result),status)

    @app.post('/local/workspaces/{workspace}/calendar/events/{identifier}:copy')
    async def copy_event(workspace: str, identifier: str, request: Request):
        payload=await json_body(request)
        if not isinstance(payload,dict) or set(payload)!={'source_event_version','event'} or request.query_params:
            raise Failure(422,'复制须提供固定原事件版本及新事件内容。')
        contracts.definition('common.schema.json','VersionRef',payload['source_event_version'])
        contracts.input('saveEvent',payload['event'])
        def save(db,actor):
            event,current=calendar.save(db,workspace,identifier,payload['event'],copied_from=payload['source_event_version'])
            return 200,dict(event=event,calendar=current)
        status,result=store.command(token(request),workspace,'localCopyEvent:'+identifier,request.headers.get('Idempotency-Key'),payload,save,
            precheck=lambda db,actor:calendar.cached_guard(db,actor,workspace,'localCopyEvent:'+identifier,request.headers.get('Idempotency-Key')))
        return JSONResponse(envelope(workspace,result),status)

    @app.get('/local/workspaces/{workspace}/forecast/jobs')
    def local_forecast_jobs(workspace: str, request: Request, cursor: str | None = None, profile: str = 'public'):
        if profile not in ['public','sales'] or set(request.query_params)-{'cursor','profile'} or len(request.query_params.multi_items()) != len(request.query_params):
            raise Failure(422, '回测历史查询参数不存在或重复。')
        with store.transaction() as db:
            actor = access(db, request, workspace)
            identifiers = [r['id'] for r in db.execute("SELECT j.id FROM jobs j JOIN objects o ON o.id=json_extract(j.input,'$.sales_snapshot.id') AND o.workspace=j.workspace WHERE j.workspace=? AND json_extract(j.body,'$.operation_id')='forecastTrends' AND o.kind=? ORDER BY j.created DESC,j.id DESC", (workspace,'business_sales' if profile=='sales' else 'forecast_sales'))]
            version = dict(id=workspace, revision=1, sha256=digest(identifiers))
            page = store.page(db, actor, workspace, 'forecast_jobs_v1:'+profile, identifiers, version, 25, cursor)
            page['items'] = [store.job(db, workspace, identifier)[1] for identifier in page['items']]
            for item in page['items']:calendar.lineage(db,workspace,item['input_versions'])
            return envelope(workspace, page)

    @app.get('/local/workspaces/{workspace}/datasets/{identifier}/identity')
    def local_dataset_identity(workspace: str, identifier: str, request: Request, purpose: str):
        if set(request.query_params) != {'purpose'}:
            raise Failure(422, '本地映射查询参数无效。')
        require_analytics(purpose)
        with store.connection() as db:
            access(db, request, workspace)
            value, _ = store.object(db, workspace, identifier, 'dataset')
            mapping = service.policy_ref(db, workspace, value['snapshot']['mapping_version'], 'field_mapping')
            return envelope(workspace, dict(mapping_version=mapping['version'], identity_fields=mapping['definition']['identity_fields']))

    @app.get('/local/workspaces/{workspace}/profit/rules')
    def profit_rules(workspace: str, request: Request):
        profit_query(request, [])
        with store.connection() as db:
            access(db, request, workspace)
            return envelope(workspace, profit.rules(db, workspace))

    @app.get('/local/workspaces/{workspace}/datasets/{identifier}/compatible-sources')
    def standardization_options(workspace: str,identifier: str,request: Request,purpose: str,limit: int=100,cursor: str | None=None):
        profit_query(request,['purpose','limit','cursor']);require_analytics(purpose)
        if not 1<=limit<=100 or cursor is not None and len(cursor)>2000:raise Failure(422,'来源分页为1至100，分页标记须有效。')
        with store.transaction() as db:
            actor=access(db,request,workspace);items,anchor=service.standardization_options(db,workspace,identifier)
            return envelope(workspace,store.page(db,actor,workspace,encode(dict(resource='compatible_standardization_sources',anchor=anchor,limit=limit)),items,anchor,limit,cursor))

    @app.post('/v1/workspaces/{workspace}/profit:calculate')
    async def calculate_profit(workspace: str, request: Request):
        payload = await body(request, 'calculateProfit')
        with store.connection() as db:
            db.execute('BEGIN')
            access(db, request, workspace)
            return reply('calculateProfit', 200, workspace, profit.calculate(db, workspace, payload))

    @app.get('/local/workspaces/{workspace}/profit/products')
    def profit_products(workspace: str, request: Request, dataset: str, purpose: str):
        profit_query(request, ['dataset', 'purpose'])
        require_analytics(purpose)
        with store.connection() as db:
            db.execute('BEGIN')
            access(db, request, workspace)
            return envelope(workspace, profit.products(db, workspace, dataset))

    @app.post('/local/workspaces/{workspace}/profit/scenarios')
    async def save_profit(workspace: str, request: Request):
        payload = await json_body(request)
        status, result = store.command(token(request), workspace, 'local.saveProfitScenario',
            request.headers.get('Idempotency-Key'), payload,
            lambda db, actor: (200, profit.save(db, actor, workspace, payload)))
        return JSONResponse(envelope(workspace, result), status)

    @app.get('/local/workspaces/{workspace}/profit/scenarios')
    def profit_history(workspace: str, request: Request, purpose: str, limit: int = 20, cursor: str | None = None):
        profit_query(request, ['purpose', 'limit', 'cursor'])
        if not 1 <= limit <= 100:
            raise Failure(422, '方案分页参数无效。')
        require_analytics(purpose)
        with store.transaction() as db:
            actor = access(db, request, workspace)
            values = [json.loads(row['body']) for row in db.execute("SELECT body FROM objects WHERE workspace=? AND kind='profit_scenario' ORDER BY created DESC,id DESC", (workspace,))]
            summaries = [dict(version=v['version'], name=v['name'], created_at=v['created_at'],
                currency=v['scenarios'][0]['input']['price']['currency'], scenario_count=len(v['scenarios']),
                basis_name=v['basis']['name'] if v['basis'] else None) for v in values]
            scope = encode(dict(operation='local.profit.history', purpose='analytics', limit=limit))
            ref = dict(id=workspace, revision=1, sha256=digest([s['version'] for s in summaries]))
            return envelope(workspace, store.page(db, actor, workspace, scope, summaries, ref, limit, cursor))

    @app.get('/local/workspaces/{workspace}/profit/scenarios/{identifier}')
    def profit_scenario(workspace: str, identifier: str, request: Request, purpose: str):
        profit_query(request, ['purpose'])
        require_analytics(purpose)
        with store.connection() as db:
            db.execute('BEGIN')
            access(db, request, workspace)
            return envelope(workspace, profit.read(db, workspace, identifier))

    @app.put('/v1/workspaces/{workspace}/connections/{identifier}')
    async def configure_connection(workspace: str, identifier: str, request: Request):
        operation = 'configureConnection'
        contracts.definition('common.schema.json', 'Id', identifier)
        payload = await body(request, operation)
        status, result = store.command(token(request), workspace, operation + ':' + identifier,
            request.headers.get('Idempotency-Key'), payload,
            lambda db, actor: (200, connections.configure(db, workspace, identifier, payload)))
        return reply(operation, status, workspace, result)

    @app.get('/local/workspaces/{workspace}/api-sources')
    def api_sources(workspace: str, request: Request):
        with store.connection() as db:
            db.execute('BEGIN')
            access(db, request, workspace)
            return envelope(workspace, connections.api_setup(db, workspace))

    @app.post('/v1/workspaces/{workspace}/connections/{identifier}:test')
    async def test_connection(workspace: str, identifier: str, request: Request):
        operation = 'testConnection'
        payload = await body(request, operation)
        internal = dict(payload, connection_id=identifier)
        def submit(db, actor):
            refs = service.prepare_job(db, workspace, operation, internal)
            return 202, store.new_job(db, actor, workspace, operation, internal, refs)
        status, result = store.command(token(request), workspace, operation + ':' + identifier,
            request.headers.get('Idempotency-Key'), payload, submit)
        return reply(operation, status, workspace, result)

    @app.get('/local/workspaces/{workspace}/jobs')
    @app.get('/local/workspaces/{workspace}/data/jobs')
    @app.get('/local/workspaces/{workspace}/tags/jobs')
    @app.get('/local/workspaces/{workspace}/profiles/jobs')
    @app.get('/local/workspaces/{workspace}/images/jobs')
    @app.get('/local/workspaces/{workspace}/selling-points/jobs')
    @app.get('/local/workspaces/{workspace}/copy/jobs')
    @app.get('/local/workspaces/{workspace}/creative/jobs')
    @app.get('/local/workspaces/{workspace}/budgets/jobs')
    @app.get('/local/workspaces/{workspace}/concepts/jobs')
    def local_jobs(workspace: str, request: Request, limit: int = 50, cursor: str | None = None, ids: str | None = None):
        if not 1 <= limit <= 100 or set(request.query_params) - {'limit', 'cursor', 'ids'} or len(request.query_params.multi_items())!=len(request.query_params):
            raise Failure(422, '本地任务分页参数无效。')
        data_only=request.url.path.endswith('/data/jobs')
        tags_only=request.url.path.endswith('/tags/jobs')
        profiles_only=request.url.path.endswith('/profiles/jobs')
        images_only=request.url.path.endswith('/images/jobs')
        text_only=request.url.path.endswith('/selling-points/jobs');copy_only=request.url.path.endswith('/copy/jobs')
        creative_only=request.url.path.endswith('/creative/jobs')
        budget_only=request.url.path.endswith('/budgets/jobs');concept_only=request.url.path.endswith('/concepts/jobs')
        operations=['mineConcepts'] if concept_only else ['allocateBudget'] if budget_only else ['composeCreative'] if creative_only else ['generateCopy'] if copy_only else ['extractSellingPoints'] if text_only else ['removeImageBackground'] if images_only else ['refreshProfiles'] if profiles_only else ['calculateTags'] if tags_only else ['registerDataset','standardizeDataset','testConnection'] if data_only else None
        with store.transaction() as db:
            actor = access(db, request, workspace)
            if budget_only:budget.access.guard(db,actor,workspace,'policy.read')
            if concept_only:concepts.access.guard(db,actor,workspace,'policy.read')
            if ids is not None:
                if set(request.query_params) != {'ids'}:
                    raise Failure(422, '指定任务状态查询不能混用分页参数。')
                identifiers = ids.split(',')
                if not 1 <= len(identifiers) <= 100 or len(set(identifiers)) != len(identifiers):
                    raise Failure(422, '一次最多刷新100个不重复任务。')
                items = [store.job(db, workspace, identifier)[1] for identifier in identifiers]
                if operations and any(j['operation_id'] not in operations for j in items):
                    raise Failure(404,'该记录不是数据接入任务。','not_found')
                for item in items:
                    if item['operation_id']=='forecastTrends':calendar.lineage(db,workspace,item['input_versions'])
                    if item['operation_id']=='importSeeds':seeds.lineage(db,actor,workspace,item['input_versions']+([item['output_version']] if item['output_version'] else []))
                    if item['operation_id']=='evaluateScenario':scenarios.lineage(db,actor,workspace,item['input_versions']+([item['output_version']] if item['output_version'] else []))
                    if item['operation_id']=='expandLookalike':lookalike.lineage(db,actor,workspace,item['input_versions']+([item['output_version']] if item['output_version'] else []))
                    if item['operation_id']=='mineConcepts':concepts.prepare(db,actor,workspace,json.loads(store.job(db,workspace,item['id'])[0]['input']),current=False,runtime=False)
                    if item['operation_id']=='allocateBudget':budget.prepare(db,actor,workspace,json.loads(store.job(db,workspace,item['id'])[0]['input']),current=False,runtime=False)
                    if item['operation_id']=='extractEntities':entity_extractions.guard_job(db,actor,workspace,item)
                    if item['operation_id']=='generateReply':reply_generation.guard_job(db,actor,workspace,item)
                    if item['operation_id']=='prepareReplyDelivery':reply_delivery.guard_job(db,actor,workspace,item)
                    if item['operation_id']=='detectEmotion':emotions.guard_job(db,actor,workspace,item)
                    if item['operation_id']=='trackEmotionChange':emotion_trajectories.guard_job(db,actor,workspace,item)
                    if item['operation_id']=='compareAttribution':app.state.attribution.guard_job(db,actor,workspace,item)
                    if item['operation_id']=='decideHandoffTiming':handoff_timings.guard_job(db,actor,workspace,item)
                    if item['operation_id']=='detectPurchaseIntent':purchase_intents.guard_job(db,actor,workspace,item)
                    if item['operation_id']=='detectComplexIssue':complex_issues.guard_job(db,actor,workspace,item)
                    if item['operation_id']=='resolveConversationMeaning':meanings.guard_job(db,actor,workspace,item)
                    if item['operation_id']=='classifyIntent':intent_classifications.guard_job(db,actor,workspace,item)
                    if item['operation_id']=='suggestDifferentiation':differentiation.guard_job(db,actor,workspace,item)
                    strategies.guard_job(db,actor,workspace,item)
                    if item['operation_id']=='reverseMarketingStrategy':marketing.guard_job(db,actor,workspace,item)
                    if item['operation_id']=='analyzeCompetitorReviews':review_analysis.guard_job(db,actor,workspace,item)
                    if item['operation_id']=='recommendProducts':content_recommendations.guard_job(db,actor,workspace,item)
                    if item['operation_id']=='evaluateRecommendationUpdate':recommendation_updates.guard_job(db,actor,workspace,item)
                    if item['operation_id']=='scoreProductPotential':product_potential.guard_job(db,actor,workspace,item)
                    if item['operation_id']=='analyzeSupplyDemand':supply_demand.guard_job(db,actor,workspace,item)
                    if item['operation_id'] in ['extractSellingPoints','generateCopy']:selling.lineage(db,workspace,item['input_versions'])
                    if item['operation_id']=='composeCreative':creatives.prepare(db,workspace,json.loads(store.job(db,workspace,item['id'])[0]['input']),current=False,runtime=False)
                return envelope(workspace, dict(items=items, page=dict(next_cursor=None, has_more=False,
                    snapshot_version=dict(id=workspace, revision=1, sha256=digest(identifiers)))))
            selection=" AND json_extract(body,'$.operation_id') IN ("+','.join('?' for _ in operations)+')' if operations else ''
            identifiers = [r['id'] for r in db.execute(
                'SELECT id FROM jobs WHERE workspace=?'+selection+' ORDER BY created DESC,id DESC', (workspace,*(operations or [])))]
            version = dict(id=workspace, revision=1, sha256=digest(identifiers))
            page = store.page(db, actor, workspace, encode(dict(resource='concept_jobs' if concept_only else 'budget_jobs' if budget_only else 'creative_jobs' if creative_only else 'copy_jobs' if copy_only else 'text_jobs' if text_only else 'image_jobs' if images_only else 'profile_jobs' if profiles_only else 'tag_jobs' if tags_only else 'data_jobs' if data_only else 'jobs', limit=limit)),
                              identifiers, version, limit, cursor)
            page['items'] = [store.job(db, workspace, identifier)[1] for identifier in page['items']]
            for item in page['items']:
                if item['operation_id']=='forecastTrends':calendar.lineage(db,workspace,item['input_versions'])
                if item['operation_id']=='importSeeds':seeds.lineage(db,actor,workspace,item['input_versions']+([item['output_version']] if item['output_version'] else []))
                if item['operation_id']=='evaluateScenario':scenarios.lineage(db,actor,workspace,item['input_versions']+([item['output_version']] if item['output_version'] else []))
                if item['operation_id']=='expandLookalike':lookalike.lineage(db,actor,workspace,item['input_versions']+([item['output_version']] if item['output_version'] else []))
                if item['operation_id']=='mineConcepts':concepts.prepare(db,actor,workspace,json.loads(store.job(db,workspace,item['id'])[0]['input']),current=False,runtime=False)
                if item['operation_id']=='allocateBudget':budget.prepare(db,actor,workspace,json.loads(store.job(db,workspace,item['id'])[0]['input']),current=False,runtime=False)
                if item['operation_id']=='extractEntities':entity_extractions.guard_job(db,actor,workspace,item)
                if item['operation_id']=='generateReply':reply_generation.guard_job(db,actor,workspace,item)
                if item['operation_id']=='prepareReplyDelivery':reply_delivery.guard_job(db,actor,workspace,item)
                if item['operation_id']=='detectEmotion':emotions.guard_job(db,actor,workspace,item)
                if item['operation_id']=='trackEmotionChange':emotion_trajectories.guard_job(db,actor,workspace,item)
                if item['operation_id']=='compareAttribution':app.state.attribution.guard_job(db,actor,workspace,item)
                if item['operation_id']=='decideHandoffTiming':handoff_timings.guard_job(db,actor,workspace,item)
                if item['operation_id']=='detectPurchaseIntent':purchase_intents.guard_job(db,actor,workspace,item)
                if item['operation_id']=='detectComplexIssue':complex_issues.guard_job(db,actor,workspace,item)
                if item['operation_id']=='resolveConversationMeaning':meanings.guard_job(db,actor,workspace,item)
                if item['operation_id']=='classifyIntent':intent_classifications.guard_job(db,actor,workspace,item)
                if item['operation_id']=='suggestDifferentiation':differentiation.guard_job(db,actor,workspace,item)
                strategies.guard_job(db,actor,workspace,item)
                if item['operation_id']=='reverseMarketingStrategy':marketing.guard_job(db,actor,workspace,item)
                if item['operation_id']=='analyzeCompetitorReviews':review_analysis.guard_job(db,actor,workspace,item)
                if item['operation_id']=='recommendProducts':content_recommendations.guard_job(db,actor,workspace,item)
                if item['operation_id']=='evaluateRecommendationUpdate':recommendation_updates.guard_job(db,actor,workspace,item)
                if item['operation_id']=='scoreProductPotential':product_potential.guard_job(db,actor,workspace,item)
                if item['operation_id']=='analyzeSupplyDemand':supply_demand.guard_job(db,actor,workspace,item)
                if item['operation_id'] in ['extractSellingPoints','generateCopy']:selling.lineage(db,workspace,item['input_versions'])
                if item['operation_id']=='composeCreative':creatives.prepare(db,workspace,json.loads(store.job(db,workspace,item['id'])[0]['input']),current=False,runtime=False)
        return envelope(workspace, page)

    @app.post('/v1/workspaces/{workspace}/artifacts')
    async def upload(workspace: str, request: Request):
        with store.connection() as db:
            access(db, request, workspace)
        async with request.form(max_files=1, max_fields=1, max_part_size=MAX_IMAGE_BYTES) as form:
            if set(form.keys()) != {'file', 'purpose'} or form['purpose'] not in ['source_data','image','template','seed'] or len(form.multi_items()) != 2:
                raise Failure(422, '当前接收一个source_data/seed CSV、image图片或template JSON；用途和文件不能重复。')
            file = form['file']
            if not hasattr(file, 'read'):
                raise Failure(422, '缺少文件字节。')
            purpose=form['purpose']
            content = await file.read((MAX_IMAGE_BYTES if purpose=='image' else MAX_LAYOUT_BYTES if purpose=='template' else MAX_BYTES) + 1)
            filename=file.filename or '本地图片'
        if purpose=='source_data':parse_csv(content, 5000, row_limit=5000)
        operation = 'uploadArtifact'
        status, result = store.command(token(request), workspace, operation, request.headers.get('Idempotency-Key'),
            dict(purpose=purpose, sha256=digest(content),**(dict(filename=filename) if purpose=='image' else {})),
            lambda db, actor: (200, images.upload(db,workspace,content,filename) if purpose=='image' else templates.upload(db,workspace,content) if purpose=='template' else seeds.upload(db,actor,workspace,content) if purpose=='seed' else service.artifact(db, workspace, content, 'text/csv',origin=store.upload_origin(content))),
            (lambda db,actor:seeds.guard(db,actor,workspace)) if purpose=='seed' else None)
        if purpose=='seed':
            with store.connection() as db:
                db.execute('BEGIN');actor=access(db,request,workspace)
                seeds.artifact_access(db,actor,workspace,result)
        return reply(operation, status, workspace, result)

    @app.put('/v1/workspaces/{workspace}/templates/{identifier}/versions')
    async def save_template(workspace: str, identifier: str, request: Request):
        profit_query(request,[])
        payload=await body(request,'saveTemplate')
        def save(db,actor):
            value=dict(requirement_id='REQ-019',operation_id='saveTemplate',data=dict(template=templates.save(db,actor,workspace,identifier,payload)))
            try:contracts.output('saveTemplate',200,envelope(workspace,value))
            except ValidationError:raise Failure(500,'模板保存结果不符合契约，本次修改未写入。','internal_error') from None
            return 200,value
        status,value=store.command(token(request),workspace,'saveTemplate:'+identifier,request.headers.get('Idempotency-Key'),payload,save)
        return reply('saveTemplate',status,workspace,value)

    @app.get('/local/workspaces/{workspace}/templates/setup')
    def template_setup(workspace: str, request: Request):
        profit_query(request,[])
        with store.connection() as db:
            access(db,request,workspace)
            return envelope(workspace,dict(starters=starters(),max_bytes=MAX_LAYOUT_BYTES,format='aiec-template-v1',evaluation_only=True))

    @app.get('/v1/workspaces/{workspace}/templates')
    @app.get('/local/workspaces/{workspace}/templates')
    def list_templates(workspace: str,request: Request,width: int | None=None,height: int | None=None,style: str | None=None,limit: int=20,cursor: str | None=None,archived: str='false',calculation_mode: str='business',purpose: str='advertising'):
        local=request.url.path.startswith('/local/')
        profit_query(request,['width','height','style','limit','cursor','calculation_mode','purpose']+(['archived'] if local else []))
        if not 1<=limit<=100 or any(v is not None and not 1<=v<=10000 for v in [width,height]) or style is not None and (not style.strip() or len(style)>80) or archived not in ['true','false'] or cursor is not None and len(cursor)>2000:raise Failure(422,'模板筛选尺寸为1至10000、风格1至80字，分页1至100，归档为true或false。')
        with store.transaction() as db:
            actor=access(db,request,workspace)
            if not local or 'calculation_mode' in request.query_params or 'purpose' in request.query_params:require_template_context(calculation_mode,purpose)
            value=templates.listing(db,actor,workspace,width,height,style,limit,cursor,archived=='true',local)
            if not local:contracts.output('listTemplates',200,envelope(workspace,value))
            return envelope(workspace,value)

    @app.get('/local/workspaces/{workspace}/templates/versions/{identifier}')
    @app.get('/local/workspaces/{workspace}/templates/{identifier}')
    def template_detail(workspace: str,identifier: str,request: Request):
        profit_query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');access(db,request,workspace)
            return envelope(workspace,templates.detail(db,workspace,identifier,'/versions/' in request.url.path))

    @app.get('/local/workspaces/{workspace}/templates/{identifier}/history')
    def template_history(workspace: str,identifier: str,request: Request,limit: int=20,cursor: str | None=None):
        profit_query(request,['limit','cursor'])
        if not 1<=limit<=100 or cursor is not None and len(cursor)>2000:raise Failure(422,'模板历史分页为1至100。')
        with store.transaction() as db:
            actor=access(db,request,workspace)
            return envelope(workspace,templates.history(db,actor,workspace,identifier,limit,cursor))

    @app.post('/local/workspaces/{workspace}/templates/{identifier}:archive')
    async def template_archive(workspace: str,identifier: str,request: Request):
        profit_query(request,[]);payload=await json_body(request)
        if not isinstance(payload,dict):raise Failure(422,'需要模板状态对象。')
        status,value=store.command(token(request),workspace,'template_archive:'+identifier,request.headers.get('Idempotency-Key'),payload,lambda db,actor:(200,templates.archive(db,workspace,identifier,payload)))
        return JSONResponse(envelope(workspace,value),status)

    @app.get('/local/workspaces/{workspace}/images/setup')
    def image_setup(workspace: str, request: Request):
        profit_query(request, [])
        with store.connection() as db:
            access(db,request,workspace)
            return envelope(workspace,images.setup(db,workspace))

    @app.get('/local/workspaces/{workspace}/images/sources')
    @app.get('/local/workspaces/{workspace}/images/results')
    @app.get('/local/workspaces/{workspace}/images/sources/{identifier}')
    @app.get('/local/workspaces/{workspace}/images/results/{identifier}')
    def image_objects(workspace: str, request: Request, identifier: str='', limit: int=20, cursor: str | None=None):
        profit_query(request, [] if identifier else ['limit','cursor'])
        kind='image_source' if '/sources' in request.url.path else 'image_result'
        if not 1<=limit<=100:raise Failure(422,'图片历史分页为1至100。')
        with store.transaction() as db:
            actor=access(db,request,workspace)
            if identifier:
                if kind=='image_source':
                    row=db.execute("SELECT id FROM objects WHERE workspace=? AND kind='image_source' AND json_extract(body,'$.artifact.version.id')=?",(workspace,identifier)).fetchone()
                    if not row:raise Failure(404,'图片来源不可访问。','not_found')
                    identifier=row['id']
                value,_=store.object(db,workspace,identifier,kind)
                if kind=='image_source':
                    setup=images.setup(db,workspace)
                    payload=dict(source_image=value['artifact'],model_version=setup['model_version'],quality_policy_version=setup['quality_policy_version'])
                    value=dict(value,processing_authorization=images.authorization(db,workspace,payload))
                return envelope(workspace,value)
            values=[json.loads(r[0]) for r in db.execute('SELECT body FROM objects WHERE workspace=? AND kind=? ORDER BY created DESC,id DESC',(workspace,kind))]
            ref=dict(id=workspace,revision=1,sha256=digest([v['version'] for v in values]))
            return envelope(workspace,store.page(db,actor,workspace,encode(dict(resource=kind,limit=limit)),values,ref,limit,cursor))

    @app.post('/local/workspaces/{workspace}/images/samples/{identifier}')
    def image_sample(workspace: str, identifier: str, request: Request):
        profit_query(request, [])
        with store.connection() as db:access(db,request,workspace)
        sample=next((s for s in SAMPLES if s['id']==identifier),None)
        if not sample or not image_assets_dir:raise Failure(404,'该本地公开样本未配置。','not_found')
        path=image_assets_dir.parent/sample['cache_relative']
        if path.is_symlink() or not path.is_file() or path.stat().st_size!=sample['bytes']:
            raise Failure(503,'固定公开样本文件不可用，没有下载其他图片替代。','capability_unverified')
        content=path.read_bytes()
        if digest(content)!=sample['sha256']:raise Failure(409,'公开样本摘要与记录不同。','version_conflict')
        status,value=store.command(token(request),workspace,'image_sample:'+identifier,request.headers.get('Idempotency-Key'),dict(sha256=sample['sha256']),
            lambda db,actor:(200,images.upload(db,workspace,content,sample['name'],{k:v for k,v in sample.items() if k!='cache_relative'})))
        return JSONResponse(envelope(workspace,value),status)

    @app.post('/local/workspaces/{workspace}/images/authorizations')
    async def image_authorize(workspace: str, request: Request):
        profit_query(request, [])
        value=await json_body(request)
        if not isinstance(value,dict) or set(value)!={'source_image','model_version','quality_policy_version','calculation_mode','purpose','confirmed_public_or_fictional'}:
            raise Failure(422,'图片本地处理确认需固定来源、模型、协议及明确确认。')
        contracts.input('removeImageBackground',{k:v for k,v in value.items() if k!='confirmed_public_or_fictional'})
        status,result=store.command(token(request),workspace,'image_authorization',request.headers.get('Idempotency-Key'),value,
            lambda db,actor:(200,images.authorize(db,actor,workspace,value)))
        with store.connection() as db:
            head=images.authorization(db,workspace,value)
            if not head or not head['active'] or head['version']!=result['version']:
                raise Failure(409,'此前确认已撤回或有新版本，请重新核对后提交。','version_conflict')
        return JSONResponse(envelope(workspace,result),status)

    @app.post('/local/workspaces/{workspace}/images/authorizations/{identifier}:revoke')
    def image_revoke(workspace: str, identifier: str, request: Request):
        profit_query(request, [])
        status,value=store.command(token(request),workspace,'image_revoke:'+identifier,request.headers.get('Idempotency-Key'),dict(id=identifier),lambda db,actor:(200,images.revoke(db,workspace,identifier)))
        return JSONResponse(envelope(workspace,value),status)

    @app.post('/v1/workspaces/{workspace}/images:remove-background')
    async def remove_image(workspace: str, request: Request):
        profit_query(request, [])
        payload=await body(request,'removeImageBackground')
        with store.connection() as db:
            access(db,request,workspace)
            refs=images.prepare(db,workspace,payload)
        frozen=dict(payload,_image_authorization=refs[-1])
        def submit(db,actor):
            refs=images.prepare(db,workspace,frozen)
            return 202,store.new_job(db,actor,workspace,'removeImageBackground',frozen,refs)
        status,value=store.command(token(request),workspace,'removeImageBackground',request.headers.get('Idempotency-Key'),frozen,submit)
        return reply('removeImageBackground',status,workspace,value)

    @app.post('/v1/workspaces/{workspace}/business-policies')
    async def policy(workspace: str, request: Request):
        profit_query(request,[])
        operation = 'createBusinessPolicy'
        payload = await body(request, operation)
        status, result = store.command(token(request), workspace, operation, request.headers.get('Idempotency-Key'),
            payload, lambda db, actor: (200, service.policy(db, actor, workspace, payload)))
        return reply(operation, status, workspace, result)

    @app.post('/v1/workspaces/{workspace}/business-policies/{identifier}:prepare-activation')
    async def prepare_policy_activation(workspace: str,identifier: str,request: Request):
        profit_query(request,[]);operation='prepareBusinessPolicyActivation';payload=await body(request,operation)
        status,result=store.command(token(request),workspace,operation+':'+identifier,request.headers.get('Idempotency-Key'),payload,
            lambda db,actor:(200,policy_actions.prepare(db,actor,workspace,identifier,payload)),
            lambda db,actor:policy_actions.prepare_check(db,actor,workspace,identifier,payload))
        return reply(operation,status,workspace,result)

    @app.get('/v1/workspaces/{workspace}/actions/{identifier}')
    def get_action(workspace: str,identifier: str,request: Request):
        profit_query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');actor=access(db,request,workspace);policy_actions.access.guard(db,actor,workspace,'policy.read')
            return reply('getActionProposal',200,workspace,(notifications.frozen(db,workspace,identifier,actor) if db.execute('SELECT 1 FROM notification_proposals WHERE workspace=? AND id=?',(workspace,identifier)).fetchone() else policy_actions.frozen(db,workspace,identifier))['proposal'])

    @app.post('/v1/workspaces/{workspace}/actions/{identifier}/reviews')
    @app.post('/v1/workspaces/{workspace}/actions/{identifier}/executions')
    async def policy_action_command(workspace: str,identifier: str,request: Request):
        profit_query(request,[]);review=request.url.path.endswith('/reviews');operation='reviewAction' if review else 'executeAction';payload=await body(request,operation)
        def library(db):return notifications if db.execute('SELECT 1 FROM notification_proposals WHERE workspace=? AND id=?',(workspace,identifier)).fetchone() else policy_actions
        def check(db,actor):
            if review:return library(db).check(db,actor,workspace,identifier,payload,'policy.review')
            return library(db).execute_check(db,actor,workspace,identifier,payload)
        status,result=store.command(token(request),workspace,operation+':'+identifier,request.headers.get('Idempotency-Key'),payload,
            lambda db,actor:(200,(library(db).review if review else library(db).execute)(db,actor,workspace,identifier,payload)),check)
        return reply(operation,status,workspace,result)

    @app.get('/v1/workspaces/{workspace}/executions/{identifier}')
    def get_policy_execution(workspace: str,identifier: str,request: Request):
        profit_query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');actor=access(db,request,workspace);policy_actions.access.guard(db,actor,workspace,'policy.read')
            return reply('getExecution',200,workspace,notifications.execution(db,workspace,identifier,actor) if db.execute('SELECT 1 FROM notification_executions WHERE workspace=? AND id=?',(workspace,identifier)).fetchone() else policy_actions.execution(db,workspace,identifier))

    @app.get('/local/workspaces/{workspace}/policy-actions/setup')
    def policy_action_setup(workspace: str,request: Request):
        profit_query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');actor=access(db,request,workspace)
            return envelope(workspace,policy_actions.access.setup(db,actor,workspace))

    @app.get('/local/workspaces/{workspace}/policy-actions/evidence/{identifier}')
    def policy_action_evidence(workspace: str,identifier: str,request: Request):
        profit_query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');actor=access(db,request,workspace);policy_actions.access.guard(db,actor,workspace,'policy.read')
            value,_=store.object(db,workspace,identifier,'policy_execution_evidence')
            return envelope(workspace,value)

    @app.get('/local/workspaces/{workspace}/policy-actions/{identifier}')
    def policy_action_detail(workspace: str,identifier: str,request: Request):
        profit_query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');actor=access(db,request,workspace);policy_actions.access.guard(db,actor,workspace,'policy.read')
            return envelope(workspace,policy_actions.detail(db,workspace,identifier))

    @app.get('/local/workspaces/{workspace}/policy-actions')
    def policy_action_list(workspace: str,request: Request,policy_id: str,limit: int=20,cursor: str|None=None):
        profit_query(request,['policy_id','limit','cursor'])
        if not 1<=limit<=100 or cursor is not None and len(cursor)>2000:raise Failure(422,'启用历史分页参数无效。')
        with store.transaction() as db:
            actor=access(db,request,workspace)
            return envelope(workspace,policy_actions.listing(db,actor,workspace,policy_id,limit,cursor))

    @app.post('/v1/workspaces/{workspace}/business-policies/{identifier}/versions')
    async def revise_policy(workspace: str,identifier: str,request: Request):
        profit_query(request,[]);operation='reviseBusinessPolicy';payload=await body(request,operation)
        status,result=store.command(token(request),workspace,operation+':'+identifier,request.headers.get('Idempotency-Key'),payload,
            lambda db,actor:(200,policies.revise(db,actor,workspace,identifier,payload)))
        return reply(operation,status,workspace,result)

    @app.get('/v1/workspaces/{workspace}/business-policies')
    def list_policies(workspace: str,request: Request,purpose: str,kind: str|None=None,limit: int=20,cursor: str|None=None):
        profit_query(request,['purpose','kind','limit','cursor']);require_analytics(purpose)
        if not 1<=limit<=100 or cursor is not None and len(cursor)>2000 or kind is not None and kind not in contracts.documents['resources.schema.json']['$defs']['BusinessPolicyKind']['enum']:raise Failure(422,'规则种类或分页参数无效。')
        with store.transaction() as db:
            actor=access(db,request,workspace)
            return reply('listBusinessPolicies',200,workspace,policies.listing(db,actor,workspace,purpose,kind,limit,cursor))

    @app.get('/v1/workspaces/{workspace}/business-policies/{identifier}')
    def get_policy(workspace: str,identifier: str,request: Request,purpose: str,version: int|None=None):
        profit_query(request,['purpose','version']);require_analytics(purpose)
        if version is not None and not 1<=version<=9223372036854775807:raise Failure(422,'规则版本须为可存储的正整数。')
        with store.connection() as db:
            db.execute('BEGIN');access(db,request,workspace)
            return reply('getBusinessPolicy',200,workspace,policies.read(db,workspace,identifier,version))

    @app.get('/local/workspaces/{workspace}/business-policy-versions/{identifier}')
    def fixed_policy(workspace: str,identifier: str,request: Request,purpose: str):
        profit_query(request,['purpose']);require_analytics(purpose)
        with store.connection() as db:
            db.execute('BEGIN');access(db,request,workspace)
            return reply('getBusinessPolicy',200,workspace,policies.fixed(db,workspace,identifier))

    @app.get('/local/workspaces/{workspace}/tags/rules')
    @app.get('/local/workspaces/{workspace}/tags/rules/{identifier}')
    def tag_rules(workspace: str, request: Request, purpose: str, identifier: str = '', limit: int = 20, cursor: str | None = None):
        allowed = {'purpose'} if identifier else {'purpose','limit','cursor'}
        if set(request.query_params)-allowed or len(request.query_params.multi_items())!=len(request.query_params) or not 1<=limit<=100:
            raise Failure(422,'标签规则查询参数无效。')
        require_analytics(purpose)
        with store.transaction() as db:
            actor=access(db,request,workspace)
            if identifier:
                policy,_=store.object(db,workspace,identifier,'policy')
                if policy['definition']['kind']!='tagging':
                    raise Failure(404,'该记录不是标签规则。','not_found')
                return envelope(workspace,policy)
            values=[json.loads(r['body']) for r in db.execute("SELECT body FROM objects WHERE workspace=? AND kind='policy' AND json_extract(body,'$.definition.kind')='tagging' ORDER BY created DESC,id DESC",(workspace,))]
            summaries=[dict(version=v['version'],name=v['name'],created_at=v['created_at'],tag_count=len(v['definition']['tags'])) for v in values]
            ref=dict(id=workspace,revision=1,sha256=digest([s['version'] for s in summaries]))
            return envelope(workspace,store.page(db,actor,workspace,encode(dict(resource='tag_rules',purpose=purpose,limit=limit)),summaries,ref,limit,cursor))

    @app.put('/v1/workspaces/{workspace}/audiences/{identifier}/versions')
    async def save_audience(workspace: str, identifier: str, request: Request):
        profit_query(request, [])
        payload = await body(request, 'saveAudience')
        analysis_context(payload)
        # Replays recheck membership and the fixed source; a cached write is not an authority grant.
        with store.connection() as db:
            access(db, request, workspace)
            audiences.source(db, workspace, payload['profile_version'])
        status, result = store.command(token(request), workspace, 'saveAudience:' + identifier,
            request.headers.get('Idempotency-Key'), payload,
            lambda db, actor: (200, audiences.save(db, actor, workspace, identifier, payload)))
        return reply('saveAudience', status, workspace, result)

    @app.post('/v1/workspaces/{workspace}/audiences:preview')
    async def preview_audience(workspace: str, request: Request):
        profit_query(request, [])
        payload = await body(request, 'previewAudience')
        with store.connection() as db:
            access(db, request, workspace)
            audiences.execution(db, workspace, payload)
        status, result = store.command(token(request), workspace, 'previewAudience',
            request.headers.get('Idempotency-Key') or uid(), payload,
            lambda db, actor: (200, audiences.preview(db, workspace, payload)))
        return reply('previewAudience', status, workspace, result)

    @app.get('/local/workspaces/{workspace}/audiences/definitions')
    @app.get('/local/workspaces/{workspace}/audiences/definitions/{identifier}/versions')
    @app.get('/local/workspaces/{workspace}/audiences/versions/{version_id}')
    def audience_rules(workspace: str, request: Request, purpose: str, identifier: str = '', version_id: str = '', limit: int = 20, cursor: str | None = None):
        profit_query(request, ['purpose'] if version_id else ['purpose','limit','cursor'])
        require_analytics(purpose)
        if not 1 <= limit <= 100:
            raise Failure(422, '受众规则分页为1至100。')
        with store.transaction() as db:
            actor = access(db, request, workspace)
            if version_id:
                value, _ = store.object(db, workspace, version_id, 'audience_definition')
                source, _, _ = audiences.source(db, workspace, value['profile_version'])
                head = audiences.head(db, workspace, value['audience_id'])
                return envelope(workspace, dict(definition=value, head_version=head['version'], current=head['version']==value['version'], profile_name=source['snapshot']['name']))
            if identifier:
                if not audiences.head(db, workspace, identifier):
                    raise Failure(404, '受众规则不可访问。', 'not_found')
                values=[json.loads(r[0]) for r in db.execute("SELECT body FROM objects WHERE workspace=? AND kind='audience_definition' AND json_extract(body,'$.audience_id')=? ORDER BY created DESC,id DESC", (workspace, identifier))]
            else:
                values=[store.object(db, workspace, json.loads(r[0])['version']['id'], 'audience_definition')[0] for r in db.execute('SELECT body FROM audiences WHERE workspace=? ORDER BY id', (workspace,))]
            summaries=[dict(audience_id=v['audience_id'], version=v['version'], sequence=v['sequence'], name=v['name'], profile_version=v['profile_version'], calculation_mode=v['calculation_mode'], purpose=v['purpose'], created_at=v['created_at']) for v in values]
            ref=dict(id=workspace,revision=1,sha256=digest([s['version'] for s in summaries]))
            return envelope(workspace,store.page(db,actor,workspace,encode(dict(resource='audience_definitions',audience_id=identifier,limit=limit)),summaries,ref,limit,cursor))

    @app.get('/local/workspaces/{workspace}/profiles/plans')
    @app.get('/local/workspaces/{workspace}/profiles/plans/{identifier}')
    @app.get('/local/workspaces/{workspace}/profiles/plans/{identifier}/history')
    def read_profile_plans(workspace: str, request: Request, purpose: str, identifier: str = ''):
        profit_query(request, ['purpose'])
        require_analytics(purpose)
        with store.connection() as db:
            db.execute('BEGIN')
            access(db, request, workspace)
            if identifier:
                plan = profile_plans.read(db, workspace, identifier)
                if request.url.path.endswith('/history'):
                    controls = [json.loads(r[0]) for r in db.execute("SELECT body FROM objects WHERE workspace=? AND kind='profile_plan_definition' AND json_extract(body,'$.plan_id')=? ORDER BY created DESC,id DESC", (workspace, identifier))]
                    occurrences = [dict(json.loads(r[0]), job=store.job(db, workspace, r[1])[1]) for r in db.execute('SELECT body,job FROM profile_occurrences WHERE plan=? ORDER BY generation DESC,slot DESC,attempt DESC', (identifier,))]
                    return envelope(workspace, dict(controls=controls, occurrences=occurrences))
                return envelope(workspace, plan)
            return envelope(workspace, dict(items=[json.loads(r[0]) for r in db.execute('SELECT body FROM profile_plans WHERE workspace=? ORDER BY id', (workspace,))]))

    @app.post('/local/workspaces/{workspace}/profiles/plans/{identifier}:{action}')
    async def control_profile_plan(workspace: str, identifier: str, action: str, request: Request):
        profit_query(request, [])
        payload = await json_body(request)
        status, result = store.command(token(request), workspace, 'profilePlan:' + identifier + ':' + action,
            request.headers.get('Idempotency-Key'), payload,
            lambda db, actor: (200, profile_plans.action(db, actor, workspace, identifier, action, payload)))
        return JSONResponse(envelope(workspace, result), status)

    @app.get('/local/workspaces/{workspace}/profiles/rules')
    @app.get('/local/workspaces/{workspace}/profiles/rules/{identifier}')
    def profile_rules(workspace: str, request: Request, purpose: str, identifier: str = '', limit: int = 20, cursor: str | None = None):
        profit_query(request, ['purpose'] if identifier else ['purpose','limit','cursor'])
        if not 1 <= limit <= 100:
            raise Failure(422, '画像规则分页为1至100。')
        require_analytics(purpose)
        with store.transaction() as db:
            actor=access(db, request, workspace)
            if identifier:
                value, _ = store.object(db, workspace, identifier, 'policy')
                if value['definition']['kind'] != 'profile':
                    raise Failure(404, '画像规则不可访问。', 'not_found')
                return envelope(workspace, value)
            values=[json.loads(r[0]) for r in db.execute("SELECT body FROM objects WHERE workspace=? AND kind='policy' AND json_extract(body,'$.definition.kind')='profile' ORDER BY created DESC,id DESC", (workspace,))]
            version=dict(id=workspace,revision=1,sha256=digest([v['version'] for v in values]))
            return envelope(workspace,store.page(db,actor,workspace,encode(dict(resource='profile_rules',limit=limit)),values,version,limit,cursor))

    @app.get('/local/workspaces/{workspace}/selling-points/setup')
    def text_setup(workspace: str,request: Request):
        profit_query(request,[])
        with store.connection() as db:
            access(db,request,workspace);return envelope(workspace,selling.setup(db,workspace))

    @app.post('/local/workspaces/{workspace}/selling-points/details')
    @app.post('/local/workspaces/{workspace}/selling-points/products')
    async def text_input(workspace: str,request: Request):
        profit_query(request,[]);payload=await json_body(request);details=request.url.path.endswith('/details')
        contracts.definition('local-text.schema.json','DetailsInput' if details else 'ProductInput',payload)
        operation='localTextDetails' if details else 'localProductFromDataset';key=request.headers.get('Idempotency-Key')
        def check(db,actor):
            selling.authority(db,workspace)
            if not details:selling.lineage(db,workspace,[payload['source_version']])
            else:
                if payload['confirmed_public_or_fictional'] is not True:raise Failure(403,'需确认详情可供本机试算。','policy_unconfirmed')
                cached=db.execute('SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(workspace,actor,operation,key)).fetchone()
                if cached:selling.artifact_access(db,workspace,json.loads(cached[0]))
        status,result=store.command(token(request),workspace,operation,key,payload,
            lambda db,actor:(200,(selling.details if details else selling.create_product)(db,workspace,payload)),
            check)
        return JSONResponse(envelope(workspace,result),status)

    @app.get('/local/workspaces/{workspace}/selling-points/products/versions/{identifier}')
    @app.get('/local/workspaces/{workspace}/selling-points/products/{identifier}')
    @app.get('/local/workspaces/{workspace}/selling-points/models/{identifier}')
    @app.get('/local/workspaces/{workspace}/selling-points/results/{identifier}')
    @app.get('/local/workspaces/{workspace}/selling-points/attempts/{identifier}')
    def text_resource(workspace: str,identifier: str,request: Request):
        profit_query(request,[])
        with store.connection() as db:
            access(db,request,workspace);selling.authority(db,workspace)
            if '/products/' in request.url.path:value=selling.read(db,workspace,identifier,'/versions/' in request.url.path)
            elif '/attempts/' in request.url.path:
                row=db.execute('SELECT body FROM text_attempts WHERE workspace=? AND job=?',(workspace,identifier)).fetchone()
                if not row:raise Failure(404,'尚无可读取的模型输出记录。','not_found')
                value=json.loads(row[0]);selling.lineage(db,workspace,value['input_versions'])
            else:
                value,_=store.object(db,workspace,identifier,'text_model' if '/models/' in request.url.path else 'selling_points');selling.lineage(db,workspace,[value['version']])
            return envelope(workspace,value)

    @app.get('/local/workspaces/{workspace}/selling-points/products')
    def text_products(workspace: str,request: Request,limit: int=20,cursor: str|None=None):
        profit_query(request,['limit','cursor'])
        if not 1<=limit<=100 or cursor is not None and len(cursor)>2000:raise Failure(422,'商品分页参数无效。')
        with store.transaction() as db:
            actor=access(db,request,workspace);selling.authority(db,workspace)
            heads=[json.loads(r[0]) for r in db.execute('SELECT body FROM product_heads WHERE workspace=? ORDER BY id',(workspace,))];refs=[h['latest_version'] for h in heads]
            page=store.page(db,actor,workspace,'canonical_products_v1',refs,dict(id=workspace,revision=1,sha256=digest(refs)),limit,cursor)
            page['items']=[selling.read(db,workspace,ref['id'],True) for ref in page['items']];return envelope(workspace,page)

    @app.get('/local/workspaces/{workspace}/selling-points/sources')
    def text_sources(workspace: str,request: Request,limit: int=20,cursor: str|None=None):
        profit_query(request,['limit','cursor'])
        if not 1<=limit<=100 or cursor is not None and len(cursor)>2000:raise Failure(422,'商品来源分页参数无效。')
        with store.transaction() as db:
            actor=access(db,request,workspace);selling.authority(db,workspace)
            ids=[r[0] for r in db.execute("SELECT id FROM objects WHERE workspace=? AND kind='dataset' AND json_extract(body,'$.snapshot.base_kind')='product' AND json_extract(body,'$.snapshot.state')<>'quarantined' ORDER BY created DESC,id DESC",(workspace,))]
            page=store.page(db,actor,workspace,'selling_product_sources_v1',ids,dict(id=workspace,revision=1,sha256=digest(ids)),limit,cursor)
            values=[]
            for identifier in page['items']:
                value,_=store.object(db,workspace,identifier,'dataset');selling.lineage(db,workspace,[value['version']]);s=value['snapshot'];values.append({k:s[k] for k in ['version','name','kind','base_kind','accepted_count']})
            page['items']=values;return envelope(workspace,page)

    @app.get('/local/workspaces/{workspace}/copy/setup')
    def copy_setup(workspace: str,request: Request):
        profit_query(request,[])
        with store.connection() as db:
            access(db,request,workspace);return envelope(workspace,copies.setup(db,workspace))

    @app.get('/local/workspaces/{workspace}/copy/sources/{identifier}')
    @app.get('/local/workspaces/{workspace}/copy/results/{identifier}')
    @app.get('/local/workspaces/{workspace}/copy/copies/{identifier}')
    @app.get('/local/workspaces/{workspace}/copy/attempts/{identifier}')
    @app.get('/local/workspaces/{workspace}/copy/models/{identifier}')
    def copy_resource(workspace: str,identifier: str,request: Request):
        profit_query(request,[])
        with store.connection() as db:
            access(db,request,workspace);selling.authority(db,workspace)
            if '/sources/' in request.url.path:
                obj,_=store.object(db,workspace,identifier,'selling_points');source,product=copies.source(db,workspace,obj['version']);value=dict(selling_points=source,product=product)
            elif '/copies/' in request.url.path:value=copies.read_copy(db,workspace,identifier)
            elif '/results/' in request.url.path:value=copies.collection(db,workspace,identifier)
            elif '/attempts/' in request.url.path:value=copies.attempt(db,workspace,identifier)
            else:
                value,_=store.object(db,workspace,identifier,'text_model');selling.lineage(db,workspace,[value['version']])
                if value['definition']['algorithm']!='qwen3-copy-candidates-v1':raise Failure(404,'该版本不是文案模型。','not_found')
            return envelope(workspace,value)

    @app.get('/local/workspaces/{workspace}/copy/sources')
    def copy_sources(workspace: str,request: Request,limit: int=20,cursor: str|None=None):
        profit_query(request,['limit','cursor'])
        if not 1<=limit<=100 or cursor is not None and len(cursor)>2000:raise Failure(422,'固定卖点分页参数无效。')
        with store.transaction() as db:
            actor=access(db,request,workspace);selling.authority(db,workspace)
            ids=[r[0] for r in db.execute("SELECT id FROM objects WHERE workspace=? AND kind='selling_points' ORDER BY created DESC,id DESC",(workspace,))]
            page=store.page(db,actor,workspace,'copy_sources_v1',ids,dict(id=workspace,revision=1,sha256=digest(ids)),limit,cursor);values=[]
            for identifier in page['items']:
                obj,_=store.object(db,workspace,identifier,'selling_points');source,product=copies.source(db,workspace,obj['version']);values.append(dict(version=source['version'],product_title=product['title'],input_product_version=product['version'],point_count=len(source['selling_points']),created_at=source['created_at']))
            page['items']=values;return envelope(workspace,page)

    @app.get('/local/workspaces/{workspace}/copy/copies')
    def saved_copies(workspace: str,request: Request,limit: int=20,cursor: str|None=None):
        profit_query(request,['limit','cursor'])
        if not 1<=limit<=100 or cursor is not None and len(cursor)>2000:raise Failure(422,'文案版本分页参数无效。')
        with store.transaction() as db:
            actor=access(db,request,workspace);selling.authority(db,workspace)
            ids=[r[0] for r in db.execute("SELECT id FROM objects WHERE workspace=? AND kind='copy' ORDER BY created DESC,id DESC",(workspace,))]
            page=store.page(db,actor,workspace,encode(dict(resource='saved_copies_v1',limit=limit)),ids,dict(id=workspace,revision=1,sha256=digest(ids)),limit,cursor);page['items']=[copies.read_copy(db,workspace,identifier) for identifier in page['items']];return envelope(workspace,page)

    @app.post('/local/workspaces/{workspace}/copy/copies/versions')
    async def edit_copy(workspace: str,request: Request):
        profit_query(request,[]);payload=await json_body(request);contracts.definition('local-copy.schema.json','CopyEdit',payload);key=request.headers.get('Idempotency-Key')
        def check(db,actor):
            copies.edit_input(db,workspace,payload)
            old=db.execute("SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation='localCopyEdit' AND key=?",(workspace,actor,key)).fetchone()
            if old:copies.read_copy(db,workspace,json.loads(old[0])['copy']['version']['id'])
        status,value=store.command(token(request),workspace,'localCopyEdit',key,payload,lambda db,actor:(200,copies.edit(db,workspace,payload)),check);return JSONResponse(envelope(workspace,value),status)

    @app.post('/v1/workspaces/{workspace}/copy:review')
    async def review_copy(workspace: str,request: Request):
        profit_query(request,[]);operation='reviewCopy';payload=await body(request,operation);key=request.headers.get('Idempotency-Key')
        status,result=store.command(token(request),workspace,operation,key,payload,
            lambda db,actor:(200,copy_reviews.review(db,workspace,payload)),
            lambda db,actor:copy_reviews.check_replay(db,workspace,payload,actor,key))
        return reply(operation,status,workspace,result)

    @app.get('/local/workspaces/{workspace}/copy/review-library')
    def copy_review_library(workspace: str,request: Request):
        from .copy_review_library import ReviewLibrary
        profit_query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');access(db,request,workspace);selling.authority(db,workspace)
            value=ReviewLibrary(store,contracts).setup(db,workspace)
            selling.lineage(db,workspace,[value['dictionary']['definition']['version'],value['builtin']['version']])
            return envelope(workspace,value)

    @app.put('/local/workspaces/{workspace}/copy/review-library')
    async def select_copy_review_library(workspace: str,request: Request):
        from .copy_review_library import ReviewLibrary
        profit_query(request,[]);payload=await json_body(request);key=request.headers.get('Idempotency-Key')
        def check(db,actor):
            selling.authority(db,workspace)
            if isinstance(payload,dict) and 'dictionary_version' in payload:
                contracts.definition('common.schema.json','VersionRef',payload['dictionary_version']);selling.lineage(db,workspace,[payload['dictionary_version']])
        status,value=store.command(token(request),workspace,'selectAutomaticCopyDictionary',key,payload,
            lambda db,actor:(200,ReviewLibrary(store,contracts).select(db,actor,workspace,payload)),check)
        return JSONResponse(envelope(workspace,value),status)

    @app.get('/local/workspaces/{workspace}/copy/automatic-reviews/{identifier}')
    def automatic_copy_review(workspace: str,identifier: str,request: Request):
        profit_query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');access(db,request,workspace)
            return envelope(workspace,copy_reviews.read(db,workspace,identifier,automatic=True))

    @app.get('/local/workspaces/{workspace}/copy/reviews/{identifier}')
    def saved_copy_review(workspace: str,identifier: str,request: Request):
        profit_query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');access(db,request,workspace)
            return envelope(workspace,copy_reviews.read(db,workspace,identifier))

    @app.get('/local/workspaces/{workspace}/copy/reviews')
    def copy_review_history(workspace: str,request: Request,copy_id: str|None=None,limit: int=20,cursor: str|None=None):
        profit_query(request,['copy_id','limit','cursor'])
        if not 1<=limit<=100 or cursor is not None and len(cursor)>2000:raise Failure(422,'词库检查历史分页参数无效。')
        with store.transaction() as db:
            actor=access(db,request,workspace)
            return envelope(workspace,copy_reviews.listing(db,actor,workspace,copy_id,limit,cursor))

    @app.post('/v1/workspaces/{workspace}/concepts:mine')
    async def mine_concepts(workspace: str,request: Request):
        profit_query(request,[]);operation='mineConcepts';payload=await body(request,operation);key=request.headers.get('Idempotency-Key','')
        if not 16<=len(key)<=200:raise Failure(422,'概念挖掘需要16至200字符的Idempotency-Key。')
        def precheck(db,actor):concepts.prepare(db,actor,workspace,payload)
        status,result=store.command(token(request),workspace,operation,key,payload,
            lambda db,actor:(202,store.new_job(db,actor,workspace,operation,payload,concepts.prepare(db,actor,workspace,payload)['refs'])),precheck)
        return reply(operation,status,workspace,result)

    @app.get('/local/workspaces/{workspace}/concepts/setup')
    def concepts_setup(workspace: str,request: Request):
        profit_query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');actor=access(db,request,workspace);return envelope(workspace,concepts.setup(db,actor,workspace))

    @app.get('/local/workspaces/{workspace}/concepts/sources')
    def concepts_sources(workspace: str,request: Request,limit: int=20,cursor: str|None=None):
        profit_query(request,['limit','cursor'])
        if not 1<=limit<=100 or cursor is not None and len(cursor)>2000:raise Failure(422,'概念来源分页参数无效。')
        with store.transaction() as db:
            actor=access(db,request,workspace);return envelope(workspace,concepts.sources(db,actor,workspace,limit,cursor))

    @app.get('/local/workspaces/{workspace}/concepts/sources/{identifier}')
    def concepts_source(workspace: str,identifier: str,request: Request):
        profit_query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');actor=access(db,request,workspace);return envelope(workspace,concepts.source(db,actor,workspace,identifier))

    @app.get('/local/workspaces/{workspace}/concepts/results/{identifier}')
    def concepts_result(workspace: str,identifier: str,request: Request):
        profit_query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');actor=access(db,request,workspace);return envelope(workspace,concepts.read(db,actor,workspace,identifier))

    @app.get('/local/workspaces/{workspace}/concepts/results')
    def concepts_results(workspace: str,request: Request,limit: int=20,cursor: str|None=None):
        profit_query(request,['limit','cursor'])
        if not 1<=limit<=100 or cursor is not None and len(cursor)>2000:raise Failure(422,'概念结果分页参数无效。')
        with store.transaction() as db:
            actor=access(db,request,workspace);concepts.access.guard(db,actor,workspace,'policy.read');ids=[r[0] for r in db.execute("SELECT id FROM objects WHERE workspace=? AND kind='concept_result' ORDER BY created DESC,id DESC",(workspace,))];page=store.page(db,actor,workspace,encode(dict(resource='concept_results',limit=limit)),ids,dict(id=workspace,revision=1,sha256=digest(ids)),limit,cursor);page['items']=[concepts.read(db,actor,workspace,id) for id in page['items']];return envelope(workspace,page)

    @app.post('/v1/workspaces/{workspace}/budgets:allocate')
    async def allocate_budget(workspace: str,request: Request):
        profit_query(request,[]);operation='allocateBudget';payload=await body(request,operation);key=request.headers.get('Idempotency-Key','')
        if not 16<=len(key)<=200:raise Failure(422,'预算建议需要16至200字符的Idempotency-Key。')
        with store.connection() as db:
            db.execute('BEGIN');actor=access(db,request,workspace);frozen=budget.freeze(db,actor,workspace,payload)
        status,result=store.command(token(request),workspace,operation,key,frozen,
            lambda db,actor:(202,store.new_job(db,actor,workspace,operation,frozen,budget.prepare(db,actor,workspace,frozen)['refs'])),
            lambda db,actor:budget.prepare(db,actor,workspace,frozen))
        return reply(operation,status,workspace,result)

    @app.get('/local/workspaces/{workspace}/budgets/setup')
    def budget_setup(workspace: str,request: Request):
        profit_query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');actor=access(db,request,workspace);return envelope(workspace,budget.setup(db,actor,workspace))

    @app.get('/local/workspaces/{workspace}/budgets/sources')
    def budget_sources(workspace: str,request: Request,limit: int=20,cursor: str|None=None):
        profit_query(request,['limit','cursor'])
        if not 1<=limit<=100 or cursor is not None and len(cursor)>2000:raise Failure(422,'预算来源分页参数无效。')
        with store.transaction() as db:
            actor=access(db,request,workspace);return envelope(workspace,budget.sources(db,actor,workspace,limit,cursor))

    @app.get('/local/workspaces/{workspace}/budgets/sources/{identifier}')
    def budget_source(workspace: str,identifier: str,request: Request):
        profit_query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');actor=access(db,request,workspace);return envelope(workspace,budget.source(db,actor,workspace,identifier))

    @app.get('/local/workspaces/{workspace}/budgets/results/{identifier}')
    def budget_result(workspace: str,identifier: str,request: Request):
        profit_query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');actor=access(db,request,workspace);return envelope(workspace,budget.read(db,actor,workspace,identifier))

    @app.get('/local/workspaces/{workspace}/budgets/results')
    def budget_results(workspace: str,request: Request,limit: int=20,cursor: str|None=None):
        profit_query(request,['limit','cursor'])
        if not 1<=limit<=100 or cursor is not None and len(cursor)>2000:raise Failure(422,'预算结果分页参数无效。')
        with store.transaction() as db:
            actor=access(db,request,workspace);budget.access.guard(db,actor,workspace,'policy.read');ids=[r[0] for r in db.execute("SELECT id FROM objects WHERE workspace=? AND kind='budget_plan' ORDER BY created DESC,id DESC",(workspace,))];page=store.page(db,actor,workspace,encode(dict(resource='budget_results',limit=limit)),ids,dict(id=workspace,revision=1,sha256=digest(ids)),limit,cursor);page['items']=[budget.read(db,actor,workspace,id) for id in page['items']];return envelope(workspace,page)

    @app.post('/v1/workspaces/{workspace}/creatives:compose')
    async def compose_creative(workspace: str,request: Request):
        profit_query(request,[]);operation='composeCreative';payload=await body(request,operation);key=request.headers.get('Idempotency-Key','')
        if not 16<=len(key)<=200:raise Failure(422,'合成需要16至200字符的Idempotency-Key。')
        with store.connection() as db:
            db.execute('BEGIN');access(db,request,workspace);frozen=creatives.freeze(db,workspace,payload)
        status,result=store.command(token(request),workspace,operation,key,frozen,
            lambda db,actor:(202,store.new_job(db,actor,workspace,operation,frozen,creatives.prepare(db,workspace,frozen)['refs'])),
            lambda db,actor:creatives.prepare(db,workspace,frozen))
        return reply(operation,status,workspace,result)

    @app.get('/local/workspaces/{workspace}/creative/setup')
    def creative_setup(workspace: str,request: Request):
        profit_query(request,[])
        with store.connection() as db:
            access(db,request,workspace);return envelope(workspace,creatives.setup(db,workspace))

    @app.get('/local/workspaces/{workspace}/creative/images')
    def creative_images(workspace: str,request: Request,limit: int=20,cursor: str|None=None):
        profit_query(request,['limit','cursor'])
        if not 1<=limit<=100 or cursor is not None and len(cursor)>2000:raise Failure(422,'透明图片分页参数无效。')
        with store.transaction() as db:
            actor=access(db,request,workspace);return envelope(workspace,creatives.image_choices(db,actor,workspace,limit,cursor))

    @app.get('/local/workspaces/{workspace}/creative/images/{identifier}')
    @app.get('/local/workspaces/{workspace}/creative/images/{identifier}/content')
    def creative_image(workspace: str,identifier: str,request: Request):
        profit_query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');access(db,request,workspace);value,content=creatives.image_detail(db,workspace,identifier)
        if request.url.path.endswith('/content'):return Response(content,media_type=value['artifact']['media_type'])
        return envelope(workspace,value)

    @app.get('/local/workspaces/{workspace}/creative/templates/{identifier}')
    def creative_template(workspace: str,identifier: str,request: Request):
        profit_query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');access(db,request,workspace);return envelope(workspace,creatives.template_detail(db,workspace,identifier))

    @app.get('/local/workspaces/{workspace}/creative/results/{identifier}')
    def creative_result(workspace: str,identifier: str,request: Request):
        profit_query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');access(db,request,workspace);return envelope(workspace,creatives.read(db,workspace,identifier))

    @app.get('/local/workspaces/{workspace}/creative/results')
    def creative_results(workspace: str,request: Request,limit: int=20,cursor: str|None=None):
        profit_query(request,['limit','cursor'])
        if not 1<=limit<=100 or cursor is not None and len(cursor)>2000:raise Failure(422,'合成历史分页参数无效。')
        with store.transaction() as db:
            actor=access(db,request,workspace);ids=[r[0] for r in db.execute("SELECT id FROM objects WHERE workspace=? AND kind='creative' ORDER BY created DESC,id DESC",(workspace,))]
            page=store.page(db,actor,workspace,encode(dict(resource='creative_results_v1',limit=limit)),ids,dict(id=workspace,revision=1,sha256=digest(ids)),limit,cursor);page['items']=[creatives.read(db,workspace,id) for id in page['items']];return envelope(workspace,page)

    @app.post('/v1/workspaces/{workspace}/copy:generate')
    async def generate_copy(workspace: str,request: Request):
        profit_query(request,[]);operation='generateCopy';payload=await body(request,operation)
        status,result=store.command(token(request),workspace,operation,request.headers.get('Idempotency-Key'),payload,
            lambda db,actor:(202,store.new_job(db,actor,workspace,operation,payload,copies.refs(payload))),
            lambda db,actor:copies.prepare(db,workspace,payload))
        return reply(operation,status,workspace,result)

    @app.post('/v1/workspaces/{workspace}/products/selling-points:extract')
    async def extract_selling_points(workspace: str,request: Request):
        profit_query(request,[]);operation='extractSellingPoints';payload=await body(request,operation)
        status,result=store.command(token(request),workspace,operation,request.headers.get('Idempotency-Key'),payload,
            lambda db,actor:(202,store.new_job(db,actor,workspace,operation,payload,[payload['product_version'],payload['model_version'],selling.prepare(db,workspace,payload)['artifact']['version']])),
            lambda db,actor:selling.prepare(db,workspace,payload,current=False))
        return reply(operation,status,workspace,result)

    @app.post('/v1/workspaces/{workspace}/datasets')
    @app.post('/v1/workspaces/{workspace}/datasets:standardize')
    @app.post('/v1/workspaces/{workspace}/forecasts')
    @app.post('/v1/workspaces/{workspace}/profiles/tags:calculate')
    @app.post('/v1/workspaces/{workspace}/profiles:refresh')
    async def compute(workspace: str, request: Request):
        operation = 'refreshProfiles' if request.url.path.endswith('/profiles:refresh') else 'calculateTags' if request.url.path.endswith('/tags:calculate') else 'forecastTrends' if request.url.path.endswith('/forecasts') else 'standardizeDataset' if request.url.path.endswith(':standardize') else 'registerDataset'
        payload = await body(request, operation)
        if operation == 'forecastTrends' and not forecast_python:
            raise Failure(503, '本地三模型环境未配置，输入已保留。', 'capability_unverified')

        def submit(db, actor):
            refs = service.prepare_job(db, workspace, operation, payload,actor=actor)
            if operation == 'refreshProfiles':
                return 202, profiles.submit(db, actor, workspace, payload, refs)
            return 202, store.new_job(db, actor, workspace, operation, payload, refs)
        status, result = store.command(token(request), workspace, operation, request.headers.get('Idempotency-Key'), payload, submit,
            precheck=(lambda db,actor:calendar.model_calendar(db,workspace,payload['event_calendar_version'])) if operation=='forecastTrends' else (lambda db,actor:profiles.prepare(db,workspace,payload,actor)) if operation=='refreshProfiles' and payload.get('tag_knowledge_version') else None)
        return reply(operation, status, workspace, result)

    from .job_routes import register_job_routes
    register_job_routes(app,http,emotions=emotions,emotion_trajectories=emotion_trajectories,meanings=meanings,complex_issues=complex_issues,purchase_intents=purchase_intents,handoff_timings=handoff_timings,intent_classifications=intent_classifications,entity_extractions=entity_extractions,review_analysis=review_analysis,content_recommendations=content_recommendations,recommendation_updates=recommendation_updates,product_potential=product_potential,supply_demand=supply_demand,tag_knowledge=tag_knowledge,supply_risks=supply_risks,report_exports=report_exports,reports=reports,competitor_collections=competitor_collections,calendar=calendar,concepts=concepts,budget=budget,selling=selling,creatives=creatives,seeds=seeds,lookalike=lookalike,scenarios=scenarios,packages=packages,copies=copies,images=images,service=service)

    @app.get('/v1/workspaces/{workspace}/artifacts/{identifier}')
    @app.get('/v1/workspaces/{workspace}/artifacts/{identifier}/content')
    def artifact(workspace: str, identifier: str, request: Request):
        with store.connection() as db:
            db.execute('BEGIN');actor=access(db, request, workspace)
            value, content = store.object(db, workspace, identifier, 'artifact')
            tag_knowledge.guard_dependencies(db,actor,workspace,[value['version']])
            supply_risks.artifact_access(db,actor,workspace,value)
            report_exports.artifact_access(db,actor,workspace,value)
            reports.artifact_access(db,actor,workspace,value)
            competitor_collections.artifact_access(db,actor,workspace,value)
            copy_source_reviews.artifact_access(db,workspace,value)
            selling.artifact_access(db,workspace,value)
            creatives.artifact_access(db,workspace,value)
            budget.artifact_access(db,actor,workspace,value)
            supply_demand.artifact_access(db,actor,workspace,value)
            reply_revisions.artifact_access(db,actor,workspace,value)
            reply_generation.artifact_access(db,actor,workspace,value)
            reply_delivery.artifact_access(db,actor,workspace,value)
            quick_replies.artifact_access(db,actor,workspace,value)
            emotions.artifact_access(db,actor,workspace,value)
            emotion_trajectories.artifact_access(db,actor,workspace,value)
            app.state.support_history_analysis.artifact_access(db,actor,workspace,value)
            meanings.artifact_access(db,actor,workspace,value)
            service_metrics.artifact_access(db,actor,workspace,value)
            collaboration_metrics.artifact_access(db,actor,workspace,value)
            app.state.attribution.artifact_access(db,actor,workspace,value)
            complex_issues.artifact_access(db,actor,workspace,value)
            purchase_intents.artifact_access(db,actor,workspace,value)
            handoff_timings.artifact_access(db,actor,workspace,value)
            handoffs.artifact_access(db,actor,workspace,value)
            intent_classifications.artifact_access(db,actor,workspace,value)
            entity_extractions.artifact_access(db,actor,workspace,value)
            review_analysis.artifact_access(db,actor,workspace,value)
            differentiation.artifact_access(db,actor,workspace,value)
            strategies.artifact_access(db,actor,workspace,value)
            marketing.artifact_access(db,actor,workspace,value)
            content_recommendations.artifact_access(db,actor,workspace,value)
            recommendation_updates.artifact_access(db,actor,workspace,value)
            product_potential.artifact_access(db,actor,workspace,value)
            concepts.artifact_access(db,actor,workspace,value)
            seeds.artifact_access(db,actor,workspace,value)
            lookalike.artifact_access(db,actor,workspace,value)
            scenarios.artifact_access(db,actor,workspace,value)
            package_filename=packages.artifact_access(db,actor,workspace,value)
            calendar.lineage(db,workspace,value.get('source_versions',[]))
        if request.url.path.endswith('/content'):
            return Response(content, media_type=value['media_type'], headers={'Content-Disposition': 'attachment; filename="'+(package_filename or 'aiec-data')+'"'})
        return reply('getArtifact', 200, workspace, value)

    @app.get('/v1/workspaces/{workspace}/datasets')
    @app.get('/v1/workspaces/{workspace}/datasets/{identifier}')
    @app.get('/v1/workspaces/{workspace}/datasets/{identifier}/records')
    @app.get('/local/workspaces/{workspace}/tags/sources')
    @app.get('/local/workspaces/{workspace}/profiles/sources')
    @app.get('/local/workspaces/{workspace}/audiences/sources')
    def datasets(workspace: str, request: Request, identifier: str = ''):
        query = request.query_params
        require_analytics(query.get('purpose'))
        allowed = ({'purpose', 'limit', 'cursor', 'version'} if request.url.path.endswith('/records')
                   else {'purpose', 'version'}) if identifier else {'purpose', 'limit', 'cursor', 'kind'}
        tag_sources=request.url.path.endswith('/tags/sources')
        profile_sources=request.url.path.endswith('/profiles/sources')
        audience_sources=request.url.path.endswith('/audiences/sources')
        if audience_sources:
            allowed={'purpose','limit','cursor'}
        if tag_sources:
            allowed={'purpose','limit','cursor'}
        if profile_sources and query.get('kind') not in ['tags','behavior']:
            raise Failure(422, '选择tags或behavior来源。')
        if not profile_sources and query.get('kind') and query['kind'] not in contracts.documents['resources.schema.json']['$defs']['DatasetKind']['enum']:
            raise Failure(422, '数据类型无效。')
        if set(query.keys()) - allowed or len(query.multi_items()) != len(query.keys()):
            raise Failure(422, '查询参数不存在或重复。')
        try:
            limit = int(query.get('limit', 25))
            version = int(query.get('version', 1))
        except ValueError:
            raise Failure(422, '分页和版本必须为整数。')
        if not 1 <= limit <= 100 or version != 1:
            raise Failure(422, '分页为1至100；不可变快照当前修订为1。')
        with store.transaction() as db:
            actor = access(db, request, workspace)
            if identifier:
                wrapper, _ = store.object(db, workspace, identifier, 'dataset')
                tag_knowledge.guard_dependencies(db,actor,workspace,[wrapper['version']])
                if not request.url.path.endswith('/records'):
                    return reply('getDatasetSnapshot', 200, workspace, dict(snapshot=wrapper['snapshot'], availability=service.availability(db, workspace, wrapper['snapshot'])))
                items, ref, operation = wrapper['records'], wrapper['version'], 'listDatasetRecords'
            else:
                wrappers = [json.loads(r['body']) for r in db.execute(
                    "SELECT body FROM objects WHERE workspace=? AND kind='dataset' ORDER BY created DESC,id DESC", (workspace,))]
                selected = [w['snapshot'] for w in wrappers if profile_sources or not query.get('kind') or w['snapshot']['kind'] == query['kind']]
                if tag_sources:
                    selected=[s for s in selected if s['kind']=='standardized' and s['base_kind']=='consumer' and s['state']!='quarantined']
                if profile_sources:
                    expected, base = ('tagged_consumer','consumer') if query['kind']=='tags' else ('standardized','behavior')
                    selected=[s for s in selected if s['kind']==expected and s['base_kind']==base and s['state']!='quarantined']
                if audience_sources:
                    selected=[s for s in selected if s['kind']=='profile' and s['base_kind']=='consumer' and s['state']!='quarantined']
                items = [dict(version=s['version'], name=s['name'], kind=s['kind'], state=s['state'],
                              accepted_count=s['accepted_count'], base_kind=s['base_kind'],
                              evaluation_only=s['evaluation_only'], availability=service.availability(db, workspace, s)) for s in selected]
                tag_knowledge.guard_dependencies(db,actor,workspace,[s['version'] for s in selected])
                ref = dict(id=workspace, revision=1, sha256=digest([s['version'] for s in selected]))
                operation = 'listDatasets'
            scope = encode(dict(path=request.url.path, purpose='analytics', kind=query.get('kind'), limit=limit, version=version))
            result = store.page(db, actor, workspace, scope, items, ref, limit, query.get('cursor'))
            if identifier:
                result['availability'] = service.availability(db, workspace, wrapper['snapshot'])
            return reply(operation, 200, workspace, result)
    return app
