"""Versioned original052 fixed-feature comparison; no encoder invocation or release."""
import json
from pathlib import Path

from .access import PolicyAccess
from .content_recommendations import ContentRecommendations
from .content_features import validate,rank
from .recommendation_update_spec import observations,WARNING
from .report_time import window,stamp
from .store import Failure,digest,encode,now


def signature():return dict(method='fixed_original_recommendation_operator_evaluation_v1',source_sha256={name:digest(Path(__file__).with_name(name).read_bytes()) for name in ['recommendation_updates.py','recommendation_update_spec.py']},new_model_inference=False,model_optimization=False,training=False,automatic_activation=False)
def unique_refs(values):return list({encode(v):v for v in values}.values())


class RecommendationUpdates:
    def __init__(self,store,contracts):
        self.store,self.contracts=store,contracts;self.content=ContentRecommendations(store,contracts);self.access=PolicyAccess(store);self.service=self.content.service
    def initialize(self):
        with self.store.connection() as db:db.execute('CREATE TABLE IF NOT EXISTS recommendation_update_heads(workspace TEXT,kind TEXT,id TEXT,ref TEXT NOT NULL,PRIMARY KEY(workspace,kind,id))')
    def guard(self,db,actor,w,write=False):return self.access.guard(db,actor,w,'policy.prepare' if write else 'policy.read')
    def head(self,db,w,kind,identifier):
        r=db.execute('SELECT ref FROM recommendation_update_heads WHERE workspace=? AND kind=? AND id=?',(w,kind,identifier)).fetchone();return json.loads(r[0]) if r else None
    def set_head(self,db,w,kind,identifier,ref):db.execute('INSERT OR REPLACE INTO recommendation_update_heads VALUES(?,?,?,?)',(w,kind,identifier,encode(ref)))
    def raw(self,db,actor,w,ref,kind):
        self.guard(db,actor,w);self.contracts.definition('common.schema.json','VersionRef',ref);v,raw=self.store.object(db,w,ref['id'],kind,ref)
        if digest(raw if raw is not None else {k:x for k,x in v.items() if k!='version'})!=ref['sha256']:raise Failure(409,'推荐评估固定记录与摘要不同。','version_conflict')
        if self.store.origin(db,w,ref['id'])!='first_party':raise Failure(403,'推荐评估记录或附件来源已撤回。','policy_unconfirmed')
        if raw is not None and (v.get('byte_length')!=len(raw) or v.get('download_state')!='ready' or v.get('expires_at') and stamp(v['expires_at'])<=stamp(now())):raise Failure(403,'推荐评估附件的完整字节或当前可用性未核验。','policy_unconfirmed')
        return v,raw
    def baseline(self,db,actor,w,ref):
        self.guard(db,actor,w);self.contracts.definition('common.schema.json','VersionRef',ref);value=self.content.read(db,actor,w,ref['id'])
        if value['version']!=ref:raise Failure(409,'原051结果固定版本不同。','version_conflict')
        p=value['payload'];ctx=self.content.prepare(db,actor,w,p,False,False);artifact,raw=self.store.object(db,w,value['artifact']['version']['id'],'artifact',value['artifact']['version']);self.content.basis.lineage(db,actor,w,[artifact['version']])
        if artifact!=value['artifact'] or raw is None or len(raw)!=artifact['byte_length'] or not 0<len(raw)<=8*1024*1024 or digest(raw)!=artifact['version']['sha256']:raise Failure(409,'原051完整特征账本缺失、超限或摘要不同。','version_conflict')
        try:ledger=json.loads(raw)
        except (ValueError,UnicodeError):raise Failure(409,'原051特征账本不是有效JSON。','version_conflict') from None
        if not isinstance(ledger,dict) or set(ledger)!={'input','preference_parts','features','analysis','source_versions'} or ledger['input']!=p or ledger['preference_parts']!=ctx['preference_parts'] or ledger['source_versions']!=ctx['refs'] or ledger['analysis']!=value['analysis']:raise Failure(409,'原051特征账本与固定输入/结果不同。','version_conflict')
        features=ledger['features']
        if not isinstance(features,dict) or set(features)!={'request','receipt'}:raise Failure(409,'原051模型请求或响应缺失，未重新执行补造。','version_conflict')
        request=features['request'];images=[dict(key=e['product_version']['id'],filename=str(i)+'.image',sha256=digest(e['image'])) for i,e in enumerate(ctx['entries'])]
        if not isinstance(request,dict) or set(request)!={'assets','texts','images'} or request['texts']!=ctx['texts'] or request['images']!=images:raise Failure(409,'原051模型特征不是同一完整原文/原图，未借用其他输入。','version_conflict')
        validate(features['receipt'],request);expected=rank(features['receipt'],ctx['entries'],ctx['scheme']['definition']['weights'],p['maximum_count']);expected['explicitly_excluded_product_ids']=ctx['excluded_product_ids']
        if expected!=value['analysis']:raise Failure(409,'原051排序不能由固定原特征重算得到，未更改模型结果。','version_conflict')
        return dict(value=value,context=ctx,features=features,universe=[e['product_id'] for e in ctx['entries']],source_versions=unique_refs([ref,artifact['version']]+ctx['refs']))
    def object(self,db,actor,w,ref,kind,cache=None):
        """Own bounded graph; original051 producers keep their existing loaders.

        Large explicit feedback/event sets do not raise the original producer's
        200-node traversal bound. Each distinct original result is validated by
        that producer, while this module validates its separate owned graph.
        """
        cache={} if cache is None else cache;pending=[(ref,kind)];seen=set();root=None
        while pending:
            current,expected=pending.pop();key=encode(current)
            self.contracts.definition('common.schema.json','VersionRef',current)
            if key in seen:continue
            seen.add(key)
            if len(seen)>2000:raise Failure(413,'推荐评估来源链超过2000项，未截取。')
            row=db.execute('SELECT kind FROM objects WHERE workspace=? AND id=?',(w,current['id'])).fetchone()
            if not row:raise Failure(404,'推荐评估依据不可访问。','not_found')
            actual=row[0]
            if expected is not None and actual!=expected:raise Failure(404,'不是所需推荐评估依据。','not_found')
            if actual=='recommendation_result':
                if key not in cache:cache[key]=self.baseline(db,actor,w,current)
                value=cache[key]['value']
            elif actual.startswith('recommendation_update_') or actual=='artifact':
                value,_=self.raw(db,actor,w,current,actual);pending.extend((v,None) for v in value.get('source_versions',[]))
            else:value=self.content.object(db,actor,w,current,actual)
            if key==encode(ref):root=value
        return root
    def put(self,db,actor,w,kind,body,sources,revision=1):
        authority=self.guard(db,actor,w,True);return self.store.put(db,w,'recommendation_update_'+kind,dict(body,source_versions=unique_refs(sources+[authority['authority_version']]),usage_policy_ref=authority['authority_version'],created_at=now(),created_by=actor,evaluation_only=True,real_consumer_identity_verified=False),revision=revision)
    def feedback(self,db,actor,w,p):
        self.guard(db,actor,w,True);keys={'baseline_version','product_id','rating','comment','expected_version','confirmed_operator_review'}
        if not isinstance(p,dict) or set(p)!=keys or p['confirmed_operator_review'] is not True or p['rating'] not in ['relevant','irrelevant','unrated'] or not isinstance(p['comment'],str) or not 1<=len(p['comment'].strip())<=2000:raise Failure(422,'需固定推荐/商品、明确运营核对和理由，不能冒充消费者评价。')
        self.contracts.definition('common.schema.json','Id',p['product_id'])
        if p['expected_version'] is not None:self.contracts.definition('common.schema.json','VersionRef',p['expected_version'])
        source=self.baseline(db,actor,w,p['baseline_version'])
        if p['product_id'] not in source['universe']:raise Failure(422,'反馈商品不在该原051完整固定特征池，未自动按首项匹配。')
        key=p['baseline_version']['id']+':'+p['product_id'];old=self.head(db,w,'feedback',key)
        if old!=p['expected_version']:raise Failure(409,'运营核对已有新版本，原输入保留。','version_conflict')
        if old:self.object(db,actor,w,old,'recommendation_update_feedback')
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='recommendation_update_feedback'",(w,)).fetchone()[0]>=4000:raise Failure(413,'运营核对最多4000份版本，历史未删除。')
        value=self.put(db,actor,w,'feedback',dict(baseline_version=p['baseline_version'],product_id=p['product_id'],rating=p['rating'],comment=p['comment'],source='operator_review',observed_at=now()),[p['baseline_version']],old['revision']+1 if old else 1);self.set_head(db,w,'feedback',key,value['version']);return value
    def event(self,db,actor,w,p):
        self.guard(db,actor,w,True)
        if not isinstance(p,dict) or set(p)!={'baseline_version','product_id','kind','view_version','confirmed_operator_action'} or p['kind'] not in ['view','select'] or p['confirmed_operator_action'] is not True:raise Failure(422,'明确记录运营查看或选择；没有真实消费者曝光/点击或购买声明。')
        self.contracts.definition('common.schema.json','Id',p['product_id']);source=self.baseline(db,actor,w,p['baseline_version'])
        if p['product_id'] not in source['universe']:raise Failure(422,'运营操作商品不在固定原特征池。')
        sources=[p['baseline_version']]
        if p['kind']=='view':
            if p['view_version'] is not None:raise Failure(422,'查看记录不能借用其他查看。')
        else:
            self.contracts.definition('common.schema.json','VersionRef',p['view_version']);view=self.object(db,actor,w,p['view_version'],'recommendation_update_event')
            if view['kind']!='view' or view['baseline_version']!=p['baseline_version'] or view['product_id']!=p['product_id'] or view['created_by']!=actor:raise Failure(409,'选择不是同一运营者、同商品和原推荐的查看记录。','version_conflict')
            if db.execute("SELECT 1 FROM objects WHERE workspace=? AND kind='recommendation_update_event' AND json_extract(body,'$.view_version.id')=? LIMIT 1",(w,p['view_version']['id'])).fetchone():raise Failure(409,'此查看已有明确选择，请读取原记录，未新增分子。','version_conflict')
            sources.append(view['version'])
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='recommendation_update_event'",(w,)).fetchone()[0]>=4000:raise Failure(413,'运营操作最多4000条，历史未删除。')
        return self.put(db,actor,w,'event',dict(baseline_version=p['baseline_version'],product_id=p['product_id'],kind=p['kind'],view_version=p['view_version'],source='operator_action',observed_at=now()),sources)
    def snapshot(self,db,actor,w,kind,p):
        self.guard(db,actor,w,True)
        if kind not in ['feedback','behavior'] or not isinstance(p,dict) or set(p)!={'baseline_version','selected_versions','confirmed_operator_scope','confirmed_empty'} or p['confirmed_operator_scope'] is not True or type(p['confirmed_empty']) is not bool or not isinstance(p['selected_versions'],list) or len(p['selected_versions'])>(30 if kind=='feedback' else 1000):raise Failure(422,'需明确原推荐、完整选中版本及仅运营样本范围，不能静默截取。')
        self.baseline(db,actor,w,p['baseline_version']);refs=p['selected_versions']
        if not refs and not p['confirmed_empty']:raise Failure(422,'空快照需明确确认；空记录不代表没有消费者行为。')
        if len({encode(v) for v in refs})!=len(refs):raise Failure(422,'快照记录版本不能重复。')
        record_kind='recommendation_update_feedback' if kind=='feedback' else 'recommendation_update_event';rows=[];cache={};seen_products=set()
        for ref in refs:
            row=self.object(db,actor,w,ref,record_kind,cache)
            if row['baseline_version']!=p['baseline_version']:raise Failure(409,'快照混入另一份推荐的反馈或行为。','version_conflict')
            if kind=='feedback':
                if row['product_id'] in seen_products:raise Failure(422,'同一商品不能在确认集混用两份反馈版本。')
                seen_products.add(row['product_id'])
            rows.append(row)
        # Preserve referenced parent views even if outside a later evaluation window.
        if kind=='behavior':
            present={encode(v['version']) for v in rows}
            for row in list(rows):
                if row['kind']=='select' and encode(row['view_version']) not in present:
                    view=self.object(db,actor,w,row['view_version'],record_kind,cache);rows.append(view);refs=refs+[view['version']];present.add(encode(view['version']))
            if len(rows)>1000:raise Failure(413,'完整行为及其原查看超过1000条，未截断。')
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind=?",(w,'recommendation_update_'+kind+'_snapshot')).fetchone()[0]>=1000:raise Failure(413,'每类固定快照最多1000份，历史保留。')
        return self.put(db,actor,w,kind+'_snapshot',dict(baseline_version=p['baseline_version'],records=rows,coverage='selected_operator_records_only_not_consumer_history',source='operator_review' if kind=='feedback' else 'operator_action',empty_explicitly_confirmed=not rows and p['confirmed_empty']),[p['baseline_version']]+refs)
    def snapshots(self,db,actor,w,baseline,feedback,behavior,cache=None):
        f=self.object(db,actor,w,feedback,'recommendation_update_feedback_snapshot',cache);b=self.object(db,actor,w,behavior,'recommendation_update_behavior_snapshot',cache)
        if f['baseline_version']!=baseline or b['baseline_version']!=baseline or f['source']!='operator_review' or b['source']!='operator_action':raise Failure(409,'固定反馈、运营行为和原推荐不是同一确认范围。','version_conflict')
        return f,b
    def candidate(self,db,actor,w,ref,current=True,cache=None):
        value=self.object(db,actor,w,ref,'recommendation_update_candidate',cache)
        if current and (self.head(db,w,'candidate',value['candidate_id'])!=ref or value['engine']!=signature()):raise Failure(409,'候选策略或比较实现已改版；未自动升级原输入。','version_conflict')
        return value
    def save_candidate(self,db,actor,w,identifier,p):
        self.guard(db,actor,w,True);self.contracts.definition('common.schema.json','Id',identifier);keys={'expected_version','baseline_version','feedback_snapshot','behavior_snapshot','name','reason','excluded_product_ids','confirmed_candidate_only'}
        if not isinstance(p,dict) or set(p)!=keys or p['confirmed_candidate_only'] is not True or not isinstance(p['name'],str) or not 1<=len(p['name'].strip())<=200 or not isinstance(p['reason'],str) or not 1<=len(p['reason'].strip())<=2000 or not isinstance(p['excluded_product_ids'],list) or len(p['excluded_product_ids'])>30:raise Failure(422,'明确固定反馈/行为、策略名称/原因和仅保存候选；不训练或发布。')
        if p['expected_version'] is not None:self.contracts.definition('common.schema.json','VersionRef',p['expected_version'])
        old=self.head(db,w,'candidate',identifier)
        if old!=p['expected_version']:raise Failure(409,'候选策略已有新版本，保留原基线和输入。','version_conflict')
        cache={};baseline=self.baseline(db,actor,w,p['baseline_version']);cache[encode(p['baseline_version'])]=baseline;feedback,behavior=self.snapshots(db,actor,w,p['baseline_version'],p['feedback_snapshot'],p['behavior_snapshot'],cache);excluded=p['excluded_product_ids']
        for value in excluded:self.contracts.definition('common.schema.json','Id',value)
        if len(set(excluded))!=len(excluded):raise Failure(422,'候选新增排除商品不能重复。')
        labels={row['product_id']:row for row in feedback['records']};evidence=[]
        for product in excluded:
            if product not in baseline['universe'] or labels.get(product,{}).get('rating')!='irrelevant':raise Failure(422,'新增排除需同一固定商品池的明确不相关运营核对，不能从选择动作推断。')
            records=[row for row in behavior['records'] if row['product_id']==product];evidence.append(dict(product_id=product,feedback_version=labels[product]['version'],operator_view_versions=[row['version'] for row in records if row['kind']=='view'],operator_selection_versions=[row['version'] for row in records if row['kind']=='select'],meaning='运营查看/选择不是消费者偏好、正向评价或购买。'))
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='recommendation_update_candidate'",(w,)).fetchone()[0]>=1000:raise Failure(413,'候选策略最多1000个版本，历史保留。')
        body=dict(candidate_id=identifier,definition={k:v for k,v in p.items() if k!='expected_version'},baseline_scheme_version=baseline['context']['scheme']['version'],fixed_original_weights=baseline['context']['scheme']['definition']['weights'],exclusion_evidence=evidence,engine=signature(),state='candidate_not_activated',original_scheme_head_unchanged=True,new_model_inference=False,optimization=False)
        value=self.put(db,actor,w,'candidate',body,[p['baseline_version'],p['feedback_snapshot'],p['behavior_snapshot']],old['revision']+1 if old else 1);self.set_head(db,w,'candidate',identifier,value['version']);return value
    def policy(self,db,actor,w,ref,current=True,cache=None):
        value=self.object(db,actor,w,ref,'recommendation_update_policy',cache)
        if current and (self.head(db,w,'policy',value['policy_id'])!=ref or not value['definition']['active'] or value['engine']!=signature()):raise Failure(409,'确认样本策略已改版/暂停或实现不同，未自动换用。','version_conflict')
        return value
    def save_policy(self,db,actor,w,identifier,p):
        self.guard(db,actor,w,True);self.contracts.definition('common.schema.json','Id',identifier);keys={'expected_version','name','active','baseline_version','candidate_version','feedback_snapshot','behavior_snapshot','window','cutoff','confirmed_fixed_sample','activation_mode'}
        if not isinstance(p,dict) or set(p)!=keys or not isinstance(p['name'],str) or not 1<=len(p['name'].strip())<=200 or type(p['active']) is not bool or p['confirmed_fixed_sample'] is not True or p['activation_mode']!='report_only' or type(p['cutoff']) is not int or not 1<=p['cutoff']<=30:raise Failure(422,'明确固定原版本/候选/确认样本/窗口/截位；当前仅生成评估报告，不激活。')
        if p['expected_version'] is not None:self.contracts.definition('common.schema.json','VersionRef',p['expected_version'])
        old=self.head(db,w,'policy',identifier)
        if old!=p['expected_version']:raise Failure(409,'评估策略已有新版本，未升级原确认样本。','version_conflict')
        self.contracts.definition('common.schema.json','Window',p['window']);start,end=window(p['window'])
        if p['window']['market']!='unverified_local_operator_review' or end>stamp(now()):raise Failure(422,'需已结束的本机运营核对窗口；不冒充真实市场效果。')
        cache={};baseline=self.baseline(db,actor,w,p['baseline_version']);cache[encode(p['baseline_version'])]=baseline;candidate=self.candidate(db,actor,w,p['candidate_version'],True,cache);feedback,behavior=self.snapshots(db,actor,w,p['baseline_version'],p['feedback_snapshot'],p['behavior_snapshot'],cache)
        d=candidate['definition']
        if any(d[k]!=p[k] for k in ['baseline_version','feedback_snapshot','behavior_snapshot']):raise Failure(409,'候选策略不是同一原结果、反馈或行为快照。','version_conflict')
        if p['cutoff']>baseline['value']['payload']['maximum_count']:raise Failure(422,'比较截位超过原051实际输出数量，未把未展示结果冒充原候选。')
        if any(not start<=stamp(row['observed_at'])<end for row in feedback['records']):raise Failure(422,'固定确认反馈不全在窗口内，未只取前缀或丢掉未评分。')
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='recommendation_update_policy'",(w,)).fetchone()[0]>=1000:raise Failure(413,'评估策略最多1000个版本。')
        value=self.put(db,actor,w,'policy',dict(policy_id=identifier,definition={k:v for k,v in p.items() if k!='expected_version'},engine=signature(),confirmed_sample_product_ids=[row['product_id'] for row in feedback['records']],release_authorized=False),[p[k] for k in ['baseline_version','candidate_version','feedback_snapshot','behavior_snapshot']],old['revision']+1 if old else 1);self.set_head(db,w,'policy',identifier,value['version']);return value
    def prepare(self,db,actor,w,p,current=True):
        self.guard(db,actor,w);self.contracts.input('evaluateRecommendationUpdate',p)
        if p.get('calculation_mode','business')!='evaluation' or p.get('purpose','customer_service')!='analytics':raise Failure(403,'推荐更新仅显式本机evaluation/analytics；未授予真实客服/训练/发布用途。','policy_unconfirmed')
        cache={};policy=self.policy(db,actor,w,p['evaluation_policy_version'],current,cache);d=policy['definition']
        if any(d[k]!=p[k] for k in ['baseline_version','candidate_version','feedback_snapshot','behavior_snapshot']):raise Failure(409,'评估输入与已确认策略的固定版本不同。','version_conflict')
        baseline=cache.get(encode(p['baseline_version'])) or self.baseline(db,actor,w,p['baseline_version']);cache[encode(p['baseline_version'])]=baseline;candidate=self.candidate(db,actor,w,p['candidate_version'],current,cache);feedback,behavior=self.snapshots(db,actor,w,p['baseline_version'],p['feedback_snapshot'],p['behavior_snapshot'],cache)
        if any(candidate['definition'][k]!=p[k] for k in ['baseline_version','feedback_snapshot','behavior_snapshot']) or candidate['baseline_scheme_version']!=baseline['context']['scheme']['version'] or candidate['fixed_original_weights']!=baseline['context']['scheme']['definition']['weights']:raise Failure(409,'候选策略变更了原模型/偏好/权重或依据，本次不做模型调优。','version_conflict')
        start,end=window(d['window'])
        if any(not start<=stamp(row['observed_at'])<end for row in feedback['records']):raise Failure(409,'固定反馈与确认窗口不同。','version_conflict')
        excluded=candidate['definition']['excluded_product_ids'];labels={row['product_id']:row['rating'] for row in feedback['records']}
        if any(v not in baseline['universe'] or labels.get(v)!='irrelevant' for v in excluded):raise Failure(409,'新增排除不再对应明确不相关核对。','version_conflict')
        events=[dict(id=row['version']['id'],product_id=row['product_id'],kind=row['kind'],source=row['source'],view_id=row['view_version']['id'] if row['view_version'] else None,in_window=start<=stamp(row['observed_at'])<end) for row in behavior['records']];feedback_rows=[dict(product_id=row['product_id'],rating=row['rating'],source=row['source']) for row in feedback['records']];refs=[p[k] for k in ['baseline_version','candidate_version','feedback_snapshot','behavior_snapshot','evaluation_policy_version']]
        return dict(payload=p,policy=policy,baseline=baseline,candidate=candidate,feedback=feedback,behavior=behavior,feedback_rows=feedback_rows,events=events,refs=refs,engine=signature())
    def submit(self,db,actor,w,p):
        self.guard(db,actor,w,True);ctx=self.prepare(db,actor,w,p)
        self.capacity(db,w)
        return self.store.new_job(db,actor,w,'evaluateRecommendationUpdate',p,ctx['refs'])
    def capacity(self,db,w):
        if db.execute("SELECT count(*) FROM jobs WHERE workspace=? AND json_extract(body,'$.operation_id')='evaluateRecommendationUpdate' AND json_extract(body,'$.state') IN ('queued','running')",(w,)).fetchone()[0]>=5:raise Failure(409,'本空间最多5个活动推荐评估任务。','version_conflict')
    def calculate(self,ctx,check):
        check();baseline=ctx['baseline'];original=baseline['context'];excluded=ctx['candidate']['definition']['excluded_product_ids'];entries=[e for e in original['entries'] if e['product_id'] not in excluded];candidate=rank(baseline['features']['receipt'],entries,original['scheme']['definition']['weights'],baseline['value']['payload']['maximum_count']);cutoff=ctx['policy']['definition']['cutoff'];before=observations([v['product_id'] for v in baseline['value']['analysis']['items']],baseline['universe'],ctx['feedback_rows'],ctx['events'],cutoff);after=observations([v['product_id'] for v in candidate['items']],baseline['universe'],ctx['feedback_rows'],ctx['events'],cutoff);check()
        return dict(baseline=before,candidate=after,candidate_ranking=candidate,fixed_universe_product_ids=baseline['universe'],new_excluded_product_ids=excluded,baseline_original_artifact=baseline['value']['artifact'],fixed_original_weights=original['scheme']['definition']['weights'],engine=ctx['engine'],new_model_inference=False,model_quality_pass=False,automatic_activation=False)
    def publish(self,db,actor,w,p,prepared):
        self.guard(db,actor,w,True);ctx=self.prepare(db,actor,w,p);expected=self.calculate(ctx,lambda:None)
        if prepared!=expected:raise Failure(409,'评估期间原输入、确认集或计算内容不同。','version_conflict')
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='recommendation_update_result'",(w,)).fetchone()[0]>=1000:raise Failure(413,'推荐评估最多1000份固定结果。')
        provenance=self.service.provenance(db,w,ctx['refs']);provenance['model_version']=ctx['baseline']['context']['model']['version'];provenance['rule_version']=p['evaluation_policy_version'];provenance['gaps']+=[WARNING,'复用原051已验证的完整文字/图片特征，本次模型推理0次；原质量失败没有改判。','仅运营核对和操作，真实消费者反馈/购买未核验。','候选策略只记录明确排除，原051策略头未改变；报告不产生激活提案或发布。']
        def metrics(side):
            values=[dict(v,definition_version=p['evaluation_policy_version'],currency=None,window=ctx['policy']['definition']['window'],sources=provenance['inputs']) for v in prepared[side]['metrics']]
            for metric in values:self.contracts.definition('common.schema.json','Metric',metric)
            return values
        result=dict(requirement_id='REQ-052',operation_id='evaluateRecommendationUpdate',data=dict(baseline_metrics=metrics('baseline'),candidate_metrics=metrics('candidate'),activation_proposal=None,provenance=provenance));self.contracts.definition('support.schemas.json','evaluateRecommendationUpdateResult',result);ledger=self.service.artifact(db,w,encode(dict(native_input=p,comparison=prepared,policy=ctx['policy'],candidate=ctx['candidate'],feedback_snapshot=ctx['feedback'],behavior_snapshot=ctx['behavior'],source_versions=ctx['refs'],activation_reason='Report-only local operator scope; no real-consumer effect or release qualification; original strategy head unchanged.',warning=WARNING)).encode(),'application/json',ctx['refs']);value=self.put(db,actor,w,'result',dict(payload=p,result=result,artifact=ledger,comparison=prepared,engine=ctx['engine'],activation_proposal=None,release_performed=False),ctx['refs']+[ledger['version']]);return result,value['version']
    def read(self,db,actor,w,identifier):
        value=self.store.object(db,w,identifier,'recommendation_update_result')[0];self.object(db,actor,w,value['version'],'recommendation_update_result');self.prepare(db,actor,w,value['payload'],False);self.contracts.definition('support.schemas.json','evaluateRecommendationUpdateResult',value['result']);current=value['engine']==signature()
        try:self.prepare(db,actor,w,value['payload'],True)
        except Failure as error:
            if error.status not in [409,503]:raise
            current=False
        return dict(value,applicability='current' if current else 'historical',warning=WARNING)
    def guard_job(self,db,actor,w,job):
        row,current=self.store.job(db,w,job['id']);ctx=self.prepare(db,actor,w,json.loads(row['input']),False)
        if current['input_versions']!=ctx['refs']:raise Failure(409,'推荐评估任务固定版本不同。','version_conflict')
        if current['output_version']:
            result=self.read(db,actor,w,current['output_version']['id'])
            if result['version']!=current['output_version'] or result['result']!=json.loads(row['result']):raise Failure(409,'推荐评估任务与原结果不同。','version_conflict')
        return current
    def artifact_access(self,db,actor,w,artifact):
        for r in db.execute("SELECT id FROM objects WHERE workspace=? AND kind='recommendation_update_result' AND json_extract(body,'$.artifact.version.id')=?",(w,artifact['version']['id'])).fetchall():self.read(db,actor,w,r[0])
