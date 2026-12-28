import {standardizationDefinition,fixedVersionKey,type Field,type RuleControl,type Version} from './local-api.ts';
export type PolicyDefinition=ReturnType<typeof standardizationDefinition>;
export type PolicyRead={definition:{version:Version;name:string;definition:PolicyDefinition;created_at:string};head:{policy_id:string;version:Version;latest_definition_version:Version;active_definition_version:Version|null}};
export type PolicySummary={policy_id:string;name:string;kind:string;head_version:Version;latest_definition_version:Version;active_definition_version:Version|null};
export function definitionKey(value:unknown):string{
  if(Array.isArray(value))return '['+value.map(definitionKey).join(',')+']';
  if(value&&typeof value==='object')return '{'+Object.keys(value).sort().map(k=>JSON.stringify(k)+':'+definitionKey((value as Record<string,unknown>)[k])).join(',')+'}';
  return JSON.stringify(value);
}
export function sameVersion(a:Version,b:Version){return fixedVersionKey(a)===fixedVersionKey(b);}
export function policyControls(fields:Field[],identity:string[],definition:PolicyDefinition):Record<string,RuleControl>{
  if(definition.kind!=='standardization'||definition.duplicate_mode!=='merge_exact'||definition.unresolved_missing!=='retain_unknown'||definitionKey(definition.duplicate_keys)!==definitionKey(identity))throw new Error('此规则的去重键或缺失处理方式与当前表单不兼容，当前编辑已保留。');
  const controls:Record<string,RuleControl>=Object.create(null);for(const f of fields)controls[f.id]={operation:'',fill:'',imputation:'none'};
  for(const item of definition.transformations){const field=fields.find(f=>f.id===item.field_id);if(!field||field.type==='identifier'||controls[field.id].operation)throw new Error('此规则含当前表单不能完整编辑的字段或多步转换，当前编辑已保留。');controls[field.id].operation=item.operation;}
  for(const raw of definition.imputations){
    const item=raw as {method:string;field_id:string;value?:{type:string;value:string};reference_snapshot?:Version;partition_fields?:string[];order_field?:string;maximum_gap_seconds?:number};const field=fields.find(f=>f.id===item.field_id);
    if(!field||field.type==='identifier'||controls[field.id].imputation!=='none')throw new Error('此规则的填补字段与当前来源不兼容，当前编辑已保留。');
    if(item.method==='constant')Object.assign(controls[field.id],{imputation:'constant',fill:item.value?.value});
    else if(item.method==='median')Object.assign(controls[field.id],{imputation:'median',reference_snapshot:item.reference_snapshot});
    else if(item.method==='forward_fill')Object.assign(controls[field.id],{imputation:'forward_fill',partition_fields:item.partition_fields,order_field:item.order_field,maximum_gap_seconds:String(item.maximum_gap_seconds)});
    else throw new Error('此填补方式尚不能在当前表单中编辑。');
  }
  if(definitionKey(standardizationDefinition(fields,controls,identity))!==definitionKey(definition))throw new Error('此规则无法完整载入当前字段表单，当前编辑已保留。');
  return controls;
}
export function storedPolicyVersion(raw:string|null):Version|null{
  if(!raw)return null;if(raw.length>2000)throw new Error('先前的规则选择无法恢复，请重新选择。');const value=JSON.parse(raw);if(!value||typeof value!=='object'||!/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/.test(value.id)||!Number.isSafeInteger(value.revision)||value.revision<1||!/^[0-9a-f]{64}$/.test(value.sha256))throw new Error('先前的规则选择无法恢复，请明确选择规则或使用当前编辑。');return {id:value.id,revision:value.revision,sha256:value.sha256};
}

export function policyOutline(fields:Field[],definition:PolicyDefinition):string[]{
  const label=(id:string)=>fields.find(f=>f.id===id)?.label||id;
  const operations:Record<string,string>={trim:'去首尾空格',uppercase:'转大写',casefold:'规范大小写',parse_decimal:'转换为十进制',parse_timestamp:'解析带时区时间'};
  return [...definition.transformations.map(t=>label(t.field_id)+'：'+(operations[t.operation]||t.operation)),...definition.imputations.map(raw=>{
    const i=raw as {method:string;field_id:string;value?:{value:string};reference_snapshot?:Version;partition_fields?:string[];order_field?:string;maximum_gap_seconds?:number};
    if(i.method==='constant')return label(i.field_id)+'：缺失时填入规则常量 '+i.value?.value;
    if(i.method==='median')return label(i.field_id)+'：使用固定参考 '+i.reference_snapshot?.sha256.slice(0,12)+' 的中位数';
    return label(i.field_id)+'：按 '+i.partition_fields?.map(label).join('、')+' 分区，依 '+label(i.order_field||'')+' 前向填补，最多间隔'+i.maximum_gap_seconds+'秒';
  })];
}
