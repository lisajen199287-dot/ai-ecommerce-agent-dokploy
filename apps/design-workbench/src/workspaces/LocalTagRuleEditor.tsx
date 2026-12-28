import {Plus,Trash2} from 'lucide-react';
import type {Field} from '../local-api';
import {newTagDraft,tagOperators,type TagRuleDraft,type TagDraft} from '../local-tagging';
import {LocalConditionEditor} from './LocalConditionEditor';
export function LocalTagRuleEditor({draft,fields,disabled,onChange,showErrors=false}:{draft:TagRuleDraft;fields:Field[];disabled:boolean;showErrors?:boolean;onChange:(draft:TagRuleDraft)=>void}){
  const update=(index:number,change:Partial<TagDraft>)=>onChange({...draft,tags:draft.tags.map((t,i)=>i===index?{...t,...change}:t)});
  const firstField=fields.find(f=>tagOperators(f.type).length)?.id||'';
  return <div className="local-tag-editor"><label className="form-field">规则版本名称<input aria-invalid={showErrors&&!draft.name.trim()} maxLength={180} value={draft.name} disabled={disabled} onChange={e=>onChange({...draft,name:e.target.value})}/>{showErrors&&!draft.name.trim()&&<span className="field-error">填写规则版本名称。</span>}</label>
    {draft.tags.map((tag,ti)=><fieldset key={tag.key} className="local-tag-definition"><legend>标签 {ti+1}</legend><div className="local-tag-title"><label className="form-field">标签名称<input aria-invalid={showErrors&&!tag.label.trim()} maxLength={200} value={tag.label} disabled={disabled} onChange={e=>update(ti,{label:e.target.value})}/>{showErrors&&!tag.label.trim()&&<span className="field-error">填写此标签名称。</span>}</label><button className="button quiet" disabled={disabled||draft.tags.length===1} onClick={()=>onChange({...draft,tags:draft.tags.filter((_,i)=>i!==ti)})}><Trash2 size={16} aria-hidden="true"/>删除标签{ti+1}</button></div><LocalConditionEditor label={'标签'+(ti+1)} value={tag} fields={fields} disabled={disabled} showErrors={showErrors} onChange={value=>update(ti,value)}/></fieldset>)}
    <button className="button secondary" disabled={disabled||draft.tags.length>=100} onClick={()=>onChange({...draft,tags:[...draft.tags,newTagDraft(crypto.randomUUID(),firstField)]})}><Plus size={16} aria-hidden="true"/>增加标签</button>
  </div>;
}
