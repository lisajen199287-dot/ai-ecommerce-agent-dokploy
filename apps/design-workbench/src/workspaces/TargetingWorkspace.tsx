import {useEffect,useRef,useState} from 'react';
import {ArrowRight,CheckCircle2,Copy,Download,FileJson,UsersRound} from 'lucide-react';
import {PageHeader,Modal} from '../components/Shared';
import {connect,type Context,type HistoryItem} from '../integration-service';
import {localTime,memberRoute,sourceName} from '../member-model';
import {decision,permittedMembers,fromRules,screen,selectionSummary,targetRoute,toRules,type TargetSource} from '../targeting-model';
import {apiPath,targetingService,type TargetingService,type SavedTarget,type TargetDetail,type OutputFormat} from '../targeting-service';
import type {PackageSetup,PackageValue} from '../local-packages';
import {Roster,TargetSelection,type TargetDraft} from './TargetSelection';
import '../member.css';
import '../targeting.css';

type Task=(service:TargetingService)=>Promise<void>;
type Drafts=Map<string,TargetDraft>;
type Confirm={draft:TargetDraft;setup:PackageSetup|null};
const storedSpace=()=>{try{return sessionStorage.getItem('aiec-local-workspace')||'';}catch{return '';}};
const explain=(err:unknown)=>err instanceof Error?err.message:'操作未完成，请重试。';
const allowed=(state:string)=>state==='ready'||state==='demo';
const fileReady=(item:SavedTarget)=>!!(item.outputs.csv||item.outputs.json);

export default function TargetingWorkspace({params}:{params:URLSearchParams}){
  const [drafts]=useState<Drafts>(()=>new Map());
  return <TargetView key={params.toString()} params={params} drafts={drafts}/>;
}

function TargetView({params,drafts}:{params:URLSearchParams;drafts:Drafts}){
  const requested=params.get('workspace')||'',profileId=params.get('profile')||'',version=params.get('version')||'';
  const view=params.get('view')||'new';
  const [ctx,setCtx]=useState<Context>(),[busy,status]=useState('正在读取用户画像…'),[error,warn]=useState('');
  const [source,setSource]=useState<TargetSource>(),[history,showHistory]=useState<HistoryItem[]>([]),[cursor,more]=useState('');
  const [saved,setSaved]=useState<SavedTarget[]>([]),[detail,setDetail]=useState<TargetDetail>();
  const [confirm,ask]=useState<Confirm>(),[setup,permission]=useState<PackageSetup|null>(null),[pick,choose]=useState(false);
  const [output,showApi]=useState<PackageValue>(),[notice,notify]=useState(''),[reload,retry]=useState(0);
  const active=useRef<TargetingService|null>(null),epoch=useRef(0),working=useRef(false);
  const space=ctx?.workspace||requested,profile=source?.snapshot.version.id||profileId;
  const draftKey=space+'/'+profile;
  const route=(name:string,id='',batch=profile)=>targetRoute(space,batch,name,id);
  const advanced=targetRoute(space,profile)+'&panel=rules';
  const permissions=targetRoute(space,profile)+'&panel=packages';
  const linkProfile=memberRoute(space,'',profile?'result':'history',profile);
  const isNew=view==='new';
  async function batches(service:TargetingService,after=''){
    const page=await service.batches(after);
    showHistory(previous=>after?[...previous,...page.items]:page.items);
    more(page.page.next_cursor||'');return page.items;
  }
  useEffect(()=>{
    const ticket=++epoch.current;
    const check=()=>{if(epoch.current!==ticket)throw new Error('页面已切换');};
    status('正在读取用户画像…');working.current=true;warn('');
    void (async()=>{
      const context=await connect(requested||storedSpace());
      check();
      if(requested&&requested!==context.workspace)throw new Error('当前经营空间与画像不一致，请从用户画像建模重新进入。');
      try{sessionStorage.setItem('aiec-local-session',JSON.stringify(context.session));sessionStorage.setItem('aiec-local-workspace',context.workspace);}catch{}
      setCtx(context);
      const service=targetingService(context,check,status);active.current=service;
      if(view==='saved'){setSaved(await service.list());return;}
      if(view==='detail'){
        const info=await service.detail(version);
        const src=await service.profile(info.saved.profile_id);
        setSource(src);setDetail(info);
        if(src.current)permission(await service.setup(info.saved.profile_id));
        return;
      }
      const id=profileId||(await batches(service))[0]?.version.id;
      if(id)setSource(await service.profile(id));
    })().catch(e=>{if(ticket===epoch.current)warn(explain(e));}).finally(()=>{if(ticket===epoch.current){status('');working.current=false;}});
    return ()=>{epoch.current++;active.current=null;};
  },[requested,profileId,view,version,reload]);
  function run(task:Task,label='正在处理…'){
    const service=active.current,ticket=epoch.current;
    if(!service||working.current)return;
    working.current=true;status(label);warn('');notify('');
    void task(service).catch(e=>{if(ticket===epoch.current){choose(false);warn(explain(e));}}).finally(()=>{
      if(ticket===epoch.current){working.current=false;status('');}
    });
  }
  function review(draft:TargetDraft){
    drafts.set(draftKey,draft);
    run(async service=>ask({draft,setup:await service.setup(profile)}),'正在检查这批资料能否导出…');
  }
  function create(form:Confirm,name:string){
    if(!source)return;
    const draft={...form.draft,name:name.trim()},rules=toRules(draft.selection);
    drafts.set(draftKey,draft);ask(undefined);
    run(async service=>{
      const {matched,unknown}=screen(source,rules);
      const access=decision(form.setup,matched,source.keys);
      const ref=await service.save(draft.id,draft.name,source,rules);
      await service.verify(ref,source,matched.map(p=>JSON.stringify(source.keys.map(k=>p.values[k]))),unknown.length);
      if(allowed(access.state)&&form.setup&&access.count){
        const permit=access.state==='demo'?(await service.permitDemo(form.setup)).permission_version:form.setup.permission!.version;
        await service.prepare(ref,profile,'csv',permit);
      }
      drafts.delete(draftKey);
      location.hash=route('detail',ref.id);
    },'正在保存定向包…');
  }
  function obtain(kind:OutputFormat|'api',demo=false){
    if(!detail||!source||!setup)return;
    run(async service=>{
      const permit=demo?(await service.permitDemo(setup)).permission_version:setup.permission?.version;
      if(!permit)throw new Error('请先核对导出权限。');
      if(detail.saved.matched===null)throw new Error('这份方案尚未完成名单核对，请用这些条件新建定向包。');
      const fmt=kind==='api'?(detail.saved.outputs.csv?'csv':'json'):kind;
      const pkg=await service.prepare(detail.saved.version,profile,fmt,permit,detail.saved.outputs[fmt]);
      const expected=demo?people?.matched:permitted?.allowed;
      const ids=expected?.map(person=>JSON.stringify(source.keys.map(k=>person.values[k]))).sort();
      const actual=pkg.members.map(m=>JSON.stringify(m.identity)).sort();
      if(JSON.stringify(ids)!==JSON.stringify(actual))throw new Error('可导出名单与页面预览不一致，请刷新并重新核对。');
      if(kind==='api')showApi(pkg);
      else if(!demo){await service.download(pkg,detail.saved.name);notify('已开始下载 '+pkg.eligible+' 人的 '+fmt.toUpperCase()+' 文件。');}
      setDetail({...detail,saved:{...detail.saved,outputs:{...detail.saved.outputs,[fmt]:pkg.version.id}}});
      if(demo)permission(await service.setup(profile));
    },'正在读取定向包…');
  }
  const profiles=history.map(item=><div className="mp-entry" key={item.version.id}><div><strong>{sourceName(item.name)}</strong>
    <p>{item.accepted_count.value} 人 · {localTime(item.asOf)}</p></div>
    {item.version.id===profile?<span>当前画像</span>:<a className="text-button" href={targetRoute(space,item.version.id)}>选择这批画像</a>}
  </div>);
  const rules=detail?.rule.definition.rules;
  const people=source&&rules?screen(source,rules):null;
  const verified=detail&&people&&detail.saved.matched===people.matched.length;
  const scope=source&&people?decision(verified?setup:null,people.matched,source.keys):null;
  const permitted=source&&people&&scope?.state==='ready'&&setup?permittedMembers(setup,people.matched,source.keys):null;
  const reuse=rules&&source?fromRules(rules,source.tags):null;
  return <section className="mp ta">
    <PageHeader title="核心受众定向" description="从用户画像中筛选想要触达的人，核对名单后生成定向包。"
      action={ctx&&ctx.session.workspaces.length>1?<select aria-label="经营空间" value={space} disabled={!!busy} onChange={e=>{location.hash=targetRoute(e.target.value);}}>
        {ctx.session.workspaces.map(w=><option key={w.id} value={w.id}>{w.name}</option>)}</select>:undefined}/>
    <nav className="mp-tabs" inert={!!busy} aria-label="核心受众定向">
      <a href={route('new')} aria-current={isNew?'page':undefined}>圈选受众</a>
      <a href={route('saved')} aria-current={!isNew?'page':undefined}>我的定向包</a>
    </nav>
    {error&&<div role="alert" className="mp-error mp-between"><span>{error}</span>
      <div className="mp-inline"><button className="text-button" onClick={()=>{warn('');retry(n=>n+1);}}>刷新</button>
      <a className="text-button" href={route('saved')}>查看已保存记录</a></div></div>}
    {busy&&<div className="mp-working" role="status">{busy}</div>}
    {notice&&<div className="mp-summary" role="status">{notice}</div>}
    <div inert={!!busy}>
      {isNew&&source&&<>
        <div className="mp-panel mp-source mp-between"><div className="mp-inline"><span className="mp-icon"><UsersRound size={20}/></span>
          <div><strong>{sourceName(source.snapshot.name)}</strong><p>{source.people.length} 位用户 · {source.tags.length} 个标签 · {localTime(source.when)}</p></div></div>
          <div className="mp-inline"><a className="text-button" href={linkProfile}>查看画像</a>
            <button className="text-button" onClick={()=>run(async service=>{await batches(service);choose(true);},'正在查找可用画像…')}>更换画像</button></div>
        </div>
        {!source.current?<div className="mp-panel mp-empty"><h2>这批画像的标签已更新或归档</h2>
          <p>请更换一批使用最新标签的画像，或回到标签知识库重新生成。</p>
          <a className="button primary" href={memberRoute(space,'','library')}>查看标签知识库</a></div>:
          <TargetSelection key={draftKey} source={source} initial={drafts.get(draftKey)} remember={draft=>drafts.set(draftKey,draft)} create={review}/>}
      </>}
      {isNew&&!source&&!busy&&!error&&<div className="mp-panel mp-empty"><UsersRound/><h2>先生成一批用户画像</h2>
        <p>先给用户打上标签，再到这里挑选符合推广目标的人。</p><a className="button primary" href={memberRoute(space,'')}>去生成用户画像</a></div>}
      {view==='saved'&&<section className="mp-panel"><div className="mp-between"><h2>我的定向包</h2><a className="button primary" href={route('new')}>新建定向包</a></div>
        {!busy&&!saved.length&&!error&&<div className="mp-quiet">还没有定向包。先圈选一批用户，保存后可在这里下载。</div>}
        {saved.map(item=><div className="mp-entry" key={item.version.id}><div><strong>{item.name}</strong>
          <p>{sourceName(item.profile_name)} · {item.matched===null?'待核对':'符合 '+item.matched+' 人'} · {localTime(item.created_at)}</p></div>
          <div className="mp-inline"><span className="ta-state">{fileReady(item)?'已生成文件':'已保存条件'}</span>
            <a className="text-button" href={route('detail',item.version.id,item.profile_id)}>查看定向包<ArrowRight size={15}/></a></div></div>)}
      </section>}
      {detail&&source&&people&&scope&&rules&&<section className="mp-panel">
        <div className="mp-between"><div><h2><CheckCircle2 size={20}/>{detail.saved.name}</h2>
          <p>{sourceName(source.snapshot.name)} · {localTime(detail.saved.created_at)}</p></div>
          <a className="text-button" href={route('saved')}>返回我的定向包</a></div>
        <div className="mp-summary">
          <strong>{selectionSummary(rules,source)}</strong>
          <p>共 {source.people.length} 人，符合 {people.matched.length} 人{people.unknown.length?'，另有 '+people.unknown.length+' 人资料不足':''}。
            {scope.state==='ready'?'可导出 '+scope.count+' 人。':''}</p>
        </div>
        <div className="mp-inline ta-files">
          {source.current&&scope.state==='ready'&&scope.count>0&&<>
            <button className="button primary" onClick={()=>obtain('csv')}><Download size={16}/>导出 CSV</button>
            <button className="button secondary" onClick={()=>obtain('json')}><FileJson size={16}/>导出 JSON</button>
            <button className="button secondary" onClick={()=>obtain('api')}>通过 API 获取</button>
          </>}
          {source.current&&scope.state==='demo'&&<button className="button primary" onClick={()=>obtain('csv',true)}>允许样例导出 24 小时并生成文件</button>}
          {source.current&&scope.state==='review'&&<a className="button secondary" href={permissions}>核对导出权限</a>}
          {source.current&&verified&&fileReady(detail.saved)&&scope.state==='ready'&&scope.count>0&&<a className="button secondary" href={'#/ads/lookalike?workspace='+encodeURIComponent(space)+'&audience='+detail.saved.version.id}>找相似用户</a>}
          {source.current&&verified&&<a className="button secondary" href={'#/ads/scenarios?run=local&workspace='+encodeURIComponent(space)+'&profile='+detail.saved.profile_id+'&audience='+detail.saved.version.id}>设置场景广告</a>}
          {source.current&&reuse&&<button className="text-button" onClick={()=>{drafts.set(draftKey,{selection:reuse,id:crypto.randomUUID(),name:''});location.hash=route('new');}}>用这些条件新建</button>}
        </div>
        <p>{!source.current?'本批标签已更新或归档，请使用最新画像重新圈选。':!verified?'这份方案尚未完成名单核对，请用这些条件新建定向包。':scope.reason}</p>
        {permitted&&setup?.permission&&<p>导出权限有效至 {localTime(setup.permission.expires_at)}。{setup.identity_fields?.[0]==='field_0'?'文件中的 field_0 对应用户 ID。':''}</p>}
        <Roster source={source} people={permitted?.allowed||people.matched} heading={permitted?'可导出名单':'符合条件的用户'}/>
        {permitted&&!!permitted.excluded.length&&<details className="mp-tools"><summary>查看未获导出权限的 {permitted.excluded.length} 人</summary>
          <Roster source={source} people={permitted.excluded} heading="未导出"/></details>}
        <div className="mp-foot"><a className="text-button" href={linkProfile}>查看来源画像</a></div>
      </section>}
      {!busy&&<details className="mp-tools"><summary>高级工具</summary><div className="mp-inline">
        <a href={advanced}>高级条件与历史版本</a><a href={permissions}>管理导出权限与任务</a><a href="#/ads/audiences?run=preview">查看设计示例</a>
      </div></details>}
    </div>
    {pick&&<Modal title="选择用户画像" onClose={()=>choose(false)}><div className="mp-form">
      <p>每次选择一批画像。相同文件可按生成时间区分，原先选择的条件会暂时保留。</p>
      {profiles}{cursor&&<button disabled={!!busy} className="text-button" onClick={()=>run(async service=>{await batches(service,cursor);})}>加载更多</button>}
      <a className="text-button" href={memberRoute(space,'')}>去生成新画像</a></div></Modal>}
    {confirm&&source&&<ConfirmTarget form={confirm} source={source} close={()=>ask(undefined)} submit={name=>create(confirm,name)}/>}
    {output&&<ApiDialog pkg={output} space={space} close={()=>showApi(undefined)}/>}
  </section>;
}

function ConfirmTarget({form,source,close,submit}:{form:Confirm;source:TargetSource;close:()=>void;submit:(name:string)=>void}){
  const [name,rename]=useState(form.draft.name);
  const rules=toRules(form.draft.selection),people=screen(source,rules);
  const scope=decision(form.setup,people.matched,source.keys);
  const exportable=allowed(scope.state)&&scope.count>0;
  const names=scope.state==='ready'&&form.setup?permittedMembers(form.setup,people.matched,source.keys).allowed:people.matched;
  return <Modal title="确认定向包" onClose={close}><form className="mp-form" onSubmit={e=>{e.preventDefault();if(name.trim())submit(name);}}>
    <label>定向包名称<input maxLength={100} value={name} onChange={e=>rename(e.target.value)} placeholder="例如，满 200 元的白银会员"/></label>
    <div><strong>{selectionSummary(rules,source)}</strong><p>符合 {people.matched.length} 人{exportable?'，将生成 '+scope.count+' 人的 CSV 文件。':'。'}</p></div>
    <div className="mp-chips">{names.slice(0,12).map((p,i)=><span key={i}>{p.id}</span>)}{names.length>12&&'等'}</div>
    <p>{scope.reason}</p>
    <div className="mp-actions"><button className="button secondary" type="button" onClick={close}>返回调整</button>
      <button className="button primary" disabled={!name.trim()}>{!exportable?'仅保存筛选方案':scope.state==='demo'?'确认并生成测试包':'确认生成定向包'}</button></div>
  </form></Modal>;
}

function ApiDialog({pkg,space,close}:{pkg:PackageValue;space:string;close:()=>void}){
  const url=new URL('./__aiec'+apiPath(space,pkg.version.id),location.href).href;
  const [label,set]=useState('复制接口地址');
  return <Modal title="通过 API 获取定向包" onClose={close}><div className="mp-form">
    <strong>GET · {pkg.eligible} 人{pkg.fixture_only?' · 仅供本地测试':''}</strong>
    <label>接口地址<textarea readOnly rows={4} value={url} onFocus={e=>e.target.select()}/></label>
    <p>调用方需在可访问本服务的环境中使用有效会话。请求头需要 X-AIEC-Local: 1 和 Authorization: Bearer &lt;会话令牌&gt;。返回的 data.members 包含可导出的用户 ID。</p>
    <p>复制地址不包含令牌。权限失效或撤回后，此地址将无法读取。当前没有连接外部广告平台。</p>
    <div className="mp-actions"><button className="button secondary" onClick={close}>关闭</button><button className="button primary" onClick={async()=>{
      try{await navigator.clipboard.writeText(url);set('已复制');}catch{set('请选中上方地址复制');}
    }} >{label}<Copy size={15}/></button></div>
  </div></Modal>;
}
