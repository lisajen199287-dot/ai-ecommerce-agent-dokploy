import {useEffect,useRef,useState} from 'react';
import {ArrowRight,ChevronRight,Download,UsersRound,History} from 'lucide-react';
import {PageHeader} from '../components/Shared';
import {connect,type Context} from '../integration-service';
import {sourceName,localTime,type Member} from '../member-model';
import {type LookSource,lookScore,lookDisposition,type LookCell} from '../local-lookalike';
import type {SeedBase,SeedCollection,SeedSummary} from '../local-seeds';
import type {SavedTarget} from '../targeting-service';
import {growthService,downloadFile,type Growth,type Catalog,type Result} from '../growth-service';
import {csvText,identity,keyOf,matchSeeds,compatible,sameUsers,compareChoices,selectedRows,type Choice} from '../growth-model';
import type {CsvDocument} from '../data-preparation';
import {CsvPicker,Field,Steps} from './GrowthFields';
import TikTokGrowth from './TikTokGrowth';
import '../member.css';
import '../growth.css';

type Mode='package'|'file'|'pick'|'library';
type Batch={source:LookSource;people:Member[]};
type Run=(label:string,task:(api:Growth)=>Promise<void>)=>void;
const statusLabel=(kind:Mode)=>({package:'请先选择一份可用的定向包',file:'请先上传包含用户 ID 的 CSV',pick:'请至少勾选一位会员',library:'请先选择已保存的种子名单'})[kind];
const modeTitle={package:'已有定向包',file:'上传种子 CSV',pick:'从画像挑选',library:'种子库'};
const title=(s:LookSource)=>sourceName(s.name);
const nothing:Catalog={targets:[],sources:[],bases:[],results:[]};
const label=(source:LookSource,id:string)=>source.fields.find(f=>f.id===id)?.label||id;
const savedPath=(space:string)=>'#/ads/audiences?run=local&workspace='+space+'&view=saved';
const batchLabel=(s:LookSource,index:number)=>title(s)+' · 第 '+(index+1)+' 批'+(s.behavior_data_as_of?' · '+localTime(s.behavior_data_as_of):'');
const errText=(e:unknown)=>e instanceof Error?e.message:'操作未完成，请重试。';
const top=()=>requestAnimationFrame(()=>document.querySelector('.growth')?.scrollIntoView({block:'start'}));

export default function GrowthWorkspace({params}:{params:URLSearchParams}){
  const [ctx,setCtx]=useState<Context>(),[initError,failed]=useState(''),[refresh,retry]=useState(0);
  const [previous]=useState(()=>params.get('workspace')||sessionStorage.getItem('aiec-local-workspace')||'');
  const tk=params.get('channel')==='tk',history=params.get('view')==='history';
  const space=ctx?.workspace||previous;
  const path=(channel:boolean,record=false,workspace=space)=>'#/ads/lookalike?run=local&workspace='+encodeURIComponent(workspace)+(channel?'&channel=tk':'')+(record?'&view=history':'');
  useEffect(()=>{
    let alive=true;
    connect(previous).then(c=>{
      if(!alive)return;
      if(previous&&c.workspace!==previous)throw new Error('无法打开原经营空间，请重新选择。');
      sessionStorage.setItem('aiec-local-workspace',c.workspace);setCtx(c);
    }).catch(e=>{if(alive)failed(errText(e));});
    return ()=>{alive=false;};
  },[previous,refresh]);
  return <section className="mp growth">
    <PageHeader title="相似人群扩展" description="选一批有代表性的老客，找到更多和他们相似的人。"
      action={ctx&&ctx.session.workspaces.length>1?<select aria-label="经营空间" value={space} onChange={e=>{location.hash=path(tk,false,e.target.value);}}>
        {ctx.session.workspaces.map(w=><option key={w.id} value={w.id}>{w.name}</option>)}</select>:undefined}/>
    <nav className="mp-tabs" aria-label="在哪里找相似用户">
      <a href={path(false)} aria-current={!tk&&!history?'page':undefined}>自有数据</a>
      <a href={path(true)} aria-current={tk&&!history?'page':undefined}>TikTok 广告</a>
      <a href={path(tk,true)} aria-current={history?'page':undefined}><History size={15}/>{tk?'创建记录':'扩展记录'}</a>
    </nav>
    {initError?<div role="alert" className="mp-error mp-between">{initError}<button className="text-button" onClick={()=>{failed('');retry(n=>n+1);}}>重试</button>
      <button className="text-button" onClick={()=>{sessionStorage.removeItem('aiec-local-workspace');location.hash=path(tk,false,'');}}>打开默认空间</button></div>
      :!ctx?<p role="status">正在读取经营空间…</p>
      :tk?<TikTokGrowth space={space} history={history} start={path(true)}/>
      :<Owned ctx={ctx} resultId={params.get('result')||''} audience={params.get('audience')||''} history={history} start={path(false)}/>}
  </section>;
}

function Owned({ctx,audience,history,start,resultId}:{ctx:Context;resultId:string;audience:string;history:boolean;start:string}){
  const space=ctx.workspace;
  const [busy,status]=useState('正在读取数据…'),[error,warn]=useState(''),[stage,step]=useState(0),[data,fill]=useState<Catalog>(nothing);
  const [mode,change]=useState<Mode>('package'),[target,choose]=useState<SavedTarget>(),[batch,setBatch]=useState<Batch>();
  const [doc,setDoc]=useState<CsvDocument>(),[filename,setFilename]=useState(''),[columns,map]=useState<number[]>([]);
  const [input,select]=useState<string[][]>([]),[name,rename]=useState(''),[baseId,setBase]=useState(''),[imports,versions]=useState<SeedSummary[]>([]);
  const [saved,save]=useState<SeedCollection>(),[seed,setSeed]=useState<SeedCollection>(),[pool,setPool]=useState<Batch>();
  const [more,toggleMore]=useState(false);
  const [choices,edit]=useState<Choice[]>([]),[threshold,limit]=useState(50),[maximum,cap]=useState('100'),[result,show]=useState<Result>();
  const [ack,accept]=useState(false),epoch=useRef(0);
  const source=batch?.source,keys=source?.identity_fields||[];
  const library=data.bases.find(v=>v.version.id===baseId);
  const selected=mode==='file'&&doc?doc.records.map(r=>columns.map(c=>r.cells[c]||'')):input;
  const matches=matchSeeds(selected,keys,batch?.people||[]);
  const unconfirmed=matches.invalid+matches.missing.length>0&&!ack;
  const columnError=mode==='file'&&(!doc||columns.length!==keys.length||columns.includes(-1)||new Set(columns).size!==keys.length);
  const ready=source&&!columnError&&matches.matched.length>0&&!unconfirmed&&(mode==='library'?saved:library||name.trim());
  const run:Run=(label,task)=>{
    const ticket=++epoch.current;
    const check=()=>{if(ticket!==epoch.current)throw new Error('已切换页面');};
    status(label);warn('');
    task(growthService(ctx,check,status)).catch(e=>{if(ticket===epoch.current){warn(errText(e));top();}})
      .finally(()=>{if(ticket===epoch.current)status('');});
  };
  function reset(){
    warn('');select([]);accept(false);choose(undefined);save(undefined);setSeed(undefined);setBase('');versions([]);
    setDoc(undefined);setFilename('');map([]);rename('');show(undefined);step(0);
  }
  async function loadBatch(api:Growth,s:LookSource,kind:Mode){
    setBatch(undefined);
    const people=await api.batch(s);
    setBatch({source:s,people});
    if(kind==='pick')rename(title(s).replace(/\.csv$/i,'')+' · 精选会员');
  }
  async function pickTarget(api:Growth,list:Catalog,item:SavedTarget){
    reset();choose(item);setBatch(undefined);
    const s=list.sources.find(v=>v.version.id===item.profile_id);
    if(!s)throw new Error('找不到这份定向包的原始画像，请用最新画像重新圈选。');
    let ids:string[][];
    try{ids=await api.fromTarget(item);}catch{throw new Error('暂时无法读取这份名单，请去「我的定向包」核对导出权限和有效期，或换一份定向包。');}
    await loadBatch(api,s,'package');
    select(ids);rename((item.name.length>22?title(s).replace(/\.csv$/i,'')+' · '+ids.length+' 人':item.name)+' · 种子');
  }
  function initial(){
    run('正在读取定向包和用户画像…',async api=>{
      const list=await api.catalog();fill(list);
      if(history){
        if(resultId){
          const item=list.results.find(r=>r.version.id===resultId);
          if(!item)throw new Error('该记录已不可用，请从列表中选择其他记录。');
          show(await api.open(item.version.id));step(2);top();
        }
        return;
      }
      const item=audience?list.targets.find(v=>v.version.id===audience):list.targets[0];
      if(item)await pickTarget(api,list,item);
      else if(audience)throw new Error('这份定向包不可用，请重新选择。');
      else if(list.sources.length){change('pick');await loadBatch(api,list.sources[0],'pick');}
    });
  }
  useEffect(()=>{initial();return ()=>{epoch.current++;};},[]);
  function switchTo(kind:Mode,s=source||data.sources[0]){
    reset();change(kind);
    if(kind==='package'){
      setBatch(undefined);
      if(data.targets[0])run('正在核对名单…',api=>pickTarget(api,data,data.targets[0]));
    }else if(s)run('正在读取画像…',api=>loadBatch(api,s,kind));
  }
  function chooseBase(id:string){
    setBase(id);select([]);save(undefined);versions([]);accept(false);
    const base=data.bases.find(b=>b.version.id===id);
    if(base&&mode==='library')run('正在读取种子库…',async api=>{
      const list=await api.imports(base);versions(list);
      if(list[0])await useSeed(api,list[0].version.id);
      else throw new Error('该库还没有保存过名单，请先上传 CSV 或从画像挑选。');
    });
  }
  async function useSeed(api:Growth,id:string){
    save(undefined);select([]);accept(false);
    const seed=await api.seed(id);
    save(seed);select(seed.identities);
  }
  function configure(batch:Batch,pool:Batch){
    setPool(pool);toggleMore(false);
    edit(compareChoices(batch.source,pool.source,[...batch.people,...pool.people]));
  }
  function proceed(){
    if(!ready||!batch)return;
    run('正在核对种子人群…',async api=>{
      let current=saved;
      if(mode==='package'&&target&&keyOf((await api.fromTarget(target)).map(keyOf))!==keyOf(input.map(keyOf)))throw new Error('定向包已变化，请重新选择。');
      if(!current&&seed&&library?.version.id===seed.knowledge_base_version.id&&
        keyOf(seed.identities.map(keyOf).sort())===keyOf(matches.matched.map(keyOf).sort()))current=seed;
      if(!current){
        const stored=await api.save(batch.source,matches.matched,name||library!.name,library);
        current=stored.seed;
        setBase(stored.library.version.id);
        fill(d=>({...d,bases:[stored.library,...d.bases.filter(b=>b.version.id!==stored.library.version.id)]}));
      }
      setSeed(current);configure(batch,batch);step(1);top();
    });
  }
  function expand(){
    if(!batch||!pool||!seed)return;
    run('正在保存比较条件…',async api=>{
      const res=await api.expand(seed,batch.source,pool.source,choices,threshold,Number(maximum));
      show(res);step(2);top();
    });
  }
  const selectedChoices=choices.filter(c=>c.enabled),total=selectedChoices.reduce((n,c)=>n+Number(c.weight),0);
  const pools=source?data.sources.filter(s=>compatible(source,s)):[];
  const seedKeys=new Set(seed?.identities.map(keyOf));
  const candidates=pool?.people.filter(p=>!seedKeys.has(keyOf(identity(p,keys)))).length||0;
  const validSettings=candidates>0&&selectedChoices.length>0&&selectedChoices.length<=20&&Number.isInteger(+maximum)&&+maximum>=1&&+maximum<=500;
  const profileLink='#/ads/profiles?run=local&workspace='+space;
  const libOptions=source?data.bases.filter(b=>sameUsers(source,b)):[];
  const sourceOptions=(items:LookSource[])=>items.map(s=><option key={s.version.id} value={s.version.id}>{batchLabel(s,data.sources.length-1-data.sources.indexOf(s))}</option>);
  return <>
    {!history&&<Steps step={stage}/>}
    {error&&<div className="mp-error mp-between" role="alert">{error}<button className="text-button" onClick={()=>{reset();initial();}}>刷新列表</button></div>}
    {busy&&<div className="mp-working" role="status">{busy}</div>}
    <div inert={!!busy}>
    {result&&stage===2?<Results data={result} catalog={data} download={()=>run('正在核对文件…',api=>api.download(result.result))}
      back={()=>{if(history)location.hash=start+'&view=history';else{show(undefined);step(1);warn('');top();}}} history={history} start={start}/>
    :history&&resultId&&busy?null:history?<div className="mp-panel"><div className="mp-between"><h2>自有数据扩展记录</h2><a className="button primary" href={start}>新建扩展</a></div>
      {!data.results.length&&!busy&&<p>还没有扩展记录。选择一批老客作为种子，就可以找相似用户。</p>}
      {data.results.map(r=><div className="ga-row mp-between" key={r.version.id}><div><strong>相似用户 {r.selected_count} 人</strong><p>{localTime(r.created_at)}</p></div>
        <a className="button secondary" href={start+'&view=history&result='+r.version.id}>查看名单</a></div>)}</div>
    :!data.sources.length?!busy&&<div className="mp-panel"><h2>先给会员生成画像</h2><p>需要会员 ID 和消费、等级等资料才能比较。生成画像后，回到这里选择种子。</p>
      <a className="button primary" href={profileLink}>去用户画像建模</a></div>
    :!stage?<div className="mp-panel ga-stack">
      <div className="mp-between"><div><h2><UsersRound size={19}/>哪些老客值得参考？</h2><p>例如复购多、消费高的会员。系统会在你的其他会员中找相似用户。</p></div>
        <a className="text-button" href={savedPath(space)}>我的定向包</a></div>
      <div className="ga-options" role="group" aria-label="种子来源">{(Object.keys(modeTitle) as Mode[]).map(k=><button key={k} aria-pressed={mode===k} onClick={()=>switchTo(k)}>{modeTitle[k]}</button>)}</div>
      {mode==='package'?data.targets.length?<Field label="选择定向包"><select value={target?.version.id||''} onChange={e=>{
        const item=data.targets.find(t=>t.version.id===e.target.value)!;run('正在核对名单…',api=>pickTarget(api,data,item));}}>
        {!target&&<option value="" disabled>请选择</option>}{data.targets.map(t=><option key={t.version.id} value={t.version.id}>{t.name} · {localTime(t.created_at)}</option>)}</select></Field>
        :<p>还没有已生成名单的定向包。可以上传 CSV 或从画像中直接挑选。</p>
      :<Field label="选择会员画像"><select value={source?.version.id||''} onChange={e=>switchTo(mode,data.sources.find(s=>s.version.id===e.target.value))}>
        {!source&&<option disabled value="">请选择</option>}{sourceOptions(data.sources)}</select></Field>}
      {batch&&source&&<>
        {mode==='pick'&&<div className="ga-roster">{batch.people.map((p,i)=>{
          const ids=identity(p,keys),on=input.some(e=>keyOf(e)===keyOf(ids));
          return <label key={i}><input type="checkbox" checked={on} onChange={()=>select(on?input.filter(e=>keyOf(e)!==keyOf(ids)):[...input,ids])}/>
          <b>{p.id}</b><span>{p.matches.join(' · ')||'暂无标签'}</span></label>;
        })}</div>}
        {mode==='file'&&<>
          <div className="mp-between"><CsvPicker name={filename} onClear={()=>{setDoc(undefined);setFilename('');accept(false);}} onFile={(csv,file)=>{
            setDoc(csv);setFilename(file);rename(file.replace(/\.csv$/i,'').slice(0,80));
            map(keys.map(id=>csv.headers.findIndex(h=>[id,label(source,id)].includes(h))));
          }}/>
            <button className="text-button" onClick={()=>downloadFile('种子用户模板.csv','\ufeff'+csvText([keys.map(k=>label(source,k)),...batch.people.slice(0,1).map(p=>identity(p,keys))],true))}>下载本批示例 CSV</button></div>
          {!doc?<p>请上传含「{keys.map(k=>label(source,k)).join('、')}」的 UTF-8 CSV，最多 500 行。示例含首位会员，请替换为要参考的用户。</p>
            :<div className="ga-grid">{keys.map((k,i)=><Field key={k} label={label(source,k)+' 对应哪一列？'}><select value={columns[i]??-1} onChange={e=>{accept(false);map(columns.map((v,n)=>n===i?Number(e.target.value):v));}}>
              <option value="-1">请选择不同的列</option>{doc.headers.map((h,n)=><option key={h} value={n}>{h}</option>)}</select></Field>)}</div>}
        </>}
        {mode==='library'&&<div className="ga-grid"><Field label="选择种子库"><select value={baseId} onChange={e=>chooseBase(e.target.value)}><option value="">请选择</option>
          {libOptions.map(b=><option key={b.version.id} value={b.version.id}>{b.name}</option>)}</select></Field>
          {!!imports.length&&<Field label="保存的名单"><select value={saved?.version.id||''} onChange={e=>run('正在读取种子…',api=>useSeed(api,e.target.value))}>
            {imports.map(v=><option key={v.version.id} value={v.version.id}>{localTime(v.created_at)} · {v.valid} 人</option>)}</select></Field>}
          {!libOptions.length&&<p>这套用户 ID 还没有种子库。请先上传 CSV 或挑选会员保存。</p>}</div>}
        {!!selected.length&&!columnError&&<div className="ga-recap">
          <strong>匹配到 {matches.matched.length} 人</strong>　{title(source)} · 共 {batch.people.length} 人
          <p>{matches.matched.slice(0,6).map(v=>v.join(' / ')).join('、')}{matches.matched.length>6?' 等':''}
            {matches.duplicates>0?' · 已去重 '+matches.duplicates+' 条':''}</p>
          {!!(matches.invalid+matches.missing.length)&&<><p>无效 {matches.invalid} 条，找不到唯一画像 {matches.missing.length} 人。{matches.missing.slice(0,4).map(v=>v.join(' / ')).join('、')}</p>
            {!!matches.matched.length&&<label className="ga-check"><input type="checkbox" checked={ack} onChange={e=>accept(e.target.checked)}/>只使用能匹配的会员</label>}</>}
        </div>}
        {mode!=='library'&&<div className="ga-grid">
          {!!libOptions.length&&<Field label="保存到种子库"><select value={baseId} onChange={e=>setBase(e.target.value)}><option value="">新建种子库</option>
            {libOptions.map(b=><option key={b.version.id} value={b.version.id}>{b.name}</option>)}</select></Field>}
          {!library?<Field label="种子库名称"><input value={name} maxLength={80} onChange={e=>rename(e.target.value)} placeholder="例如，近 90 天复购会员"/></Field>:<p>保存为新的一批名单，保留原有记录。</p>}
        </div>}
      </>}
      <div className="ga-footer mp-between"><small>{!selected.length?statusLabel(mode):columnError?'请为每个用户标识选择对应的列':!matches.matched.length?'没有可以比较的会员，请检查名单或画像':mode==='library'?'使用已保存的种子，不重复入库。':'仅保存匹配的用户 ID，供本地分析。'}</small><button className="button primary" disabled={!ready} onClick={proceed}>{mode==='library'?'设置相似条件':'保存种子并继续'}<ArrowRight size={16}/></button></div>
    </div>
    :batch&&source&&pool&&seed&&<div className="mp-panel ga-stack ga-settings">
      <div><h2>按哪些特征找相似用户？</h2><p>{library?.name} · 参考 {matches.matched.length} 人，从「{title(pool.source)}」中排除种子后，还可比较 {candidates} 人。</p></div>
      {pools.length>1?<Field label="从哪批会员中找"><select value={pool.source.version.id} onChange={e=>{
        const p=pools.find(v=>v.version.id===e.target.value)!;
        run('正在读取可比较的会员…',async api=>configure(batch,{source:p,people:await api.batch(p)}));
      }}>{sourceOptions(pools)}</select></Field>:null}
      <div className="ga-criteria">{choices.map((c,i)=>(more||c.enabled)?<div className="ga-criterion" key={c.field_id}>
        <label className="ga-check"><input type="checkbox" checked={c.enabled} onChange={()=>{toggleMore(true);edit(choices.map((v,n)=>n===i?{...v,enabled:!v.enabled}:v));}}/>
          <span>{c.label}<small>{c.hint}</small></span></label>
        {c.enabled&&<><select aria-label={c.label+'重要程度'} value={c.weight} onChange={e=>edit(choices.map((v,n)=>n===i?{...v,weight:e.target.value}:v))}>
          <option value="4">重点比较</option><option value="2">比较重要</option><option value="1">一般</option></select><strong>{(Number(c.weight)/total*100).toFixed(0)}%</strong></>}
      </div>:null)}
        {choices.some(c=>!c.enabled)&&<button className="text-button" aria-expanded={more} onClick={()=>toggleMore(!more)}>{more?'收起未选特征':'＋ 添加其他特征（'+(choices.length-selectedChoices.length)+'）'}</button>}
      </div>
      {!choices.length&&<p>找不到可以比较的特征。请补充有差异的消费、会员等级或标签数据，金额需统一币种。</p>}
      <div className="ga-grid"><Field label={'最低相似度 · '+threshold+'%'}><input type="range" min="1" max="100" value={threshold} onChange={e=>limit(Number(e.target.value))}/></Field>
        <Field label="最多选多少人"><input type="number" min={1} max={500} value={maximum} onChange={e=>cap(e.target.value)}/></Field></div>
      <p>门槛越高，入选的人越少。每人取与种子比较的最高分，能比较的特征权重需达到 50%。</p>
      {!validSettings&&
        <div className="mp-error">{!candidates?'没有其他会员，请更换画像或减少种子人数。':'请选择 1 至 20 个特征，人数填 1 至 500 的整数。'}</div>}
      <div className="mp-between ga-footer"><button className="text-button" onClick={()=>{step(0);warn('');top();}}>返回选择种子</button>
        <button className="button primary" disabled={!validSettings} onClick={expand}>查找相似用户<ArrowRight size={16}/></button></div>
    </div>}
    {!history&&<details className="mp-tools"><summary>高级管理</summary><div className="mp-inline">
      <a href={'#/ads/lookalike?run=local&panel=advanced&workspace='+space}>种子库与导入任务</a>
      <a href={'#/ads/lookalike?run=expand&panel=advanced&workspace='+space}>扩展规则与任务</a>
    </div></details>}
    </div>
  </>;
}

function Results({data,download,back,history,start,catalog}:{data:Result;catalog:Catalog;download:()=>void;back:()=>void;history:boolean;start:string}){
  const {report:r,result}=data,rows=selectedRows(r);
  const batch=catalog.sources.find(s=>s.version.id===result.candidate_pool.id);
  const library=catalog.bases.find(b=>b.version.id===data.libraryId);
  const limited=r.rows.filter(v=>v.disposition==='rank_limit').length;
  function csv(){
    const entries=rows.map(row=>[String(row.rank),row.identity.join(' / '),lookScore(row.similarity),row.closest_seed?.join(' / ')||'']);
    downloadFile('自有数据-相似用户.csv','\ufeff'+csvText([['排名','用户 ID','相似度','最相似的种子 ID'],...entries],true));
  }
  const cell=(v:LookCell|null)=>v?.state!=='known'?'无数据':typeof v.value==='boolean'?v.value?'是':'否':String(v.value);
  return <div className="mp-panel ga-stack">
    <div className="mp-between"><div><h2>{rows.length?'找到 '+rows.length+' 位相似用户':'没有符合条件的用户'}</h2>
      <p>{library?.name||localTime(result.created_at)} · {r.usable_seed_count} 位种子 · 相似度至少 {Math.round(Number(r.minimum_similarity)*100)}%</p></div>
      {!!rows.length&&<div className="mp-inline"><button className="button primary" onClick={csv}><Download size={16}/>下载名单 CSV</button>
        <button className="button secondary" onClick={download}>下载分析包 JSON</button></div>}</div>
    <div className="ga-recap">{batch&&title(batch)+' · '}共 {r.candidate_identities} 人 · 排除种子 {r.excluded_seed_count} 人 · 相似度不足 {r.below_threshold_count} 人 · 资料不足 {r.unknown_count} 人{limited?' · 超出人数上限 '+limited+' 人':''}
      <p>{rows.length?'点击用户可查看比较细节。相似度只描述特征接近程度，无法预测购买概率。':'可调低相似度门槛、减少比较项或补充画像后重试。'}</p></div>
    {!!rows.length&&<div><div className="ga-line ga-label"><span>用户 ID</span><span>相似度</span><span>最像哪位种子</span></div>
      {rows.map(row=><details key={keyOf(row.identity)} className="ga-detail"><summary className="ga-line">
        <b>{row.identity.join(' / ')}</b><strong>{lookScore(row.similarity)}</strong><span>{row.closest_seed?.join(' / ')} <ChevronRight size={15}/></span></summary>
        {row.features.map(f=><p key={f.field_id}>{f.label}　{cell(f.candidate_value)}（种子 {cell(f.seed_value)}） · 相似度 {lookScore(f.similarity)} · 占比 {(100*Number(f.weight)/row.features.reduce((n,v)=>n+Number(v.weight),0)).toFixed(0)}%</p>)}
      </details>)}</div>}
    {r.rows.some(v=>v.disposition!=='selected')&&<details className="mp-tools"><summary>查看未入选原因</summary>
      {r.rows.filter(v=>v.disposition!=='selected').map((v,i)=><p key={i}>{v.identity.join(' / ')} · {lookDisposition(v.disposition)} {v.similarity&&lookScore(v.similarity)}</p>)}</details>}
    <div className="mp-between ga-footer"><button className="text-button" onClick={back}>{history?'返回扩展记录':'调整条件再找一次'}</button>
      <small>仅供本地分析，未同步至广告平台。</small>
      <a className="button secondary" href={start} onClick={e=>{if(location.hash===start){e.preventDefault();location.reload();}}}>新建扩展</a></div>
  </div>;
}
