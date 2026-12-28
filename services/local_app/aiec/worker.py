import json
import sqlite3
import time

from . import pipeline
from .contracts import Contracts
from .connections import Connections, CSV_PROFILE
from .forecast import Forecast, ForecastRunner
from .shopify import ShopifyReader
from .json_records import JsonRecordsReader, PROFILE as JSON_RECORDS_PROFILE
from .mysql_records import MysqlRecordsReader, PROFILE as MYSQL_RECORDS_PROFILE
from .service import Service
from .tagging import Tagging
from .profiles import Profiles
from .images import Images
from .image_runner import ImageRunner
from .selling_points import SellingPoints
from .text_runner import TextRunner
from .text_transport import PinnedTextProcess
from .copy_generation import CopyGeneration
from .creatives import Creatives
from .budget import Budget
from .concepts import Concepts
from .seeds import Seeds
from .lookalike import Lookalike
from .packages import Packages
from .store import Failure, encode, now, problem, uid


class LostLease(Exception):
    pass


class Worker:
    def __init__(self, store, lease_seconds=30, shopify_reader=None, forecast_runner=None, profile_clock=None, image_runner=None,text_runner=None,copy_transport=None,creative_font_assets_dir=None,concept_transport=None,json_records_reader=None,mysql_records_reader=None,scenario_receiver_profile=None,product_page_reader=None,competitor_clock=None,report_clock=None,alert_clock=None,notification_receiver_profile=None,risk_news_reader=None,risk_clock=None,content_encoder=None,review_encoder=None,entity_encoder=None,intent_encoder=None,meaning_encoder=None,emotion_encoder=None,speech_renderer=None,support_adapter_profile=None,package_authority_profile=None):
        self.store, self.lease_seconds = store, lease_seconds
        if package_authority_profile is not None:store.package_authority_profile=package_authority_profile
        self.service = Service(store, Contracts())
        from .attribution import Attribution
        self.attribution=Attribution(store,self.service.contracts);self.attribution.initialize()
        self.connections = Connections(store, self.service.contracts)
        self.shopify_reader = shopify_reader or ShopifyReader()
        self.json_records_reader = json_records_reader or JsonRecordsReader()
        self.mysql_records_reader = mysql_records_reader or MysqlRecordsReader()
        self.forecast = Forecast(store, self.service.contracts)
        self.forecast_runner = forecast_runner or ForecastRunner()
        self.tagging = Tagging(store, self.service.contracts)
        self.profiles = Profiles(store, self.service.contracts, profile_clock)
        self.images = Images(store, self.service.contracts)
        self.image_runner = image_runner or ImageRunner()
        self.text=SellingPoints(store,self.service.contracts)
        self.text_runner=text_runner or TextRunner()
        self.copy=CopyGeneration(store,self.service.contracts)
        self.copy_transport=copy_transport or PinnedTextProcess()
        from .reply_generation import ReplyGeneration
        self.reply_generation=ReplyGeneration(store,self.service.contracts);self.reply_generation.initialize()
        from .reply_delivery import ReplyDeliveries
        from .speech_transport import PinnedSpeechProcess
        self.speech_renderer=speech_renderer or PinnedSpeechProcess();self.reply_delivery=ReplyDeliveries(store,self.service.contracts,speech=self.speech_renderer,profile_file=support_adapter_profile);self.reply_delivery.initialize()
        self.creatives=Creatives(store,self.service.contracts,creative_font_assets_dir)
        self.budget=Budget(store,self.service.contracts)
        self.concepts=Concepts(store,self.service.contracts);self.concept_transport=concept_transport or self.copy_transport
        self.seeds=Seeds(store,self.service.contracts);self.seeds.initialize()
        self.lookalike=Lookalike(store,self.service.contracts);self.lookalike.initialize()
        self.packages=Packages(store,self.service.contracts);self.packages.initialize()
        from .scenarios import Scenarios
        from .scenario_receiver import ReceiverClient
        self.scenarios=Scenarios(store,self.service.contracts,ReceiverClient(scenario_receiver_profile));self.scenarios.initialize()
        from .competitor_collections import CompetitorCollections
        self.competitors=CompetitorCollections(store,self.service.contracts,product_page_reader,competitor_clock);self.competitors.initialize()
        from .notifications import Notifications
        self.notifications=Notifications(store,self.service.contracts,notification_receiver_profile,risk_news_reader);self.notifications.initialize()
        from .supply_risks import SupplyRisks
        from .risk_plans import RiskPlans
        self.risks=SupplyRisks(store,self.service.contracts,risk_news_reader,risk_clock,self.notifications);self.risks.initialize();self.risk_plans=RiskPlans(self.risks);self.service.supply_risks=self.risks
        from .alert_rules import AlertRules
        self.alerts=AlertRules(store,self.service.contracts,alert_clock);self.alerts.initialize()
        from .reports import Reports
        self.reports=Reports(store,self.service.contracts,report_clock);self.reports.initialize()
        from .report_exports import ReportExports
        self.report_exports=ReportExports(store,self.service.contracts,creative_font_assets_dir);self.report_exports.initialize()
        from .entity_extractions import EntityExtractions
        from .entity_transport import EntityEncoder
        self.entities=EntityExtractions(store,self.service.contracts);self.entities.initialize();self.entity_encoder=entity_encoder or EntityEncoder()
        from .emotions import Emotions
        from .emotion_trajectories import EmotionTrajectories
        from .emotion_transport import EmotionEncoder
        self.emotions=Emotions(store,self.service.contracts);self.emotions.initialize();self.emotion_trajectories=EmotionTrajectories(store,self.service.contracts);self.emotion_trajectories.initialize();self.emotion_encoder=emotion_encoder or EmotionEncoder()
        from .handoff_timings import HandoffTimings
        self.handoff_timings=HandoffTimings(store,self.service.contracts);self.handoff_timings.initialize()
        from .purchase_intents import PurchaseIntents
        self.purchase_intents=PurchaseIntents(store,self.service.contracts);self.purchase_intents.initialize()
        from .complex_issues import ComplexIssues
        self.complex_issues=ComplexIssues(store,self.service.contracts);self.complex_issues.initialize()
        from .meanings import Meanings
        from .meaning_transport import MeaningEncoder
        self.meanings=Meanings(store,self.service.contracts);self.meanings.initialize();self.meaning_encoder=meaning_encoder or MeaningEncoder()
        from .intent_classifications import IntentClassifications
        from .intent_transport import IntentEncoder
        self.intents=IntentClassifications(store,self.service.contracts);self.intents.initialize();self.intent_encoder=intent_encoder or IntentEncoder()
        from .reviews import Reviews
        from .review_transport import ReviewEncoder
        self.reviews=Reviews(store,self.service.contracts);self.reviews.initialize();self.review_encoder=review_encoder or ReviewEncoder()
        from .content_recommendations import ContentRecommendations
        from .content_transport import ContentEncoder
        self.content=ContentRecommendations(store,self.service.contracts);self.content.initialize();self.content_encoder=content_encoder or ContentEncoder()
        from .recommendation_updates import RecommendationUpdates
        self.recommendation_updates=RecommendationUpdates(store,self.service.contracts);self.recommendation_updates.initialize()
        from .product_potential import ProductPotential
        self.potential=ProductPotential(store,self.service.contracts);self.potential.initialize()
        from .supply_demand import SupplyDemand
        self.supply_demand=SupplyDemand(store,self.service.contracts);self.supply_demand.initialize()
        from .differentiation import Differentiation
        self.differentiation=Differentiation(store,self.service.contracts);self.differentiation.initialize()
        from .winback import Winback
        self.winback=Winback(store,self.service.contracts);self.winback.initialize()
        from .repurchase import Repurchase
        self.repurchase=Repurchase(store,self.service.contracts);self.repurchase.initialize()
        from .harvest import Harvest
        self.harvest=Harvest(store,self.service.contracts);self.harvest.initialize()
        from .launch import Launch
        self.launch=Launch(store,self.service.contracts);self.launch.initialize()
        from .marketing import Marketing
        self.marketing=Marketing(store,self.service.contracts);self.marketing.initialize()
        self.owner = uid()

    def claim(self):
        with self.store.transaction() as db:
            for row in db.execute('SELECT * FROM jobs WHERE lease<? ORDER BY created,id', (time.time(),)).fetchall():
                job = json.loads(row['body'])
                if job['state'] not in ['queued', 'running']:
                    continue
                job.update(state='running', revision=job['revision'] + 1)
                epoch = row['epoch'] + 1
                db.execute('UPDATE jobs SET body=?,owner=?,epoch=?,lease=? WHERE id=?',
                           (encode(job), self.owner, epoch, time.time() + self.lease_seconds, row['id']))
                self.store.audit(db, row['actor'], row['workspace'], 'worker.claim', row['id'])
                return dict(row), job, epoch
        return None

    def owned(self, db, job, epoch):
        row, current = self.store.job(db, job['workspace_id'], job['id'])
        if row['owner'] != self.owner or row['epoch'] != epoch or row['lease'] <= time.time():
            raise LostLease()
        self.store.authorize(db, row['actor'], row['workspace'])
        return row, current

    def run_once(self):
        risk_worked=self.risk_plans.tick(self.owner,self.lease_seconds)
        scenario_worked=self.scenarios.tick(self.owner,self.lease_seconds)
        competitor_worked=self.competitors.tick()
        alert_worked=self.alerts.tick()
        notification_worked=self.notifications.tick(self.owner,self.lease_seconds)
        reply_delivery_worked=self.reply_delivery.actions.tick(self.owner,self.lease_seconds)
        report_worked=self.reports.tick()
        self.profiles.tick()
        claim = self.claim()
        if not claim:
            return risk_worked or scenario_worked or bool(competitor_worked) or bool(report_worked) or bool(alert_worked) or bool(notification_worked) or bool(reply_delivery_worked)
        row, job, epoch = claim
        payload = json.loads(row['input'])
        forecast = job['operation_id'] == 'forecastTrends'
        tagging = job['operation_id'] == 'calculateTags'
        profiling = job['operation_id'] == 'refreshProfiles'
        imaging = job['operation_id'] == 'removeImageBackground'
        texting=job['operation_id']=='extractSellingPoints'
        copying=job['operation_id']=='generateCopy'
        composing=job['operation_id']=='composeCreative'
        budgeting=job['operation_id']=='allocateBudget'
        mining=job['operation_id']=='mineConcepts'
        seeding=job['operation_id']=='importSeeds'
        collecting=job['operation_id']=='collectCompetitorData'
        delivering_reply=job['operation_id']=='prepareReplyDelivery'
        delivery_attempt=None
        generating_reply=job['operation_id']=='generateReply'
        generating_attempt=None
        detecting_emotion=job['operation_id']=='detectEmotion'
        tracking_emotion=job['operation_id']=='trackEmotionChange'
        attributing=job['operation_id']=='compareAttribution'
        deciding_timing=job['operation_id']=='decideHandoffTiming'
        detecting_purchase=job['operation_id']=='detectPurchaseIntent'
        detecting_complex=job['operation_id']=='detectComplexIssue'
        resolving=job['operation_id']=='resolveConversationMeaning'
        classifying=job['operation_id']=='classifyIntent'
        extracting=job['operation_id']=='extractEntities'
        differentiating=job['operation_id']=='suggestDifferentiation'
        winning_back=job['operation_id']=='planWinback'
        repurchasing=job['operation_id']=='planRepurchase'
        harvesting=job['operation_id']=='planHarvest'
        launching=job['operation_id']=='planLaunch'
        reversing=job['operation_id']=='reverseMarketingStrategy'
        reviewing=job['operation_id']=='analyzeCompetitorReviews'
        evaluating_recommendation=job['operation_id']=='evaluateRecommendationUpdate'
        recommending=job['operation_id']=='recommendProducts'
        potentiating=job['operation_id']=='scoreProductPotential'
        demanding=job['operation_id']=='analyzeSupplyDemand'
        risking=job['operation_id']=='detectSupplyChainRisks'
        reporting=job['operation_id']=='generateReport'
        exporting=job['operation_id']=='exportReport'
        packaging=job['operation_id']=='prepareAudiencePackage'
        scening=job['operation_id']=='evaluateScenario'
        scenario_context=None;scenario_verified=None
        expanding=job['operation_id']=='expandLookalike'
        look_verified=None
        look_input=None
        prepared=None
        native = job['operation_id'] == 'testConnection' or job['operation_id'] == 'registerDataset' and payload['source']['mode'] == 'connection'
        last_heartbeat = [0.0]

        def check():
            with self.store.transaction() as db:
                _, current = self.owned(db, job, epoch)
                if current['cancel_requested']:
                    raise Failure(409, '任务已收到停止请求。', 'version_conflict')
                if delivering_reply:
                    self.reply_delivery.guard(db,row['actor'],row['workspace'],True)
                    if self.reply_delivery.prepare(db,row['actor'],row['workspace'],payload)['refs']!=job['input_versions']:raise Failure(409,'多模态准备原输入变化。','version_conflict')
                if generating_reply:
                    self.reply_generation.guard(db,row['actor'],row['workspace'],True)
                    if self.reply_generation.prepare(db,row['actor'],row['workspace'],payload)['refs']!=job['input_versions']:raise Failure(409,'回复生成原固定输入已变化。','version_conflict')
                if detecting_emotion:
                    if self.emotions.prepare(db,row['actor'],row['workspace'],payload)['refs']!=job['input_versions']:raise Failure(409,'情绪原固定输入变化。','version_conflict')
                if tracking_emotion:
                    if self.emotion_trajectories.prepare(db,row['actor'],row['workspace'],payload)['refs']!=job['input_versions']:raise Failure(409,'轨迹原固定输入变化。','version_conflict')
                if attributing:
                    if self.attribution.prepare(db,row['actor'],row['workspace'],payload)['refs']!=job['input_versions']:raise Failure(409,'归因原固定输入变化。','version_conflict')
                if deciding_timing:
                    if self.handoff_timings.prepare(db,row['actor'],row['workspace'],payload)['refs']!=job['input_versions']:raise Failure(409,'时机原固定依据变化。','version_conflict')
                if detecting_purchase:
                    if self.purchase_intents.prepare(db,row['actor'],row['workspace'],payload)['refs']!=job['input_versions']:raise Failure(409,'购买原固定依据变化。','version_conflict')
                if detecting_complex:
                    if self.complex_issues.prepare(db,row['actor'],row['workspace'],payload)['refs']!=job['input_versions']:raise Failure(409,'复杂问题原固定输入变化。','version_conflict')
                if resolving:
                    if self.meanings.prepare(db,row['actor'],row['workspace'],payload)['refs']!=job['input_versions']:raise Failure(409,'语义原固定输入已变化。','version_conflict')
                if classifying:
                    if self.intents.prepare(db,row['actor'],row['workspace'],payload)['refs']!=job['input_versions']:raise Failure(409,'意图原固定输入已改变。','version_conflict')
                if extracting:
                    if self.entities.prepare(db,row['actor'],row['workspace'],payload)['refs']!=job['input_versions']:raise Failure(409,'实体原输入已改变。','version_conflict')
                if reviewing:
                    if self.reviews.prepare(db,row['actor'],row['workspace'],payload)['refs']!=job['input_versions']:raise Failure(409,'评论原输入已改变。','version_conflict')
                if evaluating_recommendation:
                    self.recommendation_updates.guard(db,row['actor'],row['workspace'],True)
                    if self.recommendation_updates.prepare(db,row['actor'],row['workspace'],payload)['refs']!=job['input_versions']:raise Failure(409,'推荐评估原固定输入不同。','version_conflict')
                if recommending:
                    if self.content.prepare(db,row['actor'],row['workspace'],payload)['refs']!=job['input_versions']:raise Failure(409,'推荐输入已改变。','version_conflict')
                if potentiating:
                    if self.potential.prepare(db,row['actor'],row['workspace'],payload)['refs']!=job['input_versions']:raise Failure(409,'评分输入改变。','version_conflict')
                if demanding:
                    if self.supply_demand.prepare(db,row['actor'],row['workspace'],payload)['refs']!=job['input_versions']:raise Failure(409,'供需输入改变。','version_conflict')
                if risking:
                    if self.risks.prepare(db,row['actor'],row['workspace'],payload)['refs']!=job['input_versions']:raise Failure(409,'风险输入改变。','version_conflict')
                if exporting:self.report_exports.prepare(db,row['actor'],row['workspace'],payload,job['input_versions'],runtime=False)
                if reporting:self.reports.execution(db,row['actor'],row['workspace'],job['id'],payload)
                if collecting:
                    if self.competitors.prepare(db,row['actor'],row['workspace'],payload)['refs']!=job['input_versions']:raise Failure(409,'采集依据改变。','version_conflict')
                if profiling:
                    self.profiles.assert_current(db, job['workspace_id'], job['id'])
                if imaging:
                    self.images.prepare(db, job['workspace_id'], payload)
                if texting:self.text.prepare(db,job['workspace_id'],payload)
                if copying:self.copy.prepare(db,job['workspace_id'],payload)
                if composing:self.creatives.prepare(db,job['workspace_id'],payload)
                if budgeting:self.budget.prepare(db,row['actor'],job['workspace_id'],payload)
                if winning_back:
                    self.winback.guard(db,row['actor'],row['workspace'],True)
                    if self.winback.prepare(db,row['actor'],row['workspace'],payload)['refs']!=job['input_versions']:raise Failure(409,'召回固定来源已有变化。','version_conflict')
                if repurchasing:
                    self.repurchase.guard(db,row['actor'],row['workspace'],True)
                    if self.repurchase.prepare(db,row['actor'],row['workspace'],payload)['refs']!=job['input_versions']:raise Failure(409,'复购固定来源已有变化。','version_conflict')
                if harvesting:
                    self.harvest.guard(db,row['actor'],row['workspace'],True)
                    if self.harvest.prepare(db,row['actor'],row['workspace'],payload)['refs']!=job['input_versions']:raise Failure(409,'效果固定来源已有变化。','version_conflict')
                if launching:
                    self.launch.guard(db,row['actor'],row['workspace'],True)
                    if self.launch.prepare(db,row['actor'],row['workspace'],payload)['refs']!=job['input_versions']:raise Failure(409,'新品固定来源已有变化。','version_conflict')
                if reversing:
                    self.marketing.guard(db,row['actor'],row['workspace'],True)
                    if self.marketing.prepare(db,row['actor'],row['workspace'],payload)['refs']!=job['input_versions']:raise Failure(409,'营销固定来源已有变化。','version_conflict')
                if differentiating:
                    self.differentiation.guard(db,row['actor'],row['workspace'],True)
                    if self.differentiation.prepare(db,row['actor'],row['workspace'],payload)['refs']!=job['input_versions']:raise Failure(409,'差异化固定来源已有变化。','version_conflict')
                if mining:self.concepts.prepare(db,row['actor'],job['workspace_id'],payload)
                if scening:
                    self.scenarios.check_inputs(db,row['actor'],row['workspace'],payload,job['input_versions'],scenario_context)
                if expanding:
                    self.lookalike.check_inputs(db,row['actor'],job['workspace_id'],payload,job['input_versions'],look_input)
                if seeding:
                    seed_current=self.seeds.prepare(db,row['actor'],job['workspace_id'],payload)
                    if seed_current['refs']!=job['input_versions']:
                        raise Failure(409,'种子解析实现或输入已改变，原任务未自动迁移。','version_conflict')
                if packaging:
                    if self.packages.prepare(db,row['actor'],row['workspace'],payload)['refs']!=job['input_versions']:
                        raise Failure(409,'定向包用途依据已改变，原任务未自动迁移。','version_conflict')
                if time.time() - last_heartbeat[0] > self.lease_seconds / 3:
                    db.execute('UPDATE jobs SET lease=? WHERE id=?', (time.time() + self.lease_seconds, job['id']))
                    last_heartbeat[0] = time.time()
        try:
            check()
            with self.store.connection() as db:
                self.service.prepare_job(db, row['workspace'], job['operation_id'], payload, active=False,actor=row['actor'])
                if delivering_reply:
                    delivery_input=self.reply_delivery.prepare(db,row['actor'],row['workspace'],payload)
                    previous_delivery=self.reply_delivery.previous(db,row['actor'],row['workspace'],job['id'],payload)
                elif generating_reply:
                    generation_input=self.reply_generation.prepare(db,row['actor'],row['workspace'],payload)
                    previous_generation=self.reply_generation.previous_response(db,row['actor'],row['workspace'],job['id'],payload)
                elif detecting_emotion:
                    emotion_input=self.emotions.prepare(db,row['actor'],row['workspace'],payload)
                elif tracking_emotion:
                    trajectory_input=self.emotion_trajectories.prepare(db,row['actor'],row['workspace'],payload)
                elif attributing:
                    attribution_input=self.attribution.prepare(db,row['actor'],row['workspace'],payload)
                elif deciding_timing:
                    timing_input=self.handoff_timings.prepare(db,row['actor'],row['workspace'],payload)
                elif detecting_purchase:
                    purchase_input=self.purchase_intents.prepare(db,row['actor'],row['workspace'],payload)
                elif detecting_complex:
                    complex_input=self.complex_issues.prepare(db,row['actor'],row['workspace'],payload)
                elif resolving:
                    meaning_input=self.meanings.prepare(db,row['actor'],row['workspace'],payload)
                elif classifying:
                    intent_input=self.intents.prepare(db,row['actor'],row['workspace'],payload)
                elif extracting:
                    entity_input=self.entities.prepare(db,row['actor'],row['workspace'],payload)
                elif reviewing:
                    review_input=self.reviews.prepare(db,row['actor'],row['workspace'],payload)
                elif evaluating_recommendation:
                    recommendation_update_input=self.recommendation_updates.prepare(db,row['actor'],row['workspace'],payload)
                elif recommending:
                    recommendation_input=self.content.prepare(db,row['actor'],row['workspace'],payload)
                elif potentiating:
                    potential_input=self.potential.prepare(db,row['actor'],row['workspace'],payload)
                elif demanding:
                    demand_input=self.supply_demand.prepare(db,row['actor'],row['workspace'],payload)
                elif risking:
                    risk_input=self.risks.prepare(db,row['actor'],row['workspace'],payload)
                elif exporting:
                    export_input=self.report_exports.execution(db,row['actor'],row['workspace'],payload,job['input_versions'])
                elif reporting:
                    report_input=self.reports.execution(db,row['actor'],row['workspace'],job['id'],payload)
                elif collecting:
                    competitor_input=self.competitors.prepare(db,row['actor'],row['workspace'],payload)
                elif packaging:
                    package_input=self.packages.prepare(db,row['actor'],row['workspace'],payload)
                elif scening:
                    scenario_context=self.scenarios.prepare(db,row['actor'],row['workspace'],payload)
                elif expanding:
                    look_input=self.lookalike.prepare(db,row['actor'],row['workspace'],payload)
                elif seeding:
                    seed_input=self.seeds.prepare(db,row['actor'],row['workspace'],payload)
                elif winning_back:
                    winback_input=self.winback.prepare(db,row['actor'],row['workspace'],payload)
                elif repurchasing:
                    repurchase_input=self.repurchase.prepare(db,row['actor'],row['workspace'],payload)
                elif harvesting:
                    harvest_input=self.harvest.prepare(db,row['actor'],row['workspace'],payload)
                elif launching:
                    launch_input=self.launch.prepare(db,row['actor'],row['workspace'],payload)
                elif reversing:
                    marketing_input=self.marketing.prepare(db,row['actor'],row['workspace'],payload)
                elif differentiating:
                    differentiation_input=self.differentiation.prepare(db,row['actor'],row['workspace'],payload)
                elif mining:
                    concept_input=self.concepts.prepare(db,row['actor'],row['workspace'],payload)
                elif budgeting:
                    budget_input=self.budget.prepare(db,row['actor'],row['workspace'],payload)
                elif composing:
                    creative_input=self.creatives.execution(db,row['workspace'],payload)
                elif copying:
                    copy_input=self.copy.prepare(db,row['workspace'],payload)
                elif texting:
                    text_input=self.text.prepare(db,row['workspace'],payload)
                elif profiling:
                    profile_input = self.profiles.execution(db, row['workspace'], payload,row['actor'])
                elif imaging:
                    image_input = self.images.execution(db, row['workspace'], payload)
                elif tagging:
                    tag_input = self.tagging.execution(db, row['workspace'], payload)
                elif forecast:
                    model_input = self.forecast.execution(db, row['workspace'], payload)
                elif native:
                    credential_path, mapping, _, connection_descriptor = self.connections.execution(db, row['workspace'], job['operation_id'], payload)
                    policy = self.service.policy_ref(db, row['workspace'], mapping, 'field_mapping')
                elif job['operation_id'] == 'registerDataset':
                    ref = payload['source']['artifact_version']
                    _, content = self.store.object(db, row['workspace'], ref['id'], 'artifact', ref)
                    policy = self.service.policy_ref(db, row['workspace'], payload['mapping_version'], 'field_mapping')
                else:
                    policy = self.service.policy_ref(db, row['workspace'], payload['rule_version'], 'standardization')
                    sources,references=self.service.standardization_inputs(db,row['workspace'],policy,payload['source_versions'])
            if delivering_reply:
                prepared=self.reply_delivery.render(delivery_input,self.speech_renderer,check,previous_delivery)
                check()
                with self.store.transaction() as db:
                    self.owned(db,job,epoch);delivery_attempt=self.reply_delivery.record_render(db,row['actor'],row['workspace'],job['id'],payload,prepared)
            elif generating_reply:
                if previous_generation:generating_attempt,prepared=previous_generation
                else:
                    prepared=self.reply_generation.generate(generation_input,self.copy_transport,check)
                    check()
                    with self.store.transaction() as db:
                        self.owned(db,job,epoch)
                        generating_attempt=self.reply_generation.record_attempt(db,row['actor'],row['workspace'],job['id'],payload,prepared,'model_response_recorded_unreviewed')
            elif detecting_emotion:
                prepared=self.emotions.calculate(emotion_input,self.emotion_encoder,check)
            elif tracking_emotion:
                prepared=self.emotion_trajectories.calculate(trajectory_input,check)
            elif attributing:
                prepared=self.attribution.calculate(attribution_input,check)
            elif deciding_timing:
                prepared=self.handoff_timings.calculate(timing_input,check)
            elif detecting_purchase:
                prepared=self.purchase_intents.calculate(purchase_input,check)
            elif detecting_complex:
                prepared=self.complex_issues.calculate(complex_input,check)
            elif resolving:
                prepared=self.meanings.calculate(meaning_input,self.meaning_encoder,check)
            elif classifying:
                prepared=self.intents.calculate(intent_input,self.intent_encoder,check)
            elif extracting:
                prepared=self.entities.calculate(entity_input,self.entity_encoder,check)
            elif reviewing:
                prepared=self.reviews.calculate(review_input,self.review_encoder,check)
            elif evaluating_recommendation:
                prepared=self.recommendation_updates.calculate(recommendation_update_input,check)
            elif recommending:
                prepared=self.content.calculate(recommendation_input,self.content_encoder,check)
            elif potentiating:
                prepared=self.potential.calculate(potential_input,check)
            elif demanding:
                prepared=self.supply_demand.calculate(demand_input,check)
            elif risking:
                prepared=self.risks.calculate(risk_input,check)
            elif exporting:
                prepared=self.report_exports.calculate(export_input,check)
            elif reporting:
                prepared=self.reports.calculate(report_input,check)
            elif collecting:
                prepared=self.competitors.calculate(competitor_input,check)
            elif packaging:
                prepared=self.packages.calculate(package_input,check)
            elif scening:
                with self.store.connection() as db:
                    previous_prediction=self.scenarios.prediction_attempt(db,row['actor'],row['workspace'],job['id'])
                def record_prediction(response):
                    with self.store.transaction() as db:
                        self.owned(db,job,epoch)
                        self.scenarios.check_inputs(db,row['actor'],row['workspace'],payload,job['input_versions'],scenario_context)
                        self.scenarios.record_prediction(db,row['actor'],row['workspace'],job['id'],scenario_context,response)
                prepared=(self.scenarios.calculate(scenario_context,check,self.copy_transport,record_prediction,previous_prediction)
                    if scenario_context.get('demand') else self.scenarios.calculate(scenario_context,check))
                scenario_verified=self.scenarios.verify(scenario_context,prepared,check,job['id'])
            elif expanding:
                with self.store.transaction() as db:
                    self.owned(db,job,epoch);self.lookalike.begin(db,row['actor'],row['workspace'],job['id'],payload)
                prepared=self.lookalike.calculate(look_input,check)
                look_verified=self.lookalike.verify(look_input,prepared,check,job['id'])
                with self.store.transaction() as db:
                    _,current=self.owned(db,job,epoch)
                    if current['cancel_requested']:raise Failure(409,'任务已收到停止请求。','version_conflict')
                    self.lookalike.record(db,row['actor'],row['workspace'],job['id'],payload,prepared,look_verified)
            elif seeding:
                with self.store.transaction() as db:
                    self.owned(db,job,epoch)
                    self.seeds.begin(db,row['actor'],row['workspace'],job['id'],payload)
                prepared=self.seeds.calculate(seed_input,check)
                with self.store.transaction() as db:
                    _,current=self.owned(db,job,epoch)
                    if current['cancel_requested']:raise Failure(409,'任务已收到停止请求。','version_conflict')
                    self.seeds.record(db,row['actor'],row['workspace'],job['id'],payload,prepared)
            elif winning_back:
                prepared=self.winback.calculate(winback_input,self.copy_transport,check)
            elif repurchasing:
                prepared=self.repurchase.calculate(repurchase_input,self.copy_transport,check)
            elif harvesting:
                prepared=self.harvest.calculate(harvest_input,self.copy_transport,check)
            elif launching:
                prepared=self.launch.calculate(launch_input,self.copy_transport,check)
            elif reversing:
                prepared=self.marketing.calculate(marketing_input,self.copy_transport,check)
            elif differentiating:
                prepared=self.differentiation.calculate(differentiation_input,self.copy_transport,check)
            elif mining:
                prepared=self.concepts.calculate(concept_input,self.concept_transport,check)
            elif budgeting:
                prepared=self.budget.calculate(budget_input,check)
            elif composing:
                prepared=self.creatives.calculate(creative_input,check)
            elif copying:
                with self.store.transaction() as db:
                    self.owned(db,job,epoch);self.copy.begin(db,row['workspace'],job['id'],payload,copy_input)
                def record_copy(pair,response):
                    with self.store.transaction() as db:
                        _,current=self.owned(db,job,epoch)
                        if current['cancel_requested']:raise Failure(409,'任务已收到停止请求。','version_conflict')
                        self.copy.record(db,row['workspace'],job['id'],payload,pair,response)
                prepared=self.copy.generate(copy_input,self.copy_transport,check,record_copy)
            elif texting:
                prepared=self.text_runner.run(text_input,check)
            elif profiling:
                prepared = self.profiles.calculate(profile_input, check)
            elif imaging:
                prepared = self.image_runner.run(image_input, check)
            elif tagging:
                prepared = self.tagging.calculate(tag_input, check)
            elif forecast:
                prepared = self.forecast_runner.run(model_input, check)
            elif native:
                def check_connection():
                    check()
                    with self.store.connection() as db:
                        self.connections.execution(db, row['workspace'], job['operation_id'], payload)
                if connection_descriptor['profile'] == CSV_PROFILE:
                    check_connection()
                    observation = dict(csv=connection_descriptor['content'], observed_at=now())
                elif connection_descriptor['profile'] == MYSQL_RECORDS_PROFILE:
                    observation = self.mysql_records_reader.read(credential_path, payload.get('maximum_records', 500),
                        check_connection, connection_descriptor['configuration'])
                elif connection_descriptor['profile'] == JSON_RECORDS_PROFILE:
                    observation = self.json_records_reader.read(credential_path, payload.get('maximum_records', 500),
                        check_connection, connection_descriptor['configuration'])
                else:
                    observation = self.shopify_reader.read(credential_path, payload.get('maximum_records', 500), check_connection)
                prepared = pipeline.register(observation['csv'], policy, payload.get('maximum_records', 500), check_connection)
            elif job['operation_id'] == 'registerDataset':
                prepared = pipeline.register(content, policy, payload['maximum_records'], check)
            else:
                prepared = pipeline.standardize(sources, policy, check,references)
                prepared['source'] = sources[0]
                prepared['upstream_partial']=any(v['snapshot']['state']=='partial' for v in [*sources,*references.values()])
            with self.store.transaction() as db:
                _, current = self.owned(db, job, epoch)
                if current['cancel_requested']:
                    if winning_back and isinstance(prepared,dict) and 'receipt' in prepared:
                        try:self.winback.record_attempt(db,row['actor'],row['workspace'],current,payload,prepared)
                        except Failure:pass
                    if repurchasing and isinstance(prepared,dict) and 'receipt' in prepared:
                        try:self.repurchase.record_attempt(db,row['actor'],row['workspace'],current,payload,prepared)
                        except Failure:pass
                    if harvesting and isinstance(prepared,dict) and 'receipt' in prepared:
                        try:self.harvest.record_attempt(db,row['actor'],row['workspace'],current,payload,prepared)
                        except Failure:pass
                    if expanding:self.lookalike.state(db,row['workspace'],job['id'],'cancelled')
                    if seeding:self.seeds.state(db,row['workspace'],job['id'],'cancelled')
                    if copying:self.copy.state(db,row['workspace'],job['id'],'cancelled')
                    self.finish(db, current, 'cancelled')
                else:
                    if delivering_reply:
                        result,version=self.reply_delivery.publish(db,row['actor'],row['workspace'],payload,prepared,current['id'],delivery_attempt)
                    elif generating_reply:
                        result,version=self.reply_generation.publish(db,row['actor'],row['workspace'],payload,prepared,current['id'],generating_attempt['version'])
                    elif detecting_emotion:
                        result,version=self.emotions.publish(db,row['actor'],row['workspace'],payload,prepared)
                    elif tracking_emotion:
                        result,version=self.emotion_trajectories.publish(db,row['actor'],row['workspace'],payload,prepared)
                    elif attributing:
                        result,version=self.attribution.publish(db,row['actor'],row['workspace'],payload,prepared)
                    elif deciding_timing:
                        result,version=self.handoff_timings.publish(db,row['actor'],row['workspace'],payload,prepared)
                    elif detecting_purchase:
                        result,version=self.purchase_intents.publish(db,row['actor'],row['workspace'],payload,prepared)
                    elif detecting_complex:
                        result,version=self.complex_issues.publish(db,row['actor'],row['workspace'],payload,prepared)
                    elif resolving:
                        result,version=self.meanings.publish(db,row['actor'],row['workspace'],payload,prepared)
                    elif classifying:
                        result,version=self.intents.publish(db,row['actor'],row['workspace'],payload,prepared)
                    elif extracting:
                        result,version=self.entities.publish(db,row['actor'],row['workspace'],payload,prepared)
                    elif reviewing:
                        result,version=self.reviews.publish(db,row['actor'],row['workspace'],payload,prepared)
                    elif evaluating_recommendation:
                        result,version=self.recommendation_updates.publish(db,row['actor'],row['workspace'],payload,prepared)
                    elif recommending:
                        result,version=self.content.publish(db,row['actor'],row['workspace'],payload,prepared)
                    elif potentiating:
                        result,version=self.potential.publish(db,row['actor'],row['workspace'],payload,prepared)
                    elif demanding:
                        result,version=self.supply_demand.publish(db,row['actor'],row['workspace'],payload,prepared)
                    elif risking:
                        result,version=self.risks.publish(db,row['actor'],row['workspace'],payload,prepared)
                    elif exporting:
                        result,version=self.report_exports.publish(db,row['actor'],row['workspace'],payload,prepared,current['input_versions'])
                    elif reporting:
                        result,version=self.reports.publish(db,row['actor'],row['workspace'],current['id'],payload,prepared)
                    elif collecting:
                        result,version=self.competitors.publish(db,row['actor'],row['workspace'],payload,prepared,current['id'])
                    elif packaging:
                        if self.packages.prepare(db,row['actor'],row['workspace'],payload)['refs']!=current['input_versions']:
                            raise Failure(409,'定向包用途依据已改变，整次未发布。','version_conflict')
                        result,version=self.packages.publish(db,row['actor'],row['workspace'],payload,prepared)
                    elif scening:
                        result,version=self.scenarios.publish(db,row['actor'],row['workspace'],current['id'],payload,scenario_context,prepared,scenario_verified)
                    elif expanding:
                        result,version=self.lookalike.publish(db,row['actor'],row['workspace'],current['id'],payload,prepared,look_verified)
                    elif seeding:
                        result,version=self.seeds.publish(db,row['actor'],row['workspace'],current['id'],payload,prepared)
                    elif winning_back:
                        if self.winback.prepare(db,row['actor'],row['workspace'],payload)['refs']!=current['input_versions']:raise Failure(409,'召回发布与任务来源不同。','version_conflict')
                        result,version=self.winback.publish(db,row['actor'],row['workspace'],payload,prepared)
                    elif repurchasing:
                        if self.repurchase.prepare(db,row['actor'],row['workspace'],payload)['refs']!=current['input_versions']:raise Failure(409,'复购发布与任务来源不同。','version_conflict')
                        result,version=self.repurchase.publish(db,row['actor'],row['workspace'],payload,prepared)
                    elif harvesting:
                        if self.harvest.prepare(db,row['actor'],row['workspace'],payload)['refs']!=current['input_versions']:raise Failure(409,'效果发布与任务来源不同。','version_conflict')
                        result,version=self.harvest.publish(db,row['actor'],row['workspace'],payload,prepared)
                    elif launching:
                        if self.launch.prepare(db,row['actor'],row['workspace'],payload)['refs']!=current['input_versions']:raise Failure(409,'新品发布与任务来源不同。','version_conflict')
                        result,version=self.launch.publish(db,row['actor'],row['workspace'],payload,prepared)
                    elif reversing:
                        if self.marketing.prepare(db,row['actor'],row['workspace'],payload)['refs']!=current['input_versions']:raise Failure(409,'营销发布与任务固定来源不同。','version_conflict')
                        result,version=self.marketing.publish(db,row['actor'],row['workspace'],payload,prepared)
                    elif differentiating:
                        if self.differentiation.prepare(db,row['actor'],row['workspace'],payload)['refs']!=current['input_versions']:raise Failure(409,'差异化发布与任务固定来源不同。','version_conflict')
                        result,version=self.differentiation.publish(db,row['actor'],row['workspace'],payload,prepared)
                    elif mining:
                        result,version=self.concepts.publish(db,row['actor'],row['workspace'],payload,prepared)
                    elif budgeting:
                        result,version=self.budget.publish(db,row['actor'],row['workspace'],payload,prepared)
                    elif composing:
                        result,version=self.creatives.publish(db,row['workspace'],payload,prepared)
                    elif copying:
                        result,version=self.copy.publish(db,row['workspace'],payload,prepared,current['id'])
                    elif texting:
                        result,version=self.text.publish(db,row['workspace'],payload,prepared,current['id'])
                    elif profiling:
                        result, version = self.profiles.publish(db, row['workspace'], payload, prepared, current['id'])
                    elif imaging:
                        result, version = self.images.publish(db, row['workspace'], payload, prepared)
                    elif tagging:
                        result, version = self.tagging.publish(db, row['workspace'], payload, prepared)
                    elif forecast:
                        result, version = self.forecast.publish(db, row['workspace'], payload, prepared)
                    elif native:
                        connection, observed_refs = self.connections.publish(db, row['workspace'], job['operation_id'], payload, observation)
                        if job['operation_id'] == 'testConnection':
                            result = dict(connection=connection)
                            self.service.contracts.definition('auxiliary.schemas.json', 'testConnectionResult', result)
                            receipt = self.store.put(db, row['workspace'], 'connection_receipt', result)
                            version = receipt['version']
                        else:
                            definition_refs = current['input_versions']
                            current['input_versions'] = [*observed_refs, *definition_refs]
                            result, version = self.service.save_result(db, row['actor'], row['workspace'], current, payload, prepared)
                            db.execute('UPDATE connections SET last_dataset=? WHERE id=?', (version['id'], connection['id']))
                    else:
                        result, version = self.service.save_result(db, row['actor'], row['workspace'], current, payload, prepared)
                    current['output_version'] = version
                    self.finish(db, current, 'succeeded', result=result)
        except LostLease:
            pass
        except Exception as error:
            with self.store.transaction() as db:
                try:
                    _, current = self.owned(db, job, epoch)
                except LostLease:
                    return True
                except Failure:
                    _, current = self.store.job(db, job['workspace_id'], job['id'])
                failure = error if isinstance(error, Failure) else Failure(500, '内部处理失败，输入和原任务已保留。', 'internal_error')
                if winning_back and isinstance(prepared,dict) and 'receipt' in prepared:
                    try:self.winback.record_attempt(db,row['actor'],row['workspace'],current,payload,prepared)
                    except Failure:pass
                if repurchasing and isinstance(prepared,dict) and 'receipt' in prepared:
                    try:self.repurchase.record_attempt(db,row['actor'],row['workspace'],current,payload,prepared)
                    except Failure:pass
                if harvesting and isinstance(prepared,dict) and 'receipt' in prepared:
                    try:self.harvest.record_attempt(db,row['actor'],row['workspace'],current,payload,prepared)
                    except Failure:pass
                if expanding:self.lookalike.state(db,row['workspace'],job['id'],'cancelled' if current['cancel_requested'] else 'failed')
                if seeding:self.seeds.state(db,row['workspace'],job['id'],'cancelled' if current['cancel_requested'] else 'failed')
                if copying:self.copy.state(db,row['workspace'],job['id'],'cancelled' if current['cancel_requested'] else 'failed')
                if texting and isinstance(prepared,dict) and isinstance(prepared.get('raw'),str):
                    try:self.text.record_attempt(db,row['workspace'],job['id'],payload,prepared,'cancelled' if current['cancel_requested'] else 'failed')
                    except Failure:pass
                if native and not current['cancel_requested']:
                    try:
                        self.store.authorize(db, row['actor'], row['workspace'])
                        self.connections.failed(db, row['workspace'], job['operation_id'], payload)
                    except Failure:
                        pass
                self.finish(db, current, 'cancelled' if current['cancel_requested'] else 'failed',
                            issues=[] if current['cancel_requested'] else [problem(failure)])
        return True

    def finish(self, db, job, state, result=None, issues=()):
        job.update(state=state, finished_at=now(), revision=job['revision'] + 1, problems=list(issues))
        db.execute('UPDATE jobs SET body=?,result=?,lease=0 WHERE id=?',
                   (encode(job), encode(result) if result is not None else None, job['id']))
        row = db.execute('SELECT actor FROM jobs WHERE id=?', (job['id'],)).fetchone()
        self.store.audit(db, row['actor'], job['workspace_id'], 'worker.' + state, job['id'])
        if job['operation_id']=='detectSupplyChainRisks':self.risk_plans.finished(db,job,state)
        if job['operation_id'] == 'generateReport':self.reports.finished(db,job,state)
        if job['operation_id'] == 'collectCompetitorData':self.competitors.finished(db,job,state)
        if job['operation_id'] == 'refreshProfiles':
            self.profiles.finished(db, job, state)

    def run(self, stopped):
        from .market_routes import start_market_scheduler
        start_market_scheduler(self.store, stopped)
        while not stopped.is_set():
            try:
                worked=self.run_once()
            except sqlite3.OperationalError as error:
                # Another API/worker writer can outlast SQLite's busy timeout.
                # Transactions roll back and claimed jobs retain lease/epoch fencing.
                # Retry only actual lock codes; schema, I/O and corruption errors
                # must remain visible instead of becoming an endless retry loop.
                if getattr(error,'sqlite_errorcode',0)&255 not in [sqlite3.SQLITE_BUSY,sqlite3.SQLITE_LOCKED]:raise
                worked=False
            if not worked:
                stopped.wait(0.3)
