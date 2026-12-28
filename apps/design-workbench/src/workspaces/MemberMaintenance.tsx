import {useEffect,useState} from 'react';
import {Modal} from '../components/Shared';
import {type MemberService} from '../member-service';
import {localTime} from '../member-model';
import type {ProfileInput,ProfilePlan,ProfileSchedule} from '../local-profiles';
import type {TagKnowledge,TagCatalogue} from '../local-tag-knowledge';
import type {Perform} from './MemberWorkspace';

type Common={plans:ProfilePlan[];route:(name:string,id?:string)=>string;perform:Perform;refresh:(api:MemberService)=>Promise<void>;busy:boolean};
export function Knowledge({target,libraries,plans,route,perform,refresh,done,busy}:Common&{target:(id:string)=>void;libraries:TagKnowledge[];done:(id:string)=>void}){
  const [q,query]=useState(''),[inspected,show]=useState<{tag:TagCatalogue;people:string[]}>(),[confirm,ask]=useState<TagKnowledge>();
  function lookup(value:TagKnowledge,tag:TagCatalogue){
    perform(async api=>{
      const data=await api.retrieve(value,tag.label);
      const people=data.filter(row=>row.tags.some(t=>t.key===tag.key&&t.cell.state==='known'&&t.cell.value===true))
        .map(row=>value.knowledge.identity_fields.map(key=>row.record.cells.find(c=>c.field_id===key)?.cell.value).join(' / '));
      show({tag,people});
    },'正在查找带有这个标签的用户…');
  }
  const filtered=libraries.map(value=>({value,tags:value.knowledge.catalogue.filter(t=>[t.label,value.knowledge.name].some(v=>v.toLowerCase().includes(q.trim().toLowerCase())))})).filter(item=>item.tags.length);
  return <section className="mp-panel">
    <div className="mp-between"><h2>标签知识库</h2><input type="search" aria-label="搜索资料或标签" placeholder="搜索资料或标签名称" value={q} onChange={e=>query(e.target.value)}/></div>
    <p>每批资料和业务标签会一起保存，供智能体查询。点击标签可查看对应的用户。</p>
    {!filtered.length&&!busy&&<div className="mp-quiet">{q?'当前列表中未找到对应标签。':<>还没有保存的标签，<a href={route('new')}>去创建画像</a></>}</div>}
    {filtered.map(({value,tags})=>{
      const k=value.knowledge,active=plans.some(p=>p.enabled&&p.payload.tag_knowledge_version?.id===k.version.id);
      return <article key={k.version.id} className="mp-library">
        <div className="mp-between"><strong>{k.name}{value.head.archived?'（已归档）':''}</strong><span>第 {k.version.revision} 版 · {k.consumer_count} 人 · {localTime(k.created_at)}</span></div>
        <div className="mp-inline">{tags.map(t=><button className="mp-pill" key={t.key} disabled={value.head.archived} onClick={()=>lookup(value,t)}>{t.label} · {t.counts.matched} 人</button>)}</div>
        <div className="mp-inline">
          {!value.head.archived&&<button className="text-button" onClick={()=>perform(async service=>done(await service.generate(value)))}>用这批标签生成画像</button>}
          {!value.head.archived&&<button className="text-button" onClick={()=>perform(async service=>target(await service.generate(value)))}>生成画像并圈选受众</button>}
          {active?<a className="text-button"  href={route('plans')}>暂停定时更新后可修改或归档</a>:<>
            {!value.head.archived&&<a className="text-button" href={route('edit',k.version.id)}>修改标签</a>}
            <button className="text-button" onClick={()=>ask(value)}>{value.head.archived?'恢复使用':'归档'}</button></>}
        </div>
      </article>;
    })}
    {inspected&&<Modal title={inspected.tag.label} onClose={()=>show(undefined)}><div className="mp-form">
      <strong>{inspected.people.length} 人符合 · {inspected.tag.counts.unmatched} 人不符合 · {inspected.tag.counts.unknown} 人资料不足</strong>
      <div className="mp-chips">{inspected.people.map((p,i)=><span key={i}>{p}</span>)}</div>
    </div></Modal>}
    {confirm&&<Modal title={confirm.head.archived?'恢复这批标签？':'归档这批标签？'} onClose={()=>ask(undefined)}><div className="mp-form">
      <strong>{confirm.knowledge.name}</strong><p>{confirm.head.archived?'恢复后，智能体可以再次查询这批标签。':'归档后不再用于查询或创建新画像，已有画像仍可查看。'}</p>
      <div className="mp-actions"><button className="button secondary" onClick={()=>ask(undefined)}>取消</button>
        <button className="button primary" onClick={()=>{ask(undefined);perform(async service=>{await service.archive(confirm);await refresh(service);});}}>确认{confirm.head.archived?'恢复':'归档'}</button></div>
    </div></Modal>}
  </section>;
}

export const planFor=(plans:ProfilePlan[],input:ProfileInput)=>plans.find(p=>p.payload.tag_knowledge_version?.id===input.tag_knowledge_version?.id&&!p.payload.behavior_versions.length);
const weekdays=['一','二','三','四','五','六','日'];
const when=(s:ProfileSchedule)=>(s.frequency==='weekly'?'每周'+s.weekdays?.map(n=>weekdays[n-1]).join('、'):s.frequency==='daily'?'每天':'每小时')+' '+s.local_time;
export type ScheduleChoice={input:ProfileInput;name:string;key:string;plan?:ProfilePlan};
export function ScheduleEditor({choice,close,save}:{choice:ScheduleChoice;close:()=>void;save:(value:ProfileSchedule)=>void}){
  const previous=choice.input.schedule;
  const [period,choose]=useState<'daily'|'weekly'>(previous.frequency==='weekly'?'weekly':'daily');
  const [time,change]=useState(previous.local_time||'09:00');
  const [days,pick]=useState(previous.weekdays||[1]);
  return <Modal title={choice.plan?'修改定时更新':'设置定时更新'} onClose={close}>
    <form className="mp-form" onSubmit={e=>{e.preventDefault();save({frequency:period,local_time:time,time_zone:'Asia/Shanghai',...(period==='weekly'?{weekdays:[...days].sort()}:{} )});}}>
      <strong>{choice.name}</strong>
      <label>更新频率<select value={period} onChange={e=>choose(e.target.value as typeof period)}><option value="daily">每天</option><option value="weekly">每周</option></select></label>
      {period==='weekly'&&<div className="mp-inline">{weekdays.map((day,i)=><label className="mp-check" key={day}><input type="checkbox" checked={days.includes(i+1)} onChange={e=>pick(e.target.checked?[...days,i+1]:days.filter(d=>d!==i+1))}/>周{day}</label>)}</div>}
      <label>更新时间（北京时间）<input required type="time" value={time} onChange={e=>change(e.target.value)}/></label>
      <p>{!choice.plan?'开启后先立即生成一次。':''}每次只按本批资料和标签重算画像。新增用户或消费信息需重新导入并生成画像。</p>
      <div className="mp-actions"><button type="button" className="button secondary" onClick={close}>取消</button>
        <button className="button primary" disabled={!time||period==='weekly'&&!days.length}>{choice.plan?'保存修改':'开启定时更新'}</button></div>
    </form>
  </Modal>;
}

export function Plans({plans,route,perform,refresh,busy,open,advanced}:Common&{open:(plan:ProfilePlan,name:string)=>void;advanced:string}){
  const [names,setNames]=useState<Record<string,{name:string;current:boolean}>>({});
  useEffect(()=>{
    if(!plans.length)return;
    perform(async service=>{
      const all=await Promise.all(plans.map(async p=>{
        const version=p.payload.tag_knowledge_version;
        if(!version)return [p.id,{name:'行为画像',current:true}] as const;
        const value=await service.library(version.id);
        return [p.id,{name:value.knowledge.name+' · 第 '+version.revision+' 版',current:!value.head.archived&&value.head.current_version.id===version.id}] as const;
      }));
      setNames(Object.fromEntries(all));
    },'正在核对更新计划…');
  },[plans]);
  return <section className="mp-panel">
    <div className="mp-between"><h2>定时更新</h2><button className="text-button" onClick={()=>perform(refresh)}>刷新状态</button></div>
    <p>计划仅重算所选批次，需保持本地服务运行。文件内容有变化时请重新导入。</p>
    {!plans.length&&!busy&&<div className="mp-quiet">暂未开启定时更新。<a href={route('history')}>打开一份画像</a>，点击「设置定时更新」。</div>}
    {plans.map(p=>{
      const s=p.payload.schedule,editable=!p.payload.behavior_versions.length&&['daily','weekly'].includes(s.frequency)&&s.time_zone==='Asia/Shanghai';
      const name=names[p.id]?.name||'用户画像',outdated=names[p.id]?.current===false;
      return <article key={p.id} className="mp-library">
        <div className="mp-between"><strong>{name}</strong><span>{!p.enabled?'已暂停':p.status==='running'?'正在更新':p.status==='needs_attention'?'更新失败':'已开启'}</span></div>
        <p>{when(s)} · {s.time_zone==='Asia/Shanghai'?'北京时间':s.time_zone}{p.enabled&&p.next_due_at?' · 下次更新 '+localTime(p.next_due_at):''}</p>
        {p.last_error&&<p role="alert">{p.last_error.problem.detail}</p>}
        {outdated&&<p>原标签已更新或归档，请使用最新标签重新生成画像并设置计划。</p>}
        <div className="mp-inline">
          {p.latest_profile&&<a href={route('result',p.latest_profile.id)} className="text-button">查看最新画像</a>}
          {editable&&!outdated&&<button className="text-button" onClick={()=>open(p,name)}>修改时间</button>}
          {!editable&&<a className="text-button" href={advanced+'&panel=profiles'}>查看高级计划</a>}
          {(!outdated||p.enabled)&&<button className="text-button" onClick={()=>perform(async service=>{await service.control(p,p.enabled?'pause':'resume');await refresh(service);})}>{p.enabled?'暂停更新':'恢复更新'}</button>}
        </div>
      </article>;
    })}
  </section>;
}
