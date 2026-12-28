import {useEffect,useRef,useState} from 'react';
import {Inbox,Plus,RefreshCw} from 'lucide-react';
import {PageHeader} from '../components/Shared';
import {connect,type Context} from '../integration-service';
import {identity} from '../growth-model';
import {matchRule,localTime} from '../member-model';
import type {LookSource} from '../local-lookalike';
import type {TargetSource} from '../targeting-model';
import {scenarioService,type SceneService,type Inventory,type Preview,type Notice} from '../scene-service';
import {newDraft,exampleProduct,exampleEvents,fromRule,suggestion,showCountry,contextName,type Draft,type Event,type Rule} from '../scene-model';
import {Settings,ActionEditor,Trail} from './SceneEditor';
import {SceneResult,Receipts} from './SceneResult';
import '../member.css';
import '../growth.css';
import '../scene-targeting.css';

const top=()=>requestAnimationFrame(()=>window.scrollTo({top:0,behavior:'instant'}));
const fault=(e:unknown)=>e instanceof Error?e.message:'操作未完成，请重试。';
const blank={audience:'',filter:null,audienceName:'全部会员'};
function path(space:string,page='new',extra:Record<string,string>={}){
  return '#/ads/scenarios?'+new URLSearchParams({run:'local',workspace:space,...(page!=='new'?{view:page}:{}),...extra});
}
export default function SceneTargeting({params}:{params:URLSearchParams}){
  const [ctx,open]=useState<Context>(),[inventory,fill]=useState<Inventory>(),[profile,setProfile]=useState<TargetSource>();
  const [d,set]=useState<Draft>(()=>newDraft()),[prior,setRule]=useState<Rule>(),[events,rows]=useState<Event[]>([]);
  const [preview,show]=useState<Preview>(),[stage,step]=useState(0),[changed,dirty]=useState(false);
  const [busy,status]=useState('正在读取会员和场景…'),[error,warn]=useState('');
  const submissions=useRef(new Map<string,string>());
  const [retry,reset]=useState(0),epoch=useRef(0),lock=useRef(false);
  const view=params.get('view')||'new',record=params.get('record')||'',requested=params.get('workspace')||'';
  const space=ctx?.workspace||requested,source=inventory?.sources.find(s=>s.version.id===profile?.snapshot.version.id);
  const active=inventory?.rules.filter(r=>r.current)||[];
  const notices=inventory?.notices||[],own=notices.filter(n=>n.evaluation_version.id===preview?.value.version.id);
  const go=(page='new',extra:Record<string,string>={})=>{location.hash=path(space,page,extra);};
  const change=(values:Partial<Draft>)=>{set(old=>({...old,...values}));warn('');if(!stage&&events.length)dirty(true);};
  function complete(ticket:number){
    if(ticket===epoch.current){lock.current=false;status('');}
  }
  function failed(ticket:number,e:unknown){
    if(ticket===epoch.current){warn(fault(e));top();}
  }
  const client=(c:Context,ticket:number)=>scenarioService(c,()=>{if(ticket!==epoch.current)throw new Error('已切换页面');},status);
  function run(label:string,task:(api:SceneService)=>Promise<void>){
    if(!ctx||lock.current)return;
    lock.current=true;
    const ticket=++epoch.current;
    status(label);warn('');
    task(client(ctx,ticket)).catch(e=>failed(ticket,e)).finally(()=>complete(ticket));
  }
  async function load(c:Context,ticket:number){
    const api=client(c,ticket);
    const data=await api.inventory();
    fill(data);
    if(view==='history'&&record){
      const result=await api.open(record);
      show(result);step(2);top();return;
    }
    if(view!=='new'||!data.sources.length)return;
    const id=params.get('rule'),audience=params.get('audience');
    const rule=id?data.rules.find(r=>r.current&&r.version.id===id):undefined;
    if(id&&!rule)throw new Error('这个场景已有新版本，请打开「我的场景」选择最新设置。');
    const selected=rule?.definition.scene.profile_version?.id||params.get('profile')||data.targets.find(t=>t.version.id===audience)?.profile_id;
    const p=selected?data.sources.find(s=>s.version.id===selected):data.sources[0];
    if(!p)throw new Error('找不到原会员画像，请在「用户画像建模」中重新生成。');
    const info=await api.profile(p.version.id);setProfile(info);
    if(rule){
      set(fromRule(rule));setRule(rule);
      if(params.get('test')==='1'&&info.current)step(1);
    }else if(audience){
      const saved=await api.audience(audience,p);
      set(old=>({...old,...saved}));
    }
  }
  useEffect(()=>{
    const ticket=++epoch.current;lock.current=true;
    warn('');status('正在读取会员和场景…');
    connect(requested||sessionStorage.getItem('aiec-local-workspace')||'').then(async c=>{
      if(ticket!==epoch.current)return;
      open(c);
      if(requested&&c.workspace!==requested)throw new Error('该经营空间不可用，请切换空间。');
      sessionStorage.setItem('aiec-local-workspace',c.workspace);
      await load(c,ticket);
    }).catch(e=>failed(ticket,e)).finally(()=>complete(ticket));
    return ()=>{epoch.current++;};
  },[retry]);
  const update=(list:Notice[])=>fill(data=>data?{...data,notices:list}:data);
  const pending=(view==='inbox'?notices:own).filter(n=>['queued','sending','querying'].includes(n.state));
  useEffect(()=>{
    if(!ctx||busy||!pending.length)return;
    const ticket=epoch.current;
    const interval=pending.every(n=>n.scheduled_at&&Date.parse(n.scheduled_at)>Date.now()+10000)?8000:1200;
    let active=true;
    const timer=window.setTimeout(()=>{
      client(ctx,ticket).notices().then(v=>{if(active)update(v);}).catch(e=>{if(active)failed(ticket,e);});
    },interval);
    return ()=>{active=false;window.clearTimeout(timer);};
  },[ctx,busy,inventory,preview]);
  const byId=(id:string)=>inventory!.sources.find(s=>s.version.id===id)!;
  function select(id:string){
    run('正在读取所选画像…',async api=>{
      const next=await api.profile(id);
      setProfile(next);change(blank);rows([]);dirty(false);
    });
  }
  function audience(id:string){
    if(!profile||!source)return;
    if(id.startsWith('package:'))run('正在核对定向条件…',async api=>change(await api.audience(id.slice(8),source)));
    else if(id.startsWith('tag:')){
      const field=profile.tags.find(t=>t.id===id.slice(4))!;
      change({audience:id,audienceName:field.label,filter:{combine:'and',missing:'unknown',groups:[{combine:'and',conditions:[{field:field.id,operator:'eq',value:true,negated:false}]}]}});
    }else change(blank);
  }
  const people=profile?.people||[];
  const included=people.filter(person=>!d.filter||matchRule(d.filter,person,profile!.fields)===true);
  const pool=new Set(included);
  const ids=[...included,...people.filter(p=>!pool.has(p))].map(p=>identity(p,profile!.keys));
  const headers=profile?.keys.map(k=>profile.fields.find(f=>f.id===k)?.label||k)||[];
  const replace=(values:Event[])=>{rows(values);dirty(false);warn('');};
  const example=()=>{
    const sample={...d,...exampleProduct(d.kind),
      ...(d.kind==='custom'?{custom:d.custom||'准备周末露营',need:d.need||'可能在寻找轻便易收纳的装备'}:{})};
    const previous=suggestion(d);
    change({...sample,...(d.headline===previous.headline?{headline:''}:{}),...(d.body===previous.body?{body:''}:{})});
  };
  function next(){
    if(!profile?.current){warn('标签已变更，请选择最新会员画像。');top();return;}
    const generated=suggestion(d);
    set({...d,headline:d.headline||generated.headline,body:d.body||generated.body});step(1);warn('');top();
  }
  function save(evaluate:boolean){
    if(!source||!inventory||!profile?.current)return;
    run('正在保存场景…',async api=>{
      const saved=await api.save(d,source,inventory.setup,submissions.current,prior);
      setRule(saved);
      if(!evaluate){go('rules');return;}
      const result=await api.preview(saved,source,events,inventory.setup);
      show(result);step(2);top();
    });
  }
  function send(){
    if(!preview)return;
    run('正在重新核对推送时机和会员状态…',async api=>{
      await api.send(preview.value);
      update(await api.notices());top();
    });
  }
  const control=(item:Notice,action:'cancel'|'query')=>run('正在更新测试回执…',async api=>update(await api.control(item,action)));
  const again=()=>{
    if(view==='history')go('history');
    else{step(1);show(undefined);warn('');top();}
  };
  const fresh=path(space);
  const contents=()=>{
    if(!inventory)return null;
    if(preview&&stage===2)return <SceneResult preview={preview} notices={own} control={control} history={view==='history'} back={again}
      send={send} inbox={path(space,'inbox')} fresh={fresh===location.hash?path(space,'new',{new:'1'}):fresh}/>;
    if(view==='rules')return <section className="mp-panel sc-stack">
      <div className="mp-between"><h2>已保存的场景</h2><a className="button primary" href={fresh}><Plus size={16}/>新建场景</a></div>
      {!active.length&&<p>这里还没有场景。选择商品、会员和触发条件，保存后就能重复使用。</p>}
      {active.map(r=><div key={r.version.id} className="mp-between sc-item">
        <div><strong>{r.name}</strong><p>{r.definition.scene.audience_name} · {r.definition.countries.map(showCountry).join('、')||'全部地区'} · {contextName(r.definition.contexts[0])}</p>
          <small>更新于 {localTime(r.created_at)} · 仅供测试</small></div>
        <div className="mp-inline"><a className="text-button" href={path(space,'new',{rule:r.version.id})}>编辑场景</a>
          <a className="button secondary" href={path(space,'new',{rule:r.version.id,test:'1'})}>测试行为</a></div>
      </div>)}</section>;
    if(view==='history')return <section className="mp-panel sc-stack"><h2>测试记录</h2>
      {!inventory.history.length&&<p>预览推送名单后，可以回到这里查看每一批行为的判断结果。</p>}
      {inventory.history.map(item=>{
        const n=notices.filter(m=>m.evaluation_version.id===item.version.id);
        return <div key={item.version.id} className="sc-item mp-between"><div><strong>{inventory.rules.find(r=>r.scenario_id===item.scenario_id)?.name||'场景测试'}</strong>
          <p>{localTime(item.created_at)} · 符合 {item.matched_count} 人 · {n.length?'本机收到 '+n.filter(m=>m.state==='acknowledged').length+' 条':'未试推'}</p>
        </div><a className="button secondary" href={path(space,'history',{record:item.version.id})}>查看结果</a></div>;
      })}</section>;
    if(view==='inbox')return <section className="mp-panel sc-stack">
      <div className="mp-between"><h2><Inbox size={18}/>测试收件箱</h2><button className="text-button" onClick={()=>run('正在读取回执…',async api=>update(await api.notices()))}><RefreshCw size={15}/>刷新</button></div>
      <p>{notices.length?'这里记录本机测试消息和回执，可取消仍在等待的提醒。':'还没有测试消息。预览名单后点击「试推到本机收件箱」。'}这里的接收记录不代表会员实际收到广告。</p>
      <Receipts notices={notices} control={control}/></section>;
    if(!inventory.sources.length)return <section className="mp-panel sc-stack"><h2>先准备一批会员画像</h2><p>将用户 ID 和会员标签关联后，才能判断哪些人在当前场景适合收到广告。</p>
      <div className="mp-inline"><a className="button primary" href={'#/ads/profiles?run=local&workspace='+space}>去用户画像建模</a><a className="text-button" href={'#/ads/integration?run=local&workspace='+space}>先导入会员资料</a></div></section>;
    if(!source||!profile)return !busy&&<div className="mp-panel"><FieldSelect options={inventory.sources} select={id=>select(byId(id).version.id)}/></div>;
    return <>{!profile.current&&<div role="alert" className="mp-error">当前画像的标签已更新或归档，请选择较新的画像。</div>}
      {stage===0?<Settings d={d} change={change} count={included.length} profile={profile} profiles={inventory.sources}
        targets={inventory.targets.filter(t=>t.profile_id===source.version.id)} next={next} editing={!!prior} example={example} select={select} audience={audience}/>
      :<ActionEditor d={d} count={included.length} change={change} back={()=>{step(0);warn('');top();}} ids={ids} keys={profile.keys} headers={headers} events={events}
        replace={replace} save={()=>save(false)} test={()=>save(true)} example={()=>replace(exampleEvents(d,ids))} dirty={changed}/>}</>;
  };
  return <section className="mp scene">
    <PageHeader title="场景化定向" description="选好商品和人群，结合时间、地点和近期行为，判断该给谁推广告、何时推。"
      action={ctx&&ctx.session.workspaces.length>1?<select aria-label="经营空间" disabled={!!busy} value={space} onChange={e=>{location.hash=path(e.target.value);}}>
        {ctx.session.workspaces.map(w=><option key={w.id} value={w.id}>{w.name}</option>)}</select>:undefined}/>
    <nav className="mp-tabs" aria-label="场景化定向">{([['new','新建场景'],['rules','我的场景'],['history','测试记录'],['inbox','测试收件箱']] as const).map(([v,title])=>
      <a key={v} href={v==='new'&&stage>0&&fresh===location.hash?path(space,'new',{new:'1'}):path(space,v)} aria-current={view===v?'page':undefined}>{v==='new'&&params.has('rule')?'编辑场景':title}</a>)}</nav>
    {view==='new'&&<Trail step={stage}/>}
    {busy&&<div className="mp-working" role="status">{busy}</div>}
    {error&&<div className="mp-error mp-between" role="alert"><span>{error}</span><button className="text-button" onClick={()=>{if(!inventory)reset(n=>n+1);else warn('');}}>{inventory?'知道了':'重新连接'}</button></div>}
    <div inert={!!busy}>{contents()}</div>
    <details className="mp-tools"><summary>高级管理</summary>
      <a href={'#/ads/scenarios?run=local&panel=advanced&workspace='+space}>多来源行为、模型预测与任务管理</a></details>
  </section>;
}
function FieldSelect({options,select}:{options:LookSource[];select:(id:string)=>void}){
  return <label>选择其他会员画像 <select value="" onChange={e=>select(e.target.value)}><option value="" disabled>请选择</option>
    {options.map((p,i)=><option value={p.version.id} key={p.version.id}>{p.name} · 第 {options.length-i} 批</option>)}</select></label>;
}
