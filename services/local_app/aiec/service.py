import json

from .store import Failure, digest, encode, now, uid


def require_analytics(purpose):
    if purpose != 'analytics':
        raise Failure(403, '本地测试数据仅允许analytics试算用途。', 'forbidden')


class Service:
    def __init__(self, store, contracts):
        self.store, self.contracts = store, contracts

    def provenance(self, db, workspace, refs=(), rule=None):
        row = db.execute("SELECT body FROM objects WHERE workspace=? AND kind='authority'", (workspace,)).fetchone()
        authority = json.loads(row['body'])['version']
        inputs = []
        for ref in refs:
            metadata = db.execute('SELECT body FROM source_observations WHERE id=?', (ref['id'],)).fetchone()
            observation = json.loads(metadata['body']) if metadata else dict(evidence_type='fixture', external=None,
                observed_at=now(), retention='approved_persistent', policy_ref=authority)
            inputs.append(dict(id=ref['id'], version=ref, origin=self.store.origin(db, workspace, ref['id']), **observation))
        return dict(inputs=inputs, as_of=now(), rule_version=rule, model_version=None,
                    gaps=['仅本地测试资料；开发店API样品不代表真实成交，unverified_upload仍为未核验文件。'])

    def availability(self, db=None, workspace=None, snapshot=None):
        classifications = []
        if snapshot is not None:
            for source in snapshot['provenance']['inputs']:
                current = self.store.origin(db, workspace, source['version']['id'])
                classifications.append(dict(source_version=source['version'], stored_origin=source['origin'],
                                             current_origin=current, corrected=current != source['origin']))
        return dict(purpose='analytics', state='evaluation_only', checked_at=now(), policy_versions=[],
                    explanation='用户授权的本地测试资料，仅供分析试算；来源以current_source_origins为准，历史快照标记保留原样。',
                    current_source_origins=classifications)

    def artifact(self, db, workspace, content, media_type, sources=(), origin='first_party'):
        return self.store.put(db, workspace, 'artifact', dict(media_type=media_type,
            byte_length=len(content), download_state='ready', expires_at=None,
            source_versions=list(sources)), content, origin=origin)

    def policy(self, db, actor, workspace, payload):
        from .policies import Policies
        return Policies(self.store,self.contracts).create(db,actor,workspace,payload)

    def policy_ref(self, db, workspace, ref, kind):
        value, _ = self.store.object(db, workspace, ref['id'], 'policy', ref)
        if value['definition']['kind'] != kind:
            raise Failure(422, '规则版本类型不匹配。')
        return value

    def standardization_references(self,db,workspace,policy,source,sources=None):
        from .standardization_sources import load,target_mapping
        primary=sources or [source]
        references={}
        expected_mapping=self.policy_ref(db,workspace,source['snapshot']['mapping_version'],'field_mapping')['definition']
        refs=list({encode(item['reference_snapshot']):item['reference_snapshot'] for item in policy['definition']['imputations'] if item['method']=='median'}.values())
        values=load(self.store,db,workspace,refs,[v['version'] for v in primary])
        loaded={encode(ref):value for ref,value in zip(refs,values)}
        for item in policy['definition']['imputations']:
            if item['method']!='median':continue
            ref=item['reference_snapshot'];value=loaded[encode(ref)]
            if value['snapshot']['state']=='quarantined':raise Failure(403,'隔离参考快照不能用于中位数填补。','policy_unconfirmed')
            mapping=self.policy_ref(db,workspace,value['snapshot']['mapping_version'],'field_mapping')['definition']
            if target_mapping(mapping)!=target_mapping(expected_mapping):raise Failure(422,'参考快照须与来源声明相同目标字段定义和唯一键；不能猜测字段或单位含义。')
            field=next((f for f in value['snapshot']['fields'] if f['id']==item['field_id']),None)
            if not field or field['type']!='decimal':raise Failure(422,'参考快照须先标准化为同一十进制字段。')
            references[ref['id']]=value
        return references

    def standardization_inputs(self,db,workspace,policy,versions):
        from .standardization_sources import load,validate,target_mapping
        sources=load(self.store,db,workspace,versions);validate(sources)
        mappings=[self.policy_ref(db,workspace,s['snapshot']['mapping_version'],'field_mapping')['definition'] for s in sources]
        if any(target_mapping(m)!=target_mapping(mappings[0]) for m in mappings[1:]):raise Failure(422,'多个来源须声明相同目标字段定义和唯一键；相同字段名不代表含义一致。')
        references=self.standardization_references(db,workspace,policy,sources[0],sources)
        return sources,references

    def standardization_options(self,db,workspace,identifier):
        from .standardization_sources import validate,target_mapping
        value,_=self.store.object(db,workspace,identifier,'dataset');anchor=value['snapshot']
        if anchor['state']=='quarantined':return [],value['version']
        validate([value])
        mappings={}
        def definition(ref):
            key=encode(ref)
            if key not in mappings:mappings[key]=self.policy_ref(db,workspace,ref,'field_mapping')['definition']
            return mappings[key]
        expected=target_mapping(definition(anchor['mapping_version']));items=[]
        for row in db.execute("SELECT id,json_extract(body,'$.snapshot') AS snapshot,length(CAST(body AS BLOB)) AS bytes FROM objects WHERE workspace=? AND kind='dataset' AND id<>? ORDER BY created DESC,id DESC",(workspace,identifier)):
            snapshot=json.loads(row['snapshot'])
            if snapshot['state']=='quarantined' or any(snapshot[k]!=anchor[k] for k in ['kind','base_kind','fields']):continue
            if target_mapping(definition(snapshot['mapping_version']))!=expected:continue
            items.append(dict(version=snapshot['version'],name=snapshot['name'],kind=snapshot['kind'],state=snapshot['state'],accepted_count=snapshot['accepted_count'],input_bytes=row['bytes']))
        return items,value['version']

    def prepare_job(self, db, workspace, operation, payload, active=True,actor=None):
        if operation=='prepareReplyDelivery':
            from .reply_delivery import ReplyDeliveries
            if actor is None:raise Failure(403,'需当前多模态准备身份。','forbidden')
            return ReplyDeliveries(self.store,self.contracts).prepare(db,actor,workspace,payload,current=active)['refs']
        if operation=='generateReply':
            from .reply_generation import ReplyGeneration
            if actor is None:raise Failure(403,'生成处理身份未核验。','forbidden')
            return ReplyGeneration(self.store,self.contracts).prepare(db,actor,workspace,payload)['refs']
        if operation in ['detectEmotion','trackEmotionChange']:
            from .emotions import Emotions
            from .emotion_trajectories import EmotionTrajectories
            if actor is None:raise Failure(403,'情绪处理身份未核验。','forbidden')
            lib=Emotions(self.store,self.contracts) if operation=='detectEmotion' else EmotionTrajectories(self.store,self.contracts)
            return lib.prepare(db,actor,workspace,payload)['refs']
        if operation=='compareAttribution':
            from .attribution import Attribution
            if actor is None:raise Failure(403,'归因身份未核验。','forbidden')
            return Attribution(self.store,self.contracts).prepare(db,actor,workspace,payload,current=active)['refs']
        if operation=='decideHandoffTiming':
            from .handoff_timings import HandoffTimings
            if actor is None:raise Failure(403,'需当前时机判断身份。','forbidden')
            return HandoffTimings(self.store,self.contracts).prepare(db,actor,workspace,payload,current=active)['refs']
        if operation=='detectPurchaseIntent':
            from .purchase_intents import PurchaseIntents
            if actor is None:raise Failure(403,'需当前购买跟进身份。','forbidden')
            return PurchaseIntents(self.store,self.contracts).prepare(db,actor,workspace,payload,current=active)['refs']
        if operation=='detectComplexIssue':
            from .complex_issues import ComplexIssues
            if actor is None:raise Failure(403,'复杂问题身份未核验。','forbidden')
            return ComplexIssues(self.store,self.contracts).prepare(db,actor,workspace,payload)['refs']
        if operation=='resolveConversationMeaning':
            from .meanings import Meanings
            if actor is None:raise Failure(403,'语义分析身份未核验。','forbidden')
            return Meanings(self.store,self.contracts).prepare(db,actor,workspace,payload)['refs']
        if operation=='classifyIntent':
            from .intent_classifications import IntentClassifications
            if actor is None:raise Failure(403,'意图分析身份未核验。','forbidden')
            return IntentClassifications(self.store,self.contracts).prepare(db,actor,workspace,payload)['refs']
        if operation=='extractEntities':
            from .entity_extractions import EntityExtractions
            if actor is None:raise Failure(403,'实体分析身份未核验。','forbidden')
            return EntityExtractions(self.store,self.contracts).prepare(db,actor,workspace,payload)['refs']
        if operation=='planWinback':
            from .winback import Winback
            if actor is None:raise Failure(403,'需当前会员召回研究身份。','forbidden')
            return Winback(self.store,self.contracts).prepare(db,actor,workspace,payload,current=active,runtime=active)['refs']
        if operation=='planRepurchase':
            from .repurchase import Repurchase
            if actor is None:raise Failure(403,'需当前会员复购研究身份。','forbidden')
            return Repurchase(self.store,self.contracts).prepare(db,actor,workspace,payload,current=active,runtime=active)['refs']
        if operation=='planHarvest':
            from .harvest import Harvest
            if actor is None:raise Failure(403,'需当前效果研究身份。','forbidden')
            return Harvest(self.store,self.contracts).prepare(db,actor,workspace,payload,current=active,runtime=active)['refs']
        if operation=='planLaunch':
            from .launch import Launch
            if actor is None:raise Failure(403,'需当前新品研究身份。','forbidden')
            return Launch(self.store,self.contracts).prepare(db,actor,workspace,payload,current=active,runtime=active)['refs']
        if operation=='reverseMarketingStrategy':
            from .marketing import Marketing
            if actor is None:raise Failure(403,'需当前营销研究身份。','forbidden')
            return Marketing(self.store,self.contracts).prepare(db,actor,workspace,payload,current=active,runtime=active)['refs']
        if operation=='suggestDifferentiation':
            from .differentiation import Differentiation
            if actor is None:raise Failure(403,'需当前差异化研究身份。','forbidden')
            return Differentiation(self.store,self.contracts).prepare(db,actor,workspace,payload,current=active,runtime=active)['refs']
        if operation=='analyzeCompetitorReviews':
            from .reviews import Reviews
            if actor is None:raise Failure(403,'评论分析身份未核验。','forbidden')
            return Reviews(self.store,self.contracts).prepare(db,actor,workspace,payload)['refs']
        if operation=='evaluateRecommendationUpdate':
            from .recommendation_updates import RecommendationUpdates
            if actor is None:raise Failure(403,'需当前推荐评估身份。','forbidden')
            return RecommendationUpdates(self.store,self.contracts).prepare(db,actor,workspace,payload,current=active)['refs']
        if operation=='recommendProducts':
            from .content_recommendations import ContentRecommendations
            if actor is None:raise Failure(403,'推荐身份未核验。','forbidden')
            return ContentRecommendations(self.store,self.contracts).prepare(db,actor,workspace,payload)['refs']
        if operation=='scoreProductPotential':
            from .product_potential import ProductPotential
            if actor is None:raise Failure(403,'评分身份未核验。','forbidden')
            return ProductPotential(self.store,self.contracts).prepare(db,actor,workspace,payload)['refs']
        if operation=='analyzeSupplyDemand':
            from .supply_demand import SupplyDemand
            if actor is None:raise Failure(403,'供需处理身份未核验。','forbidden')
            return SupplyDemand(self.store,self.contracts).prepare(db,actor,workspace,payload)['refs']
        if operation == 'detectSupplyChainRisks':
            from .supply_risks import SupplyRisks
            if actor is None:raise Failure(403,'风险监控身份未核验。','forbidden')
            return getattr(self,'supply_risks',SupplyRisks(self.store,self.contracts)).prepare(db,actor,workspace,payload)['refs']
        if operation == 'exportReport':
            from .report_exports import ReportExports
            if actor is None:raise Failure(403,'导出身份尚未核验。','forbidden')
            return ReportExports(self.store,self.contracts).prepare(db,actor,workspace,payload,runtime=False)['refs']
        if operation == 'generateReport':
            from .reports import Reports
            if actor is None:raise Failure(403,'报告身份未核验。','forbidden')
            Reports(self.store,self.contracts).prepare(db,actor,workspace,payload)
            return []
        if operation == 'collectCompetitorData':
            from .competitor_collections import CompetitorCollections
            if actor is None:raise Failure(403,'采集处理身份未核验。','forbidden')
            return CompetitorCollections(self.store,self.contracts).prepare(db,actor,workspace,payload)['refs']
        if operation == 'prepareAudiencePackage':
            from .packages import Packages
            if actor is None:raise Failure(403,'定向包处理身份未核验。','forbidden')
            return Packages(self.store,self.contracts).prepare(db,actor,workspace,payload)['refs']
        if operation == 'evaluateScenario':
            from .scenarios import Scenarios
            if actor is None:raise Failure(403, '场景处理身份未核验。', 'forbidden')
            return Scenarios(self.store,self.contracts).prepare(db,actor,workspace,payload,runtime=False)['refs']
        if operation == 'expandLookalike':
            from .lookalike import Lookalike
            if actor is None:raise Failure(403,'相似扩展身份未核验。','forbidden')
            return Lookalike(self.store,self.contracts).prepare(db,actor,workspace,payload)['refs']
        if operation == 'importSeeds':
            from .seeds import Seeds
            if actor is None:
                raise Failure(403, '种子导入身份尚未核验。', 'forbidden')
            return Seeds(self.store, self.contracts).prepare(db, actor, workspace, payload)['refs']
        if operation=='mineConcepts':
            from .concepts import Concepts
            if actor is None:raise Failure(403,'概念计算身份尚未核验。','forbidden')
            return Concepts(self.store,self.contracts).prepare(db,actor,workspace,payload)['refs']
        if operation=='allocateBudget':
            from .budget import Budget
            if actor is None:raise Failure(403,'预算计算身份尚未核验。','forbidden')
            return Budget(self.store,self.contracts).prepare(db,actor,workspace,payload)['refs']
        if operation=='composeCreative':
            from .creatives import Creatives
            return Creatives(self.store,self.contracts).prepare(db,workspace,payload,verify_fonts=False)['refs']
        if operation=='generateCopy':
            from .copy_generation import CopyGeneration
            copies=CopyGeneration(self.store,self.contracts);copies.prepare(db,workspace,payload);return copies.refs(payload)
        if operation=='extractSellingPoints':
            from .selling_points import SellingPoints
            value=SellingPoints(self.store,self.contracts).prepare(db,workspace,payload)
            return [payload['product_version'],payload['model_version'],value['artifact']['version']]
        if operation == 'removeImageBackground':
            from .images import Images
            return Images(self.store, self.contracts).prepare(db, workspace, payload)
        if operation == 'refreshProfiles':
            from .profiles import Profiles
            return Profiles(self.store, self.contracts).prepare(db, workspace, payload,actor)
        if operation == 'calculateTags':
            from .tagging import Tagging
            return Tagging(self.store, self.contracts).prepare(db, workspace, payload)
        if operation == 'forecastTrends':
            from .forecast import Forecast
            return Forecast(self.store, self.contracts).prepare(db, workspace, payload, active)
        if operation == 'testConnection' or operation == 'registerDataset' and payload['source']['mode'] == 'connection':
            from .connections import Connections
            if operation != 'testConnection':
                require_analytics(payload['purpose'])
            return Connections(self.store, self.contracts).prepare(db, workspace, operation, payload, active)
        require_analytics(payload['purpose'])
        if operation == 'registerDataset':
            if payload['source']['mode'] != 'artifact':
                raise Failure(422, '该资料请使用固定CSV文件；指定店铺商品以外的外部读取尚未接入。')
            ref = payload['source']['artifact_version']
            self.store.object(db, workspace, ref['id'], 'artifact', ref)
            mapping=self.policy_ref(db, workspace, payload['mapping_version'], 'field_mapping')
            if mapping['definition']['dataset_kind']!=payload['dataset_kind']:
                raise Failure(422, '资料类型与字段映射不一致；请使用对应类型的映射版本。')
            return [ref, payload['mapping_version']]
        if payload['calculation_mode'] != 'evaluation':
            raise Failure(403, '本机仅获准evaluation试算；启用规则不能替代business来源与用途核验。', 'policy_unconfirmed')
        policy=self.policy_ref(db, workspace, payload['rule_version'], 'standardization')
        _,references=self.standardization_inputs(db,workspace,policy,payload['source_versions'])
        return payload['source_versions'] + [v['version'] for v in references.values() if v['version'] not in payload['source_versions']] + [payload['rule_version']]

    def cancel(self, db, workspace, identifier, payload):
        _, job = self.store.job(db, workspace, identifier)
        if job['revision'] != payload['expected_revision']:
            raise Failure(409, '任务修订已改变，请刷新后重试。', 'version_conflict')
        terminal = job['state'] not in ['queued', 'running']
        if not terminal:
            job['cancel_requested'] = True
            job['revision'] += 1
            if job['state'] == 'queued':
                job.update(state='cancelled', finished_at=now())
            db.execute('UPDATE jobs SET body=? WHERE id=?', (encode(job), identifier))
            if job['state']=='cancelled' and job['operation_id']=='detectSupplyChainRisks':
                from .risk_plans import RiskPlans
                from .supply_risks import SupplyRisks
                RiskPlans(getattr(self,'supply_risks',SupplyRisks(self.store,self.contracts))).finished(db,job,'cancelled')
            if job['state'] == 'cancelled' and job['operation_id'] == 'generateReport':
                from .reports import Reports
                Reports(self.store,self.contracts).finished(db,job,'cancelled')
            if job['state'] == 'cancelled' and job['operation_id'] == 'collectCompetitorData':
                from .competitor_collections import CompetitorCollections
                CompetitorCollections(self.store,self.contracts).finished(db,job,'cancelled')
            if job['state'] == 'cancelled' and job['operation_id'] == 'refreshProfiles':
                from .profiles import Profiles
                Profiles(self.store, self.contracts).finished(db, job, 'cancelled')
        return dict(job_id=identifier, workspace_id=workspace,
                    request_state='already_terminal' if terminal else 'requested',
                    observed_state=job['state'], revision=job['revision'])

    def retry(self, db, actor, workspace, identifier, payload):
        row, job = self.store.job(db, workspace, identifier)
        if job['revision'] != payload['expected_revision']:
            raise Failure(409, '任务修订已改变。', 'version_conflict')
        if job['state'] not in ['failed', 'cancelled']:
            raise Failure(409, '只能重试失败或已取消的内部任务。', 'version_conflict')
        original = json.loads(row['input'])
        if job['operation_id']=='detectSupplyChainRisks':
            from .risk_plans import RiskPlans
            from .supply_risks import SupplyRisks
            return RiskPlans(getattr(self,'supply_risks',SupplyRisks(self.store,self.contracts))).retry(db,actor,workspace,job,original)
        if job['operation_id'] == 'generateReport':
            from .reports import Reports
            return Reports(self.store,self.contracts).retry(db,actor,workspace,job,original)
        if job['operation_id'] == 'collectCompetitorData':
            from .competitor_collections import CompetitorCollections
            return CompetitorCollections(self.store,self.contracts).retry(db,actor,workspace,job,original)
        if job['operation_id'] == 'refreshProfiles':
            from .profiles import Profiles
            return Profiles(self.store, self.contracts).retry(db, actor, workspace, job, original)
        if job['operation_id'] == 'testConnection' or job['operation_id'] == 'registerDataset' and original['source']['mode'] == 'connection':
            from .connections import Connections
            original = Connections(self.store, self.contracts).retry_payload(db, workspace, job, original)
        refs = self.prepare_job(db, workspace, job['operation_id'], original,actor=actor)
        if job['operation_id']=='prepareReplyDelivery':
            from .reply_delivery import ReplyDeliveries
            lib=ReplyDeliveries(self.store,self.contracts);lib.guard(db,actor,workspace,True)
            if refs!=job['input_versions']:raise Failure(409,'原多模态固定输入不同。','version_conflict')
            if db.execute("SELECT count(*) FROM jobs WHERE workspace=? AND json_extract(body,'$.operation_id')='prepareReplyDelivery' AND json_extract(body,'$.state') IN ('queued','running')",(workspace,)).fetchone()[0]>=5:raise Failure(409,'多模态准备任务容量已满。','version_conflict')
        if job['operation_id']=='generateReply':
            from .reply_generation import ReplyGeneration
            lib=ReplyGeneration(self.store,self.contracts);lib.guard(db,actor,workspace,True)
            if refs!=job['input_versions']:raise Failure(409,'生成原固定输入不同。','version_conflict')
            if db.execute("SELECT count(*) FROM jobs WHERE workspace=? AND json_extract(body,'$.operation_id')='generateReply' AND json_extract(body,'$.state') IN ('queued','running')",(workspace,)).fetchone()[0]>=5:raise Failure(409,'生成任务容量已满。','version_conflict')
        if job['operation_id'] in ['detectEmotion','trackEmotionChange']:
            from .emotions import Emotions
            from .emotion_trajectories import EmotionTrajectories
            lib=Emotions(self.store,self.contracts) if job['operation_id']=='detectEmotion' else EmotionTrajectories(self.store,self.contracts);lib.guard(db,actor,workspace,True)
            if refs!=job['input_versions']:raise Failure(409,'情绪原固定输入不同。','version_conflict')
            lib.capacity(db,workspace)
        if job['operation_id']=='compareAttribution':
            from .attribution import Attribution
            lib=Attribution(self.store,self.contracts);lib.guard(db,actor,workspace,True)
            if refs!=job['input_versions']:raise Failure(409,'归因原输入不同。','version_conflict')
            lib.capacity(db,workspace)
        if job['operation_id']=='decideHandoffTiming':
            from .handoff_timings import HandoffTimings
            lib=HandoffTimings(self.store,self.contracts);lib.guard(db,actor,workspace,True)
            if refs!=job['input_versions']:raise Failure(409,'时机原输入不同。','version_conflict')
            lib.capacity(db,workspace)
        if job['operation_id']=='detectPurchaseIntent':
            from .purchase_intents import PurchaseIntents
            lib=PurchaseIntents(self.store,self.contracts);lib.guard(db,actor,workspace,True)
            if refs!=job['input_versions']:raise Failure(409,'购买跟进原输入不同。','version_conflict')
            lib.capacity(db,workspace)
        if job['operation_id']=='detectComplexIssue':
            from .complex_issues import ComplexIssues
            lib=ComplexIssues(self.store,self.contracts);lib.guard(db,actor,workspace,True)
            if refs!=job['input_versions']:raise Failure(409,'复杂问题原输入不同。','version_conflict')
            lib.capacity(db,workspace)
        if job['operation_id']=='resolveConversationMeaning':
            from .meanings import Meanings
            lib=Meanings(self.store,self.contracts);lib.guard(db,actor,workspace,True)
            if refs!=job['input_versions']:raise Failure(409,'语义原固定输入不同。','version_conflict')
            lib.capacity(db,workspace)
        if job['operation_id']=='classifyIntent':
            from .intent_classifications import IntentClassifications
            lib=IntentClassifications(self.store,self.contracts);lib.guard(db,actor,workspace,True)
            if refs!=job['input_versions']:raise Failure(409,'意图原固定输入不同。','version_conflict')
            lib.capacity(db,workspace)
        if job['operation_id']=='extractEntities':
            from .entity_extractions import EntityExtractions
            lib=EntityExtractions(self.store,self.contracts);lib.guard(db,actor,workspace,True)
            if refs!=job['input_versions']:raise Failure(409,'实体原固定输入不同。','version_conflict')
            lib.capacity(db,workspace)
        if job['operation_id']=='planWinback':
            from .winback import Winback
            lib=Winback(self.store,self.contracts);lib.guard(db,actor,workspace,True)
            if refs!=job['input_versions']:raise Failure(409,'召回原固定输入不同。','version_conflict')
            lib.capacity(db,workspace)
        if job['operation_id']=='planRepurchase':
            from .repurchase import Repurchase
            lib=Repurchase(self.store,self.contracts);lib.guard(db,actor,workspace,True)
            if refs!=job['input_versions']:raise Failure(409,'复购原固定输入不同。','version_conflict')
            lib.capacity(db,workspace)
        if job['operation_id']=='planHarvest':
            from .harvest import Harvest
            lib=Harvest(self.store,self.contracts);lib.guard(db,actor,workspace,True)
            if refs!=job['input_versions']:raise Failure(409,'效果原固定输入不同。','version_conflict')
            lib.capacity(db,workspace)
        if job['operation_id']=='planLaunch':
            from .launch import Launch
            lib=Launch(self.store,self.contracts);lib.guard(db,actor,workspace,True)
            if refs!=job['input_versions']:raise Failure(409,'新品原固定输入不同。','version_conflict')
            lib.capacity(db,workspace)
        if job['operation_id']=='reverseMarketingStrategy':
            from .marketing import Marketing
            lib=Marketing(self.store,self.contracts);lib.guard(db,actor,workspace,True)
            if refs!=job['input_versions']:raise Failure(409,'营销原固定输入不同。','version_conflict')
            lib.capacity(db,workspace)
        if job['operation_id']=='suggestDifferentiation':
            from .differentiation import Differentiation
            lib=Differentiation(self.store,self.contracts);lib.guard(db,actor,workspace,True)
            if refs!=job['input_versions']:raise Failure(409,'差异化原固定输入不同。','version_conflict')
            lib.capacity(db,workspace)
        if job['operation_id']=='analyzeCompetitorReviews':
            from .reviews import Reviews
            lib=Reviews(self.store,self.contracts);lib.access.guard(db,actor,workspace,'policy.prepare')
            if refs!=job['input_versions']:raise Failure(409,'评论原固定输入不同。','version_conflict')
            lib.capacity(db,workspace)
        if job['operation_id']=='evaluateRecommendationUpdate':
            from .recommendation_updates import RecommendationUpdates
            lib=RecommendationUpdates(self.store,self.contracts);lib.guard(db,actor,workspace,True)
            if refs!=job['input_versions']:raise Failure(409,'推荐评估原固定版本不同。','version_conflict')
            lib.capacity(db,workspace)
        if job['operation_id']=='recommendProducts':
            from .content_recommendations import ContentRecommendations
            lib=ContentRecommendations(self.store,self.contracts);lib.access.guard(db,actor,workspace,'policy.prepare')
            if refs!=job['input_versions']:raise Failure(409,'推荐原固定输入不同。','version_conflict')
            lib.capacity(db,workspace)
        if job['operation_id']=='scoreProductPotential':
            from .product_potential import ProductPotential
            if refs!=job['input_versions']:raise Failure(409,'评分原固定输入不同。','version_conflict')
            ProductPotential(self.store,self.contracts).capacity(db,workspace)
        if job['operation_id']=='analyzeSupplyDemand':
            from .supply_demand import SupplyDemand
            if refs!=job['input_versions']:raise Failure(409,'供需原固定输入已变化，未自动换据重试。','version_conflict')
            SupplyDemand(self.store,self.contracts).capacity(db,workspace)
        if job['operation_id'] in ['importSeeds','expandLookalike','evaluateScenario','prepareAudiencePackage','exportReport'] and refs != job['input_versions']:
            raise Failure(409, '种子解析实现或依据已改变，请核对后另行提交，未自动迁移重试。', 'version_conflict')
        return self.store.new_job(db, actor, workspace, job['operation_id'], original, refs, identifier)

    def save_result(self, db, actor, workspace, job, payload, prepared):
        sources = job['input_versions']
        quality = self.artifact(db, workspace, encode(dict(input_count=prepared['input_count'],
            output_count=len(prepared['records']), rejected_count=prepared['rejected_count'],
            merged_count=prepared['merged_count'], rows=prepared['changes'],upstream_partial=bool(prepared.get('upstream_partial')),source_snapshots=prepared.get('source_snapshots',[]))).encode(), 'application/json', sources)
        raw = job['operation_id'] == 'registerDataset'
        base_kind=payload['dataset_kind'] if raw else prepared['source']['snapshot']['base_kind']
        mapping = payload['mapping_version'] if raw else prepared['source']['snapshot']['mapping_version']
        known_count = lambda n: dict(state='known', value=n)
        source_count=len(payload.get('source_versions',[]))
        if raw:result_name=payload['name']
        else:result_name=prepared['source']['snapshot']['name'][:170 if source_count>1 else 190]+(f' + {source_count-1}份' if source_count>1 else '')+' / 标准化'
        snapshot = dict(workspace_id=workspace, name=result_name,
            kind=base_kind if raw else 'standardized', base_kind=base_kind, state='partial' if prepared['rejected_count'] or prepared.get('upstream_partial') else 'ready',
            mapping_version=mapping, fields=prepared['fields'], input_count=known_count(prepared['input_count']),
            accepted_count=known_count(len(prepared['records'])), rejected_count=known_count(prepared['rejected_count']),
            quality_artifact=quality, input_versions=sources,
            provenance=self.provenance(db, workspace, sources, None if raw else payload['rule_version']),
            created_for='analytics', evaluation_only=True)
        dataset_inputs=[ref for ref in sources if db.execute("SELECT 1 FROM objects WHERE id=? AND workspace=? AND kind='dataset'",(ref['id'],workspace)).fetchone()]
        origins={self.store.origin(db,workspace,ref['id']) for ref in dataset_inputs} if not raw else {self.store.origin(db,workspace,sources[0]['id'])}
        origin=next(iter(origins)) if len(origins)==1 else 'unverified_upload'
        wrapper = self.store.put(db, workspace, 'dataset', dict(snapshot=snapshot, records=prepared['records']),origin=origin)
        observation = db.execute('SELECT body FROM source_observations WHERE id=?', (sources[0]['id'],)).fetchone() if raw or len(dataset_inputs)==1 else None
        if observation:
            db.execute('INSERT INTO source_observations VALUES(?,?)', (wrapper['version']['id'], observation['body']))
        snapshot['version'] = wrapper['version']
        wrapper['snapshot'] = snapshot
        self.contracts.definition('resources.schema.json', 'DatasetSnapshot', snapshot)
        for record in prepared['records']:
            self.contracts.definition('resources.schema.json', 'DatasetRecord', record)
        db.execute('UPDATE objects SET body=? WHERE id=?', (encode(wrapper), wrapper['version']['id']))
        if raw:
            result = dict(snapshot=snapshot)
        else:
            result = dict(dataset_version=wrapper['version'], input_count=prepared['input_count'],
                output_count=len(prepared['records']), rejected_count=prepared['rejected_count'],
                changes_artifact=quality, provenance=snapshot['provenance'])
            result = dict(requirement_id='REQ-002', operation_id='standardizeDataset', data=result)
        self.contracts.definition('resources.schemas.json' if raw else 'marketing.schemas.json',
                                  job['operation_id'] + 'Result', result)
        return result, wrapper['version']
