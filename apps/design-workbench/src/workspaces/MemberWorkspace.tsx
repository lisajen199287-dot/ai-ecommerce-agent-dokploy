import {useEffect,useMemo,useRef,useState} from 'react';
import {ArrowRight,CheckCircle2,Clock3,FileSpreadsheet,Plus,UsersRound} from 'lucide-react';
import {PageHeader,Modal} from '../components/Shared';
import {connect,type Context,type HistoryItem} from '../integration-service';
import type {TagKnowledge} from '../local-tag-knowledge';
import type {ProfilePlan,ProfileInput} from '../local-profiles';
import {memberService,currentLibrary,rulesOf,type MemberReport,type MemberService} from '../member-service';
import {currencyWarning,customers,describe,estimate,localTime,memberRoute,oneRule,sourceName,suggestions,validateRule,type MemberRule,type CustomerData,type Member} from '../member-model';
import {RuleEditor,People,usableFields} from './MemberDetails';
import {Knowledge,Plans,ScheduleEditor,planFor,type ScheduleChoice} from './MemberMaintenance';
import '../member.css';

const views=[['new','创建画像'],['history','画像记录'],['library','标签知识库'],['plans','定时更新']];
const storedSpace=()=>{try{return sessionStorage.getItem('aiec-local-workspace')||'';}catch{return '';}};
const message=(e:unknown)=>e instanceof Error?e.message:'操作未完成，请重试。';
type Task=(api:MemberService)=>Promise<void>;
export type Perform=(action:Task,label?:string)=>void;

// Keep unfinished rule selections in this workspace only, never in browser storage.
type Drafts=Map<string,{rules:MemberRule[];selected:string[]}>;
export default function MemberWorkspace({params}:{params:URLSearchParams}){
  const [drafts]=useState<Drafts>(()=>new Map());
  return <MemberView key={params.toString()} params={params} drafts={drafts}/>;
}

function MemberView({params,drafts}:{params:URLSearchParams;drafts:Drafts}){
  const requested=params.get('workspace')||'',sourceId=params.get('source')||'',result=params.get('result')||'';
  const view=params.get('view')||'new';
  const [ctx,context]=useState<Context>(),[busy,status]=useState('正在读取用户资料…'),[error,warn]=useState('');
  const api=useRef<MemberService|null>(null),epoch=useRef(0),working=useRef(false);
  const [data,setData]=useState<CustomerData>(),[history,batches]=useState<HistoryItem[]>([]),[cursor,more]=useState('');
  const [report,show]=useState<MemberReport>(),[prior,edit]=useState<TagKnowledge>(),[plans,setPlans]=useState<ProfilePlan[]>([]);
  const [libraries,catalogue]=useState<TagKnowledge[]>([]),[choose,switchData]=useState(false),[schedule,configure]=useState<ScheduleChoice>();
  const [reload,retry]=useState(0);
  const space=ctx?.workspace||requested,source=report?.sourceId||data?.snapshot.version.id||sourceId;
  const draftKey=[space,source,prior?.knowledge.version.id||''].join('/');
  const route=(name:string,id='')=>memberRoute(space,source,name,id);
  const integration='#/ads/integration?workspace='+space;
  const advanced='#/ads/profiles?run=local&workspace='+space;
  const active=view==='result'?'history':view==='edit'?'new':view;
  async function list(service:MemberService,kind:'sources'|'history',next=''){
    const page=await service.batches(kind,next);
    batches(old=>next?[...old,...page.items]:page.items);
    more(page.page.next_cursor||'');
    return page.items;
  }
  async function loadLibrary(service:MemberService,next=''){
    const page=await service.libraries(next);
    catalogue(old=>next?[...old,...page.items]:page.items);
    more(page.page.next_cursor||'');
  }
  useEffect(()=>{
    const ticket=++epoch.current;
    const check=()=>{if(epoch.current!==ticket)throw new Error('页面已切换');};
    working.current=true;
    warn('');status('正在读取数据…');
    void (async()=>{
      const c=await connect(requested||storedSpace());
      check();
      if(requested&&requested!==c.workspace)throw new Error('当前经营空间无法读取这份资料。请从多维数据整合重新选择。');
      try{sessionStorage.setItem('aiec-local-session',JSON.stringify(c.session));sessionStorage.setItem('aiec-local-workspace',c.workspace);}catch{}
      context(c);
      const service=memberService(c,check,status);
      api.current=service;
      if(view==='result'){
        const value=await service.report(result);
        if(!value){location.hash='#/ads/profiles?run=local&panel=profiles&workspace='+c.workspace+'&dataset='+encodeURIComponent(result);return;}
        show(value);setPlans(await service.plans());
      }else if(view==='history'){await list(service,'history');}
      else if(view==='library'){await loadLibrary(service);setPlans(await service.plans());}
      else if(view==='plans'){setPlans(await service.plans());}
      else if(view==='edit'){
        const value=await service.library(result);
        if(!currentLibrary(value))throw new Error('该标签已更新或归档，请到标签知识库选择最新的一份。');
        const items=await service.plans();
        if(items.some(p=>p.enabled&&p.payload.tag_knowledge_version?.id===result))throw new Error('这份资料有定时更新，请先在「定时更新」暂停，再修改标签。');
        edit(value);setData(await service.original(value));
      }else{
        const id=sourceId||(await list(service,'sources'))[0]?.version.id;
        if(id)setData(await service.source(id));
      }
    })().catch(e=>{if(epoch.current===ticket)warn(message(e));}).finally(()=>{if(epoch.current===ticket){working.current=false;status('');}});
    return ()=>{epoch.current++;api.current=null;};
  },[requested,sourceId,view,result,reload]);
  const perform:Perform=(task,label='正在处理…')=>{
    const service=api.current,ticket=epoch.current;
    if(!service||working.current)return;
    working.current=true;
    warn('');status(label);
    void task(service).catch(e=>{if(epoch.current===ticket){switchData(false);configure(undefined);warn(message(e));}})
      .finally(()=>{if(epoch.current===ticket){working.current=false;status('');}});
  };
  function pick(){perform(async service=>{await list(service,'sources');switchData(true);},'正在查找可用资料…');}
  const openResult=(id:string)=>{location.hash=route('result',id);};
  const newChoice=(input:ProfileInput,name:string,plan?:ProfilePlan)=>configure({input,name,plan,key:crypto.randomUUID()});
  const openSchedule=(plan:ProfilePlan,name:string)=>newChoice(plan.payload,name,plan);
  const refreshPlans=async(service:MemberService)=>setPlans(await service.plans());
  const next=cursor&&<button className="text-button" onClick={()=>perform(async service=>{if(view==='library')await loadLibrary(service,cursor);else await list(service,view==='history'?'history':'sources',cursor);})}>加载更多</button>;
  const entries=history.map(item=><div className="mp-entry" key={item.version.id}>
    <div><strong>{sourceName(item.name)}</strong><p>{item.accepted_count.value} 人 · {localTime(item.asOf)}</p></div>
    {choose&&source===item.version.id?<span>当前资料</span>:<a className="text-button" href={choose?memberRoute(space,item.version.id):route('result',item.version.id)}>{choose?'使用这份资料':'查看画像'}<ArrowRight size={15}/></a>}
  </div>);
  return <section className="mp">
    <PageHeader title="用户画像建模" description="根据会员资料给用户打标签，了解每个人的特点，方便后续筛选广告受众。"
      action={ctx&&ctx.session.workspaces.length>1?<select aria-label="经营空间" value={space} disabled={!!busy} onChange={e=>{location.hash=memberRoute(e.target.value,'');}}>
        {ctx.session.workspaces.map(w=><option key={w.id} value={w.id}>{w.name}</option>)}</select>:undefined}/>
    <nav inert={!!busy} className="mp-tabs" aria-label="用户画像建模">{views.map(([key,title])=><a key={key} href={route(key)} aria-current={active===key?'page':undefined}>{title}</a>)}</nav>
    {error&&<div className="mp-error mp-between" role="alert"><span>{error}</span><div className="mp-inline"><button className="text-button" onClick={()=>{warn('');if(!data&&!report)retry(r=>r+1);}}> {data||report?'知道了':'重新读取'}</button>
      {view==='new'&&<a className="text-button" href={integration}>去整合资料</a>}</div></div>}
    {busy&&<div role="status" className="mp-working">{busy}</div>}
    <div inert={!!busy}>
      {active==='new'&&(data?<Builder key={draftKey} drafts={drafts} draftKey={draftKey} data={data} prior={prior} pick={pick} integration={integration} perform={perform} done={openResult} advanced={advanced}/>
        :!busy&&!error&&<div className="mp-panel mp-empty"><UsersRound/><h2>先准备一份用户资料</h2><p>到多维数据整合导入会员表，至少包含用户 ID 和一项可用信息，例如会员等级或城市。</p><a href={integration} className="button primary">去导入用户资料</a></div>)}
      {view==='history'&&<section className="mp-panel"><h2>已生成的画像</h2><p>按生成时间查看每批用户的标签和详情。</p>
        {entries}{next}{!history.length&&!busy&&!error&&<div className="mp-quiet">还没有画像，<a href={route('new')}>去创建第一批画像</a></div>}</section>}
      {view==='library'&&<Knowledge target={id=>{location.hash='#/ads/audiences?run=local&workspace='+space+'&profile='+id;}} libraries={libraries} plans={plans} route={route} perform={perform} done={openResult} refresh={loadLibrary} busy={!!busy}/>}
      {view==='library'&&next}
      {view==='plans'&&<Plans plans={plans} perform={perform} open={openSchedule} refresh={refreshPlans} route={route} busy={!!busy} advanced={advanced}/>}
      {report&&<Result report={report} route={route} space={space} schedule={()=>newChoice(report.input,sourceName(report.snapshot.name),planFor(plans,report.input))} plan={planFor(plans,report.input)}/>}
      {!busy&&<details className="mp-tools"><summary>高级工具</summary>
        <div className="mp-inline"><a href={advanced+'&panel=tags'+(source?'&source='+source:'')}>组合标签规则</a><a href={advanced+'&panel=knowledge'}>手动导入标签</a><a href={advanced+'&panel=profiles'}>结合行为明细分析</a><a href="#/ads/profiles?run=preview">查看示例</a></div>
      </details>}
    </div>
    {choose&&<Modal title="更换用户资料" onClose={()=>switchData(false)}><div className="mp-form">
      <p>来自多维数据整合。更换后，将按新资料重新推荐标签。</p>{entries}{next}<a className="text-button" href={integration}>导入新的用户资料</a></div></Modal>}
    {schedule&&<ScheduleEditor choice={schedule} close={()=>configure(undefined)} save={value=>{
      configure(undefined);perform(async service=>{await service.schedule(schedule.input,value,schedule.key,schedule.plan);await refreshPlans(service);location.hash=route('plans');},'正在保存更新计划…');
    }}/>}
  </section>;
}

function Builder({drafts,draftKey,data,prior,pick,integration,perform,done,advanced}:{drafts:Drafts;draftKey:string;data:CustomerData;prior?:TagKnowledge;pick:()=>void;integration:string;perform:Perform;done:(id:string)=>void;advanced:string}){
  const {fields,version,name}=data.snapshot;
  const members=useMemo(()=>customers(data),[data]);
  const [rules,setRules]=useState(()=>drafts.get(draftKey)?.rules??(prior?rulesOf(prior):suggestions(data)));
  const [selected,select]=useState(()=>drafts.get(draftKey)?.selected??rules.map(r=>r.key));
  useEffect(()=>{drafts.set(draftKey,{rules,selected});},[draftKey,drafts,rules,selected]);
  const [editing,edit]=useState<MemberRule>(),[preview,inspect]=useState<{title:string;rows:Member[]}>(),[confirm,ask]=useState(false);
  const [published,preserve]=useState<TagKnowledge>();
  const id=useRef(crypto.randomUUID());
  const chosen=rules.filter(r=>selected.includes(r.key));
  const options=usableFields(fields).filter(f=>!data.keys.includes(f.id));
  const validation=chosen.map(r=>validateRule(r,fields,rules)||currencyWarning(r,fields,members)).find(Boolean);
  const hits=useMemo(()=>rules.map(r=>validateRule(r,fields,[]) ? [] : estimate(r,members,fields)),[rules,members,fields]);
  const toggle=(r:MemberRule)=>select(old=>old.includes(r.key)?old.filter(k=>k!==r.key):[...old,r.key]);
  const add=<button className="text-button" disabled={!options.length||rules.length>=100||!!published} onClick={()=>edit(oneRule('custom-'+crypto.randomUUID(),'',options[0].id,''))}><Plus size={16}/>添加标签</button>;
  function submit(){
    ask(false);
    perform(async service=>{
      const value=published||await service.publish(data,chosen,id.current,prior);
      preserve(value);
      const profile=await service.generate(value);
      drafts.delete(draftKey);
      done(profile);
    },'正在计算标签…');
  }
  return <>
    <div className="mp-panel mp-between mp-source">
      <div className="mp-inline"><span className="mp-icon"><FileSpreadsheet size={20}/></span><div><strong>{sourceName(name)}</strong><p>来自多维数据整合 · {members.length} 位用户</p></div></div>
      <div className="mp-inline"><button className="text-button" onClick={()=>inspect({title:'用户资料 · '+members.length+' 人',rows:members})}>预览资料</button>
        {!prior&&<button className="text-button" onClick={pick}>更换资料</button>}<a className="text-button" href={integration+'&result='+version.id}>返回整合结果</a></div>
    </div>
    <section className="mp-panel mp-rules">
      <div className="mp-between"><h2>{prior?'修改业务标签':'选择要打的标签'}</h2>{add}</div>
      <p>{prior?'生成后将更新标签知识库，之前的画像仍可在画像记录中查看。':'已根据资料推荐标签。勾选要用的标签，点击人数查看名单，点击编辑修改条件。'}</p>
      {!!rules.length&&<div className="mp-rule-head"><span>标签名称</span><span>判断条件</span><span>预计人数</span><span/></div>}
      {rules.map((r,i)=><div className={'mp-rule'+(selected.includes(r.key)?'':' mp-off')} key={r.key}>
        <label><input type="checkbox" checked={selected.includes(r.key)} disabled={!!published} onChange={()=>toggle(r)}/>{r.label}</label>
        <span>{describe(r,fields)}</span>
        <button className="text-button" aria-label={'查看'+r.label+'的 '+hits[i].length+' 人'} onClick={()=>inspect({title:r.label+' · '+hits[i].length+' 人',rows:hits[i]})}>{hits[i].length} 人</button>
        {r.conditions.groups.length===1&&!r.conditions.groups[0].conditions.some(c=>c.negated||c.operator==='in'||!usableFields(fields).some(f=>f.id===c.field))
          ?<button className="text-button" disabled={!!published} aria-label={'编辑'+r.label} onClick={()=>edit(r)}>编辑</button>
          :<a className="text-button" href={advanced+'&panel=tags&source='+version.id}>高级</a>}
      </div>)}
      {!rules.length&&<div className="mp-quiet">{!options.length?'没有可用于分类的字段。请回到多维数据整合，补充会员等级、城市等信息。':'点击「添加标签」，选择字段并设置条件，例如城市等于杭州。'}</div>}
      <div className="mp-between mp-submit"><div><strong>{published?'标签已保存，可以继续生成画像':validation||(!chosen.length?'请至少选择一个标签':'已选 '+chosen.length+' 个标签 · 将为 '+members.length+' 位用户生成画像')}</strong>
        <p>每人一份画像，用户资料和所选标签会保存到标签知识库。</p></div>
        <button className="button primary" disabled={!members.length||!chosen.length||!!validation} onClick={()=>published?submit():ask(true)}>{published?'继续生成画像':'生成用户画像'}<ArrowRight size={16}/></button></div>
    </section>
    {preview&&<Modal wide title={preview.title} onClose={()=>inspect(undefined)}><People fields={fields} keys={data.keys} members={preview.rows}/></Modal>}
    {editing&&<RuleEditor initial={editing} fields={fields} members={members} rules={rules} close={()=>edit(undefined)} save={r=>{
      setRules(old=>old.some(x=>x.key===r.key)?old.map(x=>x.key===r.key?r:x):[...old,r]);
      if(!selected.includes(r.key))toggle(r);
      edit(undefined);
    }}/>}
    {confirm&&<Modal title="确认生成用户画像" onClose={()=>ask(false)}><div className="mp-form">
      <strong>{sourceName(name)} · {members.length} 位用户</strong><div className="mp-chips">{chosen.map(r=><span key={r.key}>{r.label}</span>)}</div>
      <p>仅限公开或虚构的测试资料。确认后会{prior?'更新':'保存'}本地标签知识库并生成画像，不会投放广告。</p>
      <div className="mp-actions"><button className="button secondary" onClick={()=>ask(false)}>返回修改</button><button className="button primary" onClick={submit}>确认是测试资料并生成</button></div>
    </div></Modal>}
  </>;
}

function Result({report,route,space,schedule,plan}:{report:MemberReport;route:(name:string,id?:string)=>string;space:string;schedule:()=>void;plan?:ProfilePlan}){
  const {value,members,quality,snapshot,fields}=report;
  const rules=rulesOf(value);
  const audience='#/ads/audiences?run=local&workspace='+space+'&profile='+snapshot.version.id;
  return <section className="mp-panel">
    <div className="mp-between"><div><h2><CheckCircle2 size={20}/>已生成 {members.length} 份用户画像</h2>
      <p>{sourceName(snapshot.name)} · {localTime(quality.processed_at)}</p></div>
      <div className="mp-inline">{currentLibrary(value)&&<button className="button secondary" onClick={schedule}><Clock3 size={15}/>{plan?'修改定时更新':'设置定时更新'}</button>}
        <a href={audience} className="button primary">圈选核心受众<ArrowRight size={16}/></a></div></div>
    <div className="mp-summary">{members.filter(p=>p.matches.length>0).length} 人获得标签，共使用 {rules.length} 个标签。点击用户可查看每个标签的判断依据。
      {quality.failed_count>0&&<p>{quality.failed_count} 人未生成画像，请核对用户 ID。</p>}</div>
    <People members={members} keys={value.knowledge.identity_fields} fields={fields} rules={rules} result/>
    <div className="mp-between mp-foot"><span>已保存到标签知识库 · 第 {value.knowledge.version.revision} 版</span>
      <div className="mp-inline">{currentLibrary(value)&&<a className="text-button" href={plan?.enabled?route('plans'):route('edit',value.knowledge.version.id)}>{plan?.enabled?'管理更新计划':'调整标签并重新生成'}</a>}
        <a className="text-button" href={route('library')}>查看标签知识库</a></div>
    </div>
  </section>;
}
