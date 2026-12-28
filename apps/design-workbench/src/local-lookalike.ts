import type {Version,Job,Field} from './local-api.ts';
import type {Artifact} from './local-images.ts';
import type {SeedCollection} from './local-seeds.ts';
import {sameDefinition} from './local-versioned.ts';
export type LookField=Field&{sensitivity:string;required:boolean};
export type LookSource={version:Version;name:string;fields:LookField[];consumer_namespace:string;identity_fields:string[];mapping_version:Version;window:{start:string;end:string}|null;behavior_data_as_of:string|null;state:string};
export type FeatureRow={field_id:string;weight:string;range_min:string;range_max:string};
export type FeatureInput={field_id:string;weight:string;range_min:string|null;range_max:string|null};
export type LookFeature={version:Version;name:string;seed_profile_version:Version;candidate_pool:Version;features:(FeatureInput&{type:string;label:string})[];consumer_namespace:string;identity_fields:string[];created_at:string};
export type LookAlgorithm={version:Version;name:string;minimum_similarity:string;minimum_coverage:string;processing_version:Version;created_at:string};
export type LookSetup={usage_policy_ref:Version;processing_version:Version;evaluation_only:true};
export type LookScore={decimal:string;numerator:string;denominator:string};
export type LookCell={type:string;state:string;value:string|boolean|string[]|null;reason?:string};
export type LookRow={identity:string[];raw_identities:string[][];record_ids:string[];disposition:string;reason:string;is_seed:boolean;closest_seed:string[]|null;similarity:LookScore|null;feature_coverage:LookScore|null;rank:number|null;features:{field_id:string;label:string;type:string;weight:string;seed_value:LookCell|null;candidate_value:LookCell|null;similarity:LookScore|null;reason:string;range_min:string|null;range_max:string|null}[]};
export type LookReport={candidate_input_count:number;candidate_identities:number;seed_input_count:number;usable_seed_count:number;selected_count:number;unknown_count:number;excluded_seed_count:number;below_threshold_count:number;candidate_duplicates:number;candidate_rejections:unknown[];seed_profile_rejections:unknown[];missing_seeds:{identity:string[];reason:string}[];rows:LookRow[];exclude_seed:boolean;maximum_count:number;minimum_similarity:string;minimum_coverage:string};
export type LookResult={version:Version;job_id:string;artifact:Artifact;validation_artifact:Artifact;seed_version:Version;candidate_pool:Version;feature_version:Version;algorithm_version:Version;selected_count:number;consumer_namespace:string;created_at:string;evaluation_only:true;evaluations:{key:string;value:{state:string;value:number|null;reason?:string}}[]};
export type LookSummary=Pick<LookResult,'version'|'job_id'|'selected_count'|'created_at'|'consumer_namespace'>;
export type LookJob=Job&{input_versions:Version[];output_version:Version|null};
export type LookAttempt={state:string;report:Artifact|null;previous_runs:unknown[]};
export type LookDraft={kbId:string;seedId:string;seedProfileId:string;candidateId:string;featureId:string;algorithmId:string;featureName:string;algorithmName:string;features:FeatureRow[];minimumSimilarity:string;minimumCoverage:string;maximumCount:string;excludeSeed:boolean;jobId:string};
export const freshLookDraft=():LookDraft=>({kbId:'',seedId:'',seedProfileId:'',candidateId:'',featureId:'',algorithmId:'',featureName:'相似扩展特征',algorithmName:'最近种子比较',features:[{field_id:'',weight:'1',range_min:'',range_max:''}],minimumSimilarity:'0.7',minimumCoverage:'1',maximumCount:'100',excludeSeed:true,jobId:''});
export function restoreLookDraft(raw:string|null):LookDraft{
 const empty=freshLookDraft();try{if(!raw||raw.length>50000)return empty;const v=JSON.parse(raw);if(!v||typeof v!=='object'||Array.isArray(v))return empty;const text=(k:string,max=200)=>typeof v[k]==='string'&&v[k].length<=max&&!/[\0\uD800-\uDFFF]/u.test(v[k])?v[k]:empty[k as keyof LookDraft];const id=(k:string)=>typeof v[k]==='string'&&/^[a-f0-9-]{36}$/.test(v[k])?v[k]:'';
 const features=Array.isArray(v.features)&&v.features.length>0&&v.features.length<=20&&v.features.every((r:FeatureRow)=>r&&['field_id','weight','range_min','range_max'].every(k=>typeof r[k as keyof FeatureRow]==='string'&&r[k as keyof FeatureRow].length<=256&&!/[\0\uD800-\uDFFF]/u.test(r[k as keyof FeatureRow])))?v.features.map((r:FeatureRow)=>({field_id:r.field_id,weight:r.weight,range_min:r.range_min,range_max:r.range_max})):empty.features;
 return {kbId:id('kbId'),seedId:id('seedId'),seedProfileId:id('seedProfileId'),candidateId:id('candidateId'),featureId:id('featureId'),algorithmId:id('algorithmId'),jobId:id('jobId'),featureName:text('featureName') as string,algorithmName:text('algorithmName') as string,features,minimumSimilarity:text('minimumSimilarity',64) as string,minimumCoverage:text('minimumCoverage',64) as string,maximumCount:text('maximumCount',7) as string,excludeSeed:typeof v.excludeSeed==='boolean'?v.excludeSeed:true};
 }catch{return empty;}
}
export const featureType=(type:string)=>({decimal:'数值',integer:'整数',timestamp:'时间',text:'类别文字',boolean:'布尔属性',string_list:'成员集合'} as Record<string,string>)[type]||'暂不支持';
export function commonLookFields(a:LookSource|null,b:LookSource|null):LookField[]{return a&&b?a.fields.filter(f=>f.sensitivity==='ordinary'&&!a.identity_fields.includes(f.id)&&['decimal','integer','timestamp','text','boolean','string_list'].includes(f.type)&&b.fields.some(g=>sameDefinition(f,g))):[];}
export function lookFeaturePayload(draft:LookDraft,a:LookSource|null,b:LookSource|null){
 if(!a||!b)throw new Error('先选择种子画像与候选画像。');
 if(a.consumer_namespace!==b.consumer_namespace||!sameDefinition(a.identity_fields,b.identity_fields)||!sameDefinition(a.mapping_version,b.mapping_version))throw new Error('双方画像须共用消费者命名空间、身份字段和映射口径。');
 if(!draft.featureName.trim())throw new Error('填写特征版本名称。');
 const fields=commonLookFields(a,b),seen=new Set<string>();const number=/^-?(?:0|[1-9]\d*)(?:\.\d+)?$/;
 if(!draft.features.length||draft.features.length>20)throw new Error('选择1至20个特征。');
 const features=draft.features.map(row=>{const f=fields.find(f=>f.id===row.field_id);if(!f||seen.has(row.field_id)||!number.test(row.weight)||Number(row.weight)<=0||Number(row.weight)>100)throw new Error('选择不重复的普通特征，权重须大于0且不超过100。');seen.add(row.field_id);const numeric=['decimal','integer','timestamp'].includes(f.type);if(numeric&&(!row.range_min||!row.range_max))throw new Error('数值和时间特征需明确参考最小值与最大值。');return {field_id:row.field_id,weight:row.weight,range_min:numeric?row.range_min:null,range_max:numeric?row.range_max:null};});
 return {name:draft.featureName,seed_profile_version:a.version,candidate_pool:b.version,features};
}
export function lookInputKey(seed:SeedCollection|null,feature:LookFeature|null,algorithm:LookAlgorithm|null,setup:LookSetup|null,maximum:string,exclude:boolean):string{return seed&&feature&&algorithm&&setup?JSON.stringify([seed.version,feature.version,algorithm.version,setup.usage_policy_ref,maximum,exclude]):'';}
export function lookProblems(seed:SeedCollection|null,feature:LookFeature|null,algorithm:LookAlgorithm|null,setup:LookSetup|null,maximum:string,exclude:boolean,confirmation:string):Record<string,string>{
 const p:Record<string,string>={};if(!seed)p.seed='选择固定的种子知识库集合。';if(!feature)p.feature='保存或选用当前特征版本。';if(!algorithm)p.algorithm='保存或选用当前算法版本。';
 if(seed&&feature&&(seed.consumer_namespace!==feature.consumer_namespace||!sameDefinition(seed.identity_fields,feature.identity_fields)))p.feature='种子与特征版本的消费者身份口径不一致。';
 if(algorithm&&setup&&!sameDefinition(algorithm.processing_version,setup.processing_version))p.algorithm='算法实现版本已改变，核对后保存新的算法版本。';
 if(!/^[1-9]\d{0,6}$/.test(maximum)||Number(maximum)>1000000)p.maximum='最大结果数须为1至1000000，实际结果以固定候选池为限。';
 if(!setup)p.setup='先读取当前空间的用途和解析环境。';
 if(!confirmation||confirmation!==lookInputKey(seed,feature,algorithm,setup,maximum,exclude))p.confirmation='核对当前种子、特征、算法、排除规则与本机分析用途。';return p;
}
export const lookDisposition=(v:string)=>({selected:'进入扩展包',excluded_seed:'排除上传种子',unknown:'特征依据不足',below_threshold:'低于相似度阈值',rank_limit:'超出结果数量'} as Record<string,string>)[v]||'状态待核对';
export const lookScore=(score:LookScore|null)=>{if(!score||!/^\d+(?:\.\d+)?$/.test(score.decimal))return '未知';const n=Number(score.decimal);return Number.isFinite(n)&&n>=0&&n<=1?(n*100).toFixed(2)+'%':'待核对';};
export const lookValue=(cell:LookCell|null)=>!cell||cell.state!=='known'?'未知':JSON.stringify(cell.value);
