"""Shared asynchronous job reads and controls, with current domain guards."""
import json
from fastapi import Request
from .store import Failure


def register_job_routes(app,http,*, emotions,emotion_trajectories,meanings,complex_issues,purchase_intents,handoff_timings,intent_classifications,entity_extractions,review_analysis,content_recommendations,recommendation_updates,product_potential,supply_demand,tag_knowledge,supply_risks,report_exports,reports,competitor_collections,calendar,concepts,budget,selling,creatives,seeds,lookalike,scenarios,packages,copies,images,service):
    store=http.store;access=http.access;reply=http.reply;body=http.body;token=http.token
    @app.get('/v1/workspaces/{workspace}/jobs/{identifier}')
    @app.get('/v1/workspaces/{workspace}/jobs/{identifier}/result')
    async def job(workspace: str, identifier: str, request: Request):
        with store.connection() as db:
            db.execute('BEGIN');actor=access(db, request, workspace)
            row, value = store.job(db, workspace, identifier)
            if value['operation_id']=='generateReply':app.state.reply_generation.guard_job(db,actor,workspace,value)
            if value['operation_id']=='prepareReplyDelivery':app.state.reply_delivery.guard_job(db,actor,workspace,value)
            if value['operation_id']=='detectEmotion':emotions.guard_job(db,actor,workspace,value)
            if value['operation_id']=='trackEmotionChange':emotion_trajectories.guard_job(db,actor,workspace,value)
            if value['operation_id']=='compareAttribution':app.state.attribution.guard_job(db,actor,workspace,value)
            if value['operation_id']=='decideHandoffTiming':handoff_timings.guard_job(db,actor,workspace,value)
            if value['operation_id']=='detectPurchaseIntent':purchase_intents.guard_job(db,actor,workspace,value)
            if value['operation_id']=='detectComplexIssue':complex_issues.guard_job(db,actor,workspace,value)
            if value['operation_id']=='resolveConversationMeaning':meanings.guard_job(db,actor,workspace,value)
            if value['operation_id']=='classifyIntent':intent_classifications.guard_job(db,actor,workspace,value)
            if value['operation_id']=='extractEntities':entity_extractions.guard_job(db,actor,workspace,value)
            if value['operation_id']=='suggestDifferentiation':app.state.differentiation.guard_job(db,actor,workspace,value)
            app.state.strategies.guard_job(db,actor,workspace,value)
            if value['operation_id']=='reverseMarketingStrategy':app.state.marketing.guard_job(db,actor,workspace,value)
            if value['operation_id']=='analyzeCompetitorReviews':review_analysis.guard_job(db,actor,workspace,value)
            if value['operation_id']=='evaluateRecommendationUpdate':recommendation_updates.guard_job(db,actor,workspace,value)
            if value['operation_id']=='recommendProducts':content_recommendations.guard_job(db,actor,workspace,value)
            if value['operation_id']=='scoreProductPotential':product_potential.guard_job(db,actor,workspace,value)
            if value['operation_id']=='analyzeSupplyDemand':supply_demand.guard_job(db,actor,workspace,value)
            tag_knowledge.guard_dependencies(db,actor,workspace,value['input_versions']+([value['output_version']] if value['output_version'] else []))
            if value['operation_id']=='detectSupplyChainRisks':
                original=json.loads(row['input']);supply_risks.snapshot(db,actor,workspace,original['news_snapshot']);supply_risks.monitor(db,actor,workspace,original['monitor_version'])
                if value['output_version']:supply_risks.result(db,actor,workspace,value['output_version'])
            if value['operation_id']=='exportReport':
                original=json.loads(row['input']);report_exports.reports.read(db,actor,workspace,original['report_version']['id'])
            if value['operation_id']=='generateReport':
                reports.execution(db,actor,workspace,identifier,json.loads(row['input']),current=False)
            if value['operation_id']=='collectCompetitorData':competitor_collections.policy(db,actor,workspace,json.loads(row['input'])['source_policy_version'])
            if value['operation_id']=='forecastTrends':calendar.lineage(db,workspace,value['input_versions'])
            if value['operation_id']=='mineConcepts':concepts.prepare(db,actor,workspace,json.loads(row['input']),current=False,runtime=False)
            if value['operation_id']=='allocateBudget':budget.prepare(db,actor,workspace,json.loads(row['input']),current=False,runtime=False)
            if value['operation_id'] in ['extractSellingPoints','generateCopy']:selling.lineage(db,workspace,value['input_versions'])
            if value['operation_id']=='composeCreative':creatives.prepare(db,workspace,json.loads(row['input']),current=False,runtime=False)
            if value['operation_id']=='importSeeds':seeds.lineage(db,actor,workspace,value['input_versions']+([value['output_version']] if value['output_version'] else []))
            if value['operation_id']=='evaluateScenario':scenarios.lineage(db,actor,workspace,value['input_versions']+([value['output_version']] if value['output_version'] else []))
            if value['operation_id']=='expandLookalike':lookalike.lineage(db,actor,workspace,value['input_versions']+([value['output_version']] if value['output_version'] else []))
            if request.url.path.endswith('/result'):
                if value['state'] != 'succeeded' or not row['result']:
                    raise Failure(409, '任务尚未产生成功结果，请查看任务状态。', 'version_conflict')
                result = json.loads(row['result'])
                if value['operation_id']=='evaluateScenario':
                    saved=scenarios.read(db,actor,workspace,value['output_version']['id']);expected=dict(matched_rule_ids=[saved['scenario_id']] if saved['targets'] else [],proposals=[],provenance=saved['provenance'],evaluation_version=saved['version'],validation_artifact=saved['report'],transport_capability=saved['transport_capability'])
                    if result['data']!=expected:raise Failure(409,'场景回执与固定结果不同。','version_conflict')
                if value['operation_id']=='expandLookalike':
                    saved=lookalike.read(db,actor,workspace,value['output_version']['id']);data=result['data']
                    if data['expansion_version']!=saved['version'] or data['artifact']!=saved['artifact'] or data['evaluations']!=saved['evaluations']:raise Failure(409,'扩展任务回执与固定结果不同。','version_conflict')
                if value['operation_id']=='prepareAudiencePackage':
                    saved=packages.read(db,actor,workspace,value['output_version']['id']);data=result['data']
                    if data['package_version']!=saved['version'] or any(data[k]!=saved[k] for k in ['artifact','eligible','excluded','provenance']):
                        raise Failure(409,'定向包任务回执与固定结果不同。','version_conflict')
                if value['operation_id']=='importSeeds':
                    saved=seeds.read(db,actor,workspace,value['output_version']['id'])
                    data=result['data']
                    if data['seed_version']!=saved['version'] or data['error_artifact']!=saved['validation_artifact'] or any(data[k]!=saved[k] for k in ['valid','duplicates','rejected']):
                        raise Failure(409,'种子任务回执与固定知识库集合不同。','version_conflict')
                if value['operation_id']=='mineConcepts':
                    record=concepts.read(db,actor,workspace,value['output_version']['id'])
                    if record['result']!=result:raise Failure(409,'概念任务回执与固定结果不同。','version_conflict')
                if value['operation_id']=='allocateBudget':
                    record=budget.read(db,actor,workspace,value['output_version']['id'])
                    if record['result']!=result:raise Failure(409,'预算任务回执与固定建议不同。','version_conflict')
                if value['operation_id']=='extractSellingPoints':
                    original=json.loads(row['input']);selling.lineage(db,workspace,value['input_versions']);selling.product(db,workspace,result['data']['product_version'])
                if value['operation_id']=='exportReport':
                    saved_export=report_exports.read(db,actor,workspace,value['output_version']['id'])
                    if result!=saved_export['result']:raise Failure(409,'导出回执与固定文件组不同。','version_conflict')
                if value['operation_id']=='generateReport':
                    saved=reports.read(db,actor,workspace,value['output_version']['id'])
                    if result['data']!=dict(report=saved['report'],provenance=saved['provenance']):raise Failure(409,'报告任务回执与固定结果不同。','version_conflict')
                if value['operation_id']=='collectCompetitorData':
                    saved=competitor_collections.read(db,actor,workspace,value['output_version']['id'])
                    if result['data']['snapshot']!=saved['version'] or result['data']['errors_artifact']!=saved['errors_artifact'] or result['data']['provenance']!=saved['provenance']:raise Failure(409,'采集任务回执与快照不同。','version_conflict')
                if value['operation_id']=='generateCopy':copies.collection(db,workspace,value['output_version']['id'])
                if value['operation_id']=='detectSupplyChainRisks':
                    if supply_risks.result(db,actor,workspace,value['output_version'])['result']!=result:raise Failure(409,'风险任务回执与固定结果不同。','version_conflict')
                if value['operation_id']=='composeCreative':creatives.read(db,workspace,value['output_version']['id'])
                if value['operation_id'] in ['registerDataset','standardizeDataset']:
                    output, _ = store.object(db, workspace, value['output_version']['id'], 'dataset', value['output_version'])
                    target = result if value['operation_id'] == 'registerDataset' else result['data']
                    target['availability'] = service.availability(db, workspace, output['snapshot'])
                return reply('getJobResult', 200, workspace, result)
            return reply('getJob', 200, workspace, value)

    @app.post('/v1/workspaces/{workspace}/jobs/{identifier}:cancel')
    @app.post('/v1/workspaces/{workspace}/jobs/{identifier}:retry')
    async def control(workspace: str, identifier: str, request: Request):
        operation = 'cancelJob' if request.url.path.endswith(':cancel') else 'retryJob'
        payload = await body(request, operation)
        timing_control=None;purchase_control=None;recommendation_update_control=None;emotion_control=None;meaning_control=None;complex_control=None;intent_control=None;entity_control=None;review_control=None;retry_recommendation=None;cancel_recommendation=None;retry_demand=None;retry_potential=None;cancel_potential=None;retry_risk=None;retry_budget=None;retry_concepts=None;retry_seeds=None;retry_look=None;retry_scenario=None;retry_package=None;retry_competitor=None;retry_report=None;retry_export=None
        if operation == 'cancelJob':
            with store.connection() as db:
                actor=access(db,request,workspace);_,candidate=store.job(db,workspace,identifier)
                if candidate['operation_id'] in ['detectEmotion','trackEmotionChange']:emotion_control=('cancel',candidate,None,emotions if candidate['operation_id']=='detectEmotion' else emotion_trajectories)
                if candidate['operation_id']=='decideHandoffTiming':timing_control=('cancel',candidate,None)
                if candidate['operation_id']=='detectPurchaseIntent':purchase_control=('cancel',candidate,None)
                if candidate['operation_id']=='detectComplexIssue':complex_control=('cancel',candidate,None)
                if candidate['operation_id']=='resolveConversationMeaning':meaning_control=('cancel',candidate,None)
                if candidate['operation_id']=='classifyIntent':intent_control=('cancel',candidate,None)
                if candidate['operation_id']=='extractEntities':entity_control=('cancel',candidate,None)
                if candidate['operation_id']=='analyzeCompetitorReviews':review_control=('cancel',candidate,None)
                if candidate['operation_id']=='evaluateRecommendationUpdate':recommendation_update_control=(candidate,None)
                if candidate['operation_id']=='recommendProducts':cancel_recommendation=candidate
                if candidate['operation_id']=='scoreProductPotential':cancel_potential=candidate
        if operation == 'retryJob':
            with store.connection() as db:
                actor=access(db, request, workspace)
                original, current = store.job(db, workspace, identifier)
                if current['operation_id'] in ['detectEmotion','trackEmotionChange']:emotion_control=('retry',current,json.loads(original['input']),emotions if current['operation_id']=='detectEmotion' else emotion_trajectories)
                if current['operation_id']=='decideHandoffTiming':timing_control=('retry',current,json.loads(original['input']))
                if current['operation_id']=='detectPurchaseIntent':purchase_control=('retry',current,json.loads(original['input']))
                if current['operation_id']=='detectComplexIssue':complex_control=('retry',current,json.loads(original['input']))
                if current['operation_id']=='resolveConversationMeaning':meaning_control=('retry',current,json.loads(original['input']))
                if current['operation_id']=='classifyIntent':intent_control=('retry',current,json.loads(original['input']))
                if current['operation_id']=='extractEntities':entity_control=('retry',current,json.loads(original['input']))
                if current['operation_id']=='analyzeCompetitorReviews':review_control=('retry',current,json.loads(original['input']))
                if current['operation_id']=='evaluateRecommendationUpdate':recommendation_update_control=(current,json.loads(original['input']))
                if current['operation_id']=='recommendProducts':retry_recommendation=(json.loads(original['input']),current['input_versions'])
                if current['operation_id']=='scoreProductPotential':retry_potential=(json.loads(original['input']),current['input_versions'])
                if current['operation_id']=='analyzeSupplyDemand':retry_demand=(json.loads(original['input']),current['input_versions'])
                if current['operation_id']=='detectSupplyChainRisks':retry_risk=(json.loads(original['input']),current['input_versions'])
                if current['operation_id']=='exportReport':retry_export=(json.loads(original['input']),current['input_versions'])
                if current['operation_id']=='generateReport':retry_report=json.loads(original['input'])
                if current['operation_id']=='collectCompetitorData':retry_competitor=json.loads(original['input'])
                if current['operation_id']=='prepareAudiencePackage':retry_package=(json.loads(original['input']),current['input_versions'])
                if current['operation_id']=='evaluateScenario':retry_scenario=(json.loads(original['input']),current['input_versions'])
                if current['operation_id']=='expandLookalike':retry_look=(json.loads(original['input']),current['input_versions'])
                if current['operation_id']=='importSeeds':
                    retry_seeds=(json.loads(original['input']),current['input_versions'])
                if current['operation_id']=='mineConcepts':
                    retry_concepts=json.loads(original['input']);concepts.prepare(db,actor,workspace,retry_concepts)
                if current['operation_id']=='allocateBudget':
                    retry_budget=json.loads(original['input']);budget.prepare(db,actor,workspace,retry_budget)
                if current['operation_id'] == 'removeImageBackground':
                    # A cached retry receipt cannot stand in for a currently active processing grant.
                    images.prepare(db, workspace, json.loads(original['input']))
                if current['operation_id']=='generateCopy':copies.prepare(db,workspace,json.loads(original['input']))
                if current['operation_id']=='extractSellingPoints':selling.prepare(db,workspace,json.loads(original['input']),current=False)
                if current['operation_id']=='composeCreative':creatives.prepare(db,workspace,json.loads(original['input']))
        with store.connection() as db:
            original_generation,generation_job=store.job(db,workspace,identifier)
            generation_control=(generation_job,json.loads(original_generation['input'])) if generation_job['operation_id'] in ['generateReply','prepareReplyDelivery','suggestDifferentiation','reverseMarketingStrategy','planLaunch','planHarvest','planRepurchase','planWinback'] else None
        def generation_control_check(db,actor):
            lib=app.state.strategies.libs[generation_control[0]['operation_id']] if generation_control[0]['operation_id'] in app.state.strategies.libs else app.state.marketing if generation_control[0]['operation_id']=='reverseMarketingStrategy' else app.state.differentiation if generation_control[0]['operation_id']=='suggestDifferentiation' else app.state.reply_delivery if generation_control[0]['operation_id']=='prepareReplyDelivery' else app.state.reply_generation;lib.guard(db,actor,workspace,True);lib.guard_job(db,actor,workspace,generation_control[0])
            if operation=='retryJob' and lib.prepare(db,actor,workspace,generation_control[1])['refs']!=generation_control[0]['input_versions']:raise Failure(409,'生成原固定输入不同。','version_conflict')
        with store.connection() as db:
            actor=access(db,request,workspace);attribution_row,attribution_job=store.job(db,workspace,identifier)
        def attribution_control_check(db,actor):
            lib=app.state.attribution;lib.guard(db,actor,workspace,True);lib.guard_job(db,actor,workspace,attribution_job)
            if operation=='retryJob' and lib.prepare(db,actor,workspace,json.loads(attribution_row['input']))['refs']!=attribution_job['input_versions']:raise Failure(409,'归因原输入不同。','version_conflict')
        action = lambda db, actor: (200, service.cancel(db, workspace, identifier, payload) if operation == 'cancelJob'
                                   else service.retry(db, actor, workspace, identifier, payload))
        def emotion_control_check(db,actor):
            lib=emotion_control[3];lib.guard(db,actor,workspace,True)
            if emotion_control[0]=='cancel':lib.guard_job(db,actor,workspace,emotion_control[1])
            elif lib.prepare(db,actor,workspace,emotion_control[2])['refs']!=emotion_control[1]['input_versions']:raise Failure(409,'情绪原固定输入不同。','version_conflict')
        def timing_control_check(db,actor):
            handoff_timings.guard(db,actor,workspace,True)
            if timing_control[0]=='cancel':handoff_timings.guard_job(db,actor,workspace,timing_control[1])
            elif handoff_timings.prepare(db,actor,workspace,timing_control[2])['refs']!=timing_control[1]['input_versions']:raise Failure(409,'时机原固定输入不同。','version_conflict')
        def purchase_control_check(db,actor):
            purchase_intents.guard(db,actor,workspace,True)
            if purchase_control[0]=='cancel':purchase_intents.guard_job(db,actor,workspace,purchase_control[1])
            elif purchase_intents.prepare(db,actor,workspace,purchase_control[2])['refs']!=purchase_control[1]['input_versions']:raise Failure(409,'购买原输入不同。','version_conflict')
        def complex_control_check(db,actor):
            complex_issues.guard(db,actor,workspace,True)
            if complex_control[0]=='cancel':complex_issues.guard_job(db,actor,workspace,complex_control[1])
            elif complex_issues.prepare(db,actor,workspace,complex_control[2])['refs']!=complex_control[1]['input_versions']:raise Failure(409,'复杂问题原输入不同。','version_conflict')
        def meaning_control_check(db,actor):
            meanings.guard(db,actor,workspace,True)
            if meaning_control[0]=='cancel':meanings.guard_job(db,actor,workspace,meaning_control[1])
            elif meanings.prepare(db,actor,workspace,meaning_control[2])['refs']!=meaning_control[1]['input_versions']:raise Failure(409,'语义原固定输入不同。','version_conflict')
        def intent_control_check(db,actor):
            intent_classifications.guard(db,actor,workspace,True)
            if intent_control[0]=='cancel':intent_classifications.guard_job(db,actor,workspace,intent_control[1])
            elif intent_classifications.prepare(db,actor,workspace,intent_control[2])['refs']!=intent_control[1]['input_versions']:raise Failure(409,'意图原固定输入不同。','version_conflict')
        def entity_control_check(db,actor):
            entity_extractions.guard(db,actor,workspace,True)
            if entity_control[0]=='cancel':entity_extractions.guard_job(db,actor,workspace,entity_control[1])
            elif entity_extractions.prepare(db,actor,workspace,entity_control[2])['refs']!=entity_control[1]['input_versions']:raise Failure(409,'实体原固定输入不同。','version_conflict')
        def review_control_check(db,actor):
            review_analysis.access.guard(db,actor,workspace,'policy.prepare')
            if review_control[0]=='cancel':review_analysis.guard_job(db,actor,workspace,review_control[1])
            elif review_analysis.prepare(db,actor,workspace,review_control[2])['refs']!=review_control[1]['input_versions']:raise Failure(409,'评论原固定输入不同。','version_conflict')
        def recommendation_update_check(db,actor):
            recommendation_updates.guard(db,actor,workspace,True);recommendation_updates.guard_job(db,actor,workspace,recommendation_update_control[0])
            if operation=='retryJob' and recommendation_updates.prepare(db,actor,workspace,recommendation_update_control[1])['refs']!=recommendation_update_control[0]['input_versions']:raise Failure(409,'推荐评估原输入不同。','version_conflict')
        def recommendation_check(db,actor):
            content_recommendations.access.guard(db,actor,workspace,'policy.prepare')
            if cancel_recommendation is not None:content_recommendations.guard_job(db,actor,workspace,cancel_recommendation)
            elif content_recommendations.prepare(db,actor,workspace,retry_recommendation[0])['refs']!=retry_recommendation[1]:raise Failure(409,'推荐原输入不同。','version_conflict')
        def potential_cancel_check(db,actor):
            product_potential.access.guard(db,actor,workspace,'policy.prepare')
            product_potential.guard_job(db,actor,workspace,cancel_potential)
        def potential_retry_check(db,actor):
            product_potential.access.guard(db,actor,workspace,'policy.prepare')
            if product_potential.prepare(db,actor,workspace,retry_potential[0])['refs']!=retry_potential[1]:raise Failure(409,'评分原固定输入不同。','version_conflict')
        def demand_retry_check(db,actor):
            if supply_demand.prepare(db,actor,workspace,retry_demand[0])['refs']!=retry_demand[1]:raise Failure(409,'供需固定输入不同，未自动换据重试。','version_conflict')
        def risk_retry_check(db,actor):
            if supply_risks.prepare(db,actor,workspace,retry_risk[0])['refs']!=retry_risk[1]:raise Failure(409,'风险原固定输入不同。','version_conflict')
        def competitor_retry_check(db,actor):competitor_collections.prepare(db,actor,workspace,retry_competitor)
        def scenario_retry_check(db,actor):
            if scenarios.prepare(db,actor,workspace,retry_scenario[0])['refs']!=retry_scenario[1]:raise Failure(409,'场景依据已改变，未自动迁移重试。','version_conflict')
        def package_retry_check(db,actor):
            if packages.prepare(db,actor,workspace,retry_package[0])['refs']!=retry_package[1]:raise Failure(409,'定向包依据已改变，请重新核对后另行提交。','version_conflict')
        def look_retry_check(db,actor):
            if lookalike.prepare(db,actor,workspace,retry_look[0])['refs']!=retry_look[1]:raise Failure(409,'相似扩展固定依据已改变。','version_conflict')
        def seed_retry_check(db,actor):
            if seeds.prepare(db,actor,workspace,retry_seeds[0])['refs']!=retry_seeds[1]:
                raise Failure(409,'种子解析实现或依据已改变，未自动迁移重试。','version_conflict')
        status, result = store.command(token(request), workspace, operation + ':' + identifier,
                                       request.headers.get('Idempotency-Key'), payload, action,
                                       attribution_control_check if attribution_job['operation_id']=='compareAttribution' else generation_control_check if generation_control is not None else emotion_control_check if emotion_control is not None else timing_control_check if timing_control is not None else purchase_control_check if purchase_control is not None else complex_control_check if complex_control is not None else meaning_control_check if meaning_control is not None else intent_control_check if intent_control is not None else entity_control_check if entity_control is not None else review_control_check if review_control is not None else recommendation_update_check if recommendation_update_control is not None else recommendation_check if cancel_recommendation is not None or retry_recommendation is not None else potential_cancel_check if cancel_potential is not None else potential_retry_check if retry_potential is not None else demand_retry_check if retry_demand is not None else risk_retry_check if retry_risk is not None else (lambda db,actor:report_exports.prepare(db,actor,workspace,retry_export[0],retry_export[1])) if retry_export is not None else (lambda db,actor:reports.retry_guard(db,actor,workspace,identifier,retry_report)) if retry_report is not None else competitor_retry_check if retry_competitor is not None else package_retry_check if retry_package is not None else scenario_retry_check if retry_scenario is not None else look_retry_check if retry_look is not None else seed_retry_check if retry_seeds is not None else (lambda db,actor:concepts.prepare(db,actor,workspace,retry_concepts)) if retry_concepts is not None else (lambda db,actor:budget.prepare(db,actor,workspace,retry_budget)) if retry_budget is not None else None)
        return reply(operation, status, workspace, result)

