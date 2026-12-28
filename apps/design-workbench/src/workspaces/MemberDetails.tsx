import {useMemo,useState} from 'react';
import {ChevronRight,Plus,Search,Trash2} from 'lucide-react';
import {Modal} from '../components/Shared';
import {operatorName,operators,type Condition} from '../local-conditions';
import {autoLabel,currencyWarning,describe,estimate,isAmount,isNum,validateRule,valuesFor,type Member,type MemberRule} from '../member-model';
import type {Field} from '../local-api';

export const usableFields=(fields:Field[])=>fields.filter(f=>operators(f.type).some(op=>op!=='in')&&f.type!=='string_list');
const showValue=(v:unknown)=>v==null?'未提供':typeof v==='boolean'?(v?'是':'否'):String(v);
const readable=(p:Member,f:Field,fields:Field[])=>{
  const unit=fields.find(field=>/^(币种|currency|currency_code)$/i.test(field.label));
  const currency=unit && isAmount(f) && p.values[f.id]!=null?p.values[unit.id]:null;
  return showValue(p.values[f.id])+(currency?' '+(currency==='CNY'?'元':currency):'');
};

export function RuleEditor({initial,rules,fields,members,save,close}:{
  initial:MemberRule;rules:MemberRule[];fields:Field[];members:Member[];save:(r:MemberRule)=>void;close:()=>void
}){
  const [base,update]=useState(initial);
  const [customName,manualName]=useState(!initial.label || initial.label!==autoLabel(initial,fields,members));
  const draft=customName?base:{...base,label:autoLabel(base,fields,members)};
  const [touched,touch]=useState(false);
  const options=usableFields(fields);
  const group=draft.conditions.groups[0];
  const validation=validateRule(draft,fields,rules)||currencyWarning(draft,fields,members);
  const preview=validation?'':estimate(draft,members,fields).length+' 人符合条件';
  const setGroup=(change:Partial<typeof group>)=>update({...draft,conditions:{...draft.conditions,groups:[{...group,...change}]}});
  const patch=(index:number,change:Partial<Condition>)=>setGroup({conditions:group.conditions.map((c,i)=>i===index?{...c,...change}:c)});
  const exists=rules.some(r=>r.key===draft.key);
  return <Modal title={exists?'编辑标签':'添加标签'} onClose={close} wide>
    <form className="mp-form" onSubmit={e=>{e.preventDefault();touch(true);if(!validation)save({...draft,label:draft.label.trim()});}}>
      <label>标签名称<input value={draft.label} maxLength={100} placeholder="例如，杭州会员" onChange={e=>{manualName(true);update({...draft,label:e.target.value});}}/></label>
      {!customName&&<small>名称随条件自动调整。也可以直接输入自定义名称。</small>}
      <div className="mp-between"><strong>哪些用户可以打上这个标签？</strong>
        {group.conditions.length>1 && <select aria-label="多个条件之间的关系" value={group.combine} onChange={e=>setGroup({combine:e.target.value as 'and'|'or'})}>
          <option value="and">同时满足以下条件</option><option value="or">满足任一条件</option></select>}</div>
      {group.conditions.map((c,i)=>{
        const f=fields.find(x=>x.id===c.field)!;
        const values=valuesFor(members,c.field).slice(0,50);
        const types=operators(f.type).filter(op=>op!=='in');
        return <div className="mp-condition" key={i}>
          <label>资料字段<select value={c.field} onChange={e=>patch(i,{field:e.target.value,operator:'eq',value:''})}>{options.map(item=><option key={item.id} value={item.id}>{item.label}</option>)}</select></label>
          <label>判断方式<select value={c.operator} onChange={e=>patch(i,{operator:e.target.value as Condition['operator']})}>{types.map(op=><option key={op} value={op}>{operatorName(op,f.type)}</option>)}</select></label>
          <label>比较值{f.type==='boolean'?<select value={String(c.value)} onChange={e=>patch(i,{value:e.target.value===''?'':e.target.value==='true'})}><option value="">请选择</option><option value="true">是</option><option value="false">否</option></select>
            :f.type==='timestamp'?<input type="datetime-local" value={String(c.value).slice(0,16)} onChange={e=>patch(i,{value:e.target.value?e.target.value+':00+08:00':''})}/>
            :<><input value={String(c.value)} maxLength={100} inputMode={isNum(f)?'decimal':'text'} list={'mp-choices-'+i} placeholder={isNum(f)?'输入数字':'选择或输入内容'} onChange={e=>patch(i,{value:e.target.value})}/>
              <datalist id={'mp-choices-'+i}>{values.map(v=><option key={v} value={v}/>)}</datalist></>}</label>
          {group.conditions.length>1&&<button type="button" className="text-button" aria-label={'删除第 '+(i+1)+' 个条件'} onClick={()=>setGroup({conditions:group.conditions.filter((_,j)=>j!==i)})}><Trash2 size={16}/></button>}
        </div>;
      })}
      {group.conditions.some(c=>fields.some(f=>f.id===c.field&&f.type==='timestamp'))&&<small>请按北京时间填写。</small>}
      {group.conditions.length<8&&<button type="button" className="text-button" onClick={()=>setGroup({conditions:[...group.conditions,{field:options[0].id,operator:'eq',value:'',negated:false}]})}><Plus size={15}/>添加条件</button>}
      <div role="status">{validation?(touched?<p className="mp-error">{validation}</p>:'填写名称和条件后，可预览人数。'):<strong>{preview}</strong>}</div>
      <div className="mp-actions"><button type="button" className="button secondary" onClick={close}>取消</button><button className="button primary">保存标签</button></div>
    </form>
  </Modal>;
}

export function People({members,fields,keys,rules=[],result=false}:{members:Member[];fields:Field[];keys:string[];rules?:MemberRule[];result?:boolean}){
  const [search,setSearch]=useState(''),[picked,setPicked]=useState(''),[limit,setLimit]=useState(20);
  const [person,open]=useState<Member>();
  const visible=useMemo(()=>members.filter(p=>(!picked||p.matches.includes(picked))&&[p.id,...fields.map(f=>p.values[f.id])].some(v=>String(v??'').toLowerCase().includes(search.trim().toLowerCase()))),[members,search,fields,picked]);
  const extras=fields.filter(f=>!keys.includes(f.id)&&(!fields.some(isAmount)||!/^(币种|currency|currency_code)$/i.test(f.label)));
  const primary=fields.filter(f=>keys.includes(f.id)).map(f=>f.label).join(' / ')||'用户';
  return <div className={'mp-people'+(result?' mp-results':'')}>
    <div className="mp-toolbar">
      <label className="mp-search"><Search size={16}/><input type="search" aria-label="搜索用户" placeholder="输入用户 ID 或资料内容" value={search} onChange={e=>{setSearch(e.target.value);setLimit(20);}}/></label>
      {result&&<select aria-label="按标签筛选" value={picked} onChange={e=>{setPicked(e.target.value);setLimit(20);}}><option value="">全部标签</option>{rules.map(r=><option key={r.key}>{r.label}</option>)}</select>}
      <span>共 {visible.length} 人</span>
    </div>
    <div className="mp-person-head"><span>{primary}</span><span>用户资料</span>{result&&<span>已打标签</span>}<span/></div>
    {!visible.length&&<div className="mp-quiet">没有符合条件的用户</div>}
    {visible.slice(0,limit).map((p,i)=><button key={i} className="mp-person" onClick={()=>open(p)}>
      <strong>{p.id}</strong>
      <span className="mp-facts">{extras.slice(0,3).map(f=><span key={f.id} title={f.label}>{isAmount(f)?'累计消费 ':!p.values[f.id]||p.values[f.id]==='未填写'?f.label:''}{readable(p,f,fields)}</span>)}{!extras.length&&'—'}</span>
      {result&&<span className="mp-chips">{p.matches.map(t=><span key={t}>{t}</span>)}{!p.matches.length&&'暂未打标签'}{p.pending.length>0&&<small>{p.pending.length} 个待补资料</small>}</span>}
      <ChevronRight size={16}/></button>)}
    {visible.length>limit&&<button className="text-button" onClick={()=>setLimit(limit+20)}>查看更多用户</button>}
    {person&&<Modal title={(result?'用户画像 · ':'用户资料 · ')+person.id} onClose={()=>open(undefined)}>
      <div className="mp-form">
        <dl className="mp-values">{fields.map(f=><div key={f.id}><dt>{f.label}</dt><dd>{readable(person,f,fields)}</dd></div>)}</dl>
        {result&&<><h3>标签判断依据</h3>{rules.map(r=><div className="mp-evidence" key={r.key}>
          <div className="mp-between"><strong>{r.label}</strong><span>{person.matches.includes(r.label)?'符合':person.pending.includes(r.label)?'资料不足':'不符合'}</span></div>
          <p>{describe(r,fields)}</p></div>)}
          <small>这份画像只使用了会员资料，没有接入浏览和订单明细。</small></>}
      </div>
    </Modal>}
  </div>;
}
