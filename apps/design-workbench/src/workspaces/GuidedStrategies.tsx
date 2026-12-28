import {useEffect,useRef,useState} from 'react';
import {Rocket,ChartNoAxesCombined,Repeat2,UserRoundCheck} from 'lucide-react';
import {PageHeader} from '../components/Shared';
import {connect,type Context} from '../integration-service';
import {localRequest,type Page} from '../local-api';
import type {LookSource} from '../local-lookalike';
import {blank,sample,flows,specs,ready,settingsProblem,dataProblem,type Flow,type Draft,type Result} from '../guided-strategy';
import {StrategyInputs} from './StrategyInputs';
import StrategyReport from './StrategyReport';
import '../member.css';
import '../growth.css';
import '../guided-strategy.css';

const icons={launch:Rocket,harvest:ChartNoAxesCombined,repurchase:Repeat2,winback:UserRoundCheck};
const top=()=>requestAnimationFrame(()=>window.scrollTo({top:0,behavior:'instant'}));
const root=(w:string)=>'/local/workspaces/'+encodeURIComponent(w);
function initial(product?:string){
  return Object.fromEntries(flows.map(k=>{
    const d=blank(k);
    if(product&&k!=='winback')d.product=product;
    return [k,d];
  })) as Record<Flow,Draft>;
}

export default function GuidedStrategies({params,product}:{params:URLSearchParams;product?:string}){
  const requested=params.get('workspace')||'';
  const mode=params.get('run') as Flow;
  const [ctx,put]=useState<Context>(),[profiles,list]=useState<LookSource[]>([]),[reload,refresh]=useState(0);
  const [flow,choose]=useState<Flow>(flows.includes(mode)?mode:'launch'),[drafts,save]=useState(()=>initial(product));
  const [result,show]=useState<Result>(),[error,warn]=useState(''),[busy,status]=useState('');
  const [pending,mark]=useState<boolean[]>([]);
  const epoch=useRef(0),lock=useRef(false);
  const d=drafts[flow],spec=specs[flow];
  const set=(change:Partial<Draft>)=>{warn('');save(prev=>({...prev,[flow]:{...prev[flow],...change}}));};
  useEffect(()=>{
    const ticket=++epoch.current;
    warn('');
    (async()=>{
      const c=await connect(requested||sessionStorage.getItem('aiec-local-workspace')||'');
      if(epoch.current!==ticket)return;
      if(requested&&requested!==c.workspace)throw new Error('无法使用该经营空间，请重新选择。');
      put(c);sessionStorage.setItem('aiec-local-workspace',c.workspace);
      const id=params.get('record');
      if(id&&!flows.includes(mode)){
        const r=await localRequest<Result>(root(c.workspace)+'/guided-strategies/'+encodeURIComponent(id),c.session.token);
        if(ticket!==epoch.current)return;
        show(r);choose(r.input.kind);
      }
      // Optional profiles must never block generating from the supplied data.
      const items:LookSource[]=[];
      let cursor:string|null=null;
      const seen=new Set<string>();
      do{
        const page:Page<LookSource>=await localRequest(root(c.workspace)+'/scenarios/sources?limit=100'+(cursor?'&cursor='+encodeURIComponent(cursor):''),c.session.token);
        if(ticket!==epoch.current)return;
        items.push(...page.items);
        cursor=page.page.has_more?page.page.next_cursor:null;
        if(cursor&&seen.has(cursor))break;
        if(cursor)seen.add(cursor);
      }while(cursor);
      list(items.filter(s=>s.identity_fields.length===1));
    })().catch(e=>{if(ticket===epoch.current)warn(e.message);});
    return ()=>{epoch.current++;};
  },[reload]);
  function select(kind:Flow){
    if(kind===flow&&!result)return;
    choose(kind);show(undefined);warn('');mark([]);
  }
  async function generate(example=false){
    if(!ctx||lock.current)return;
    const input=example?sample(flow):ready(d);
    const issue=settingsProblem(input)||dataProblem(input);
    if(issue){warn(issue);return;}
    warn('');lock.current=true;
    const ticket=epoch.current;
    status('正在生成'+spec.result+'…');
    try{
      const value=await localRequest<Pick<Result,'report'|'created_at'>>(root(ctx.workspace)+'/guided-strategies:preview',ctx.session.token,{
        method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(input)
      });
      if(ticket===epoch.current){show({...value,input});top();}
    }catch(e){if(ticket===epoch.current)warn((e as Error).message);}
    finally{lock.current=false;if(ticket===epoch.current)status('');}
  }
  function edit(){
    if(result?.version)save(prev=>({...prev,[flow]:result.input}));
    show(undefined);warn('');mark([]);top();
  }
  return <section className="mp gs">
    <PageHeader title="营销策略生成" description="选择一种策略，填写或上传数据，直接查看建议。"
      action={ctx&&ctx.session.workspaces.length>1?<select aria-label="经营空间" disabled={!!busy} value={ctx.workspace} onChange={e=>{location.hash='#/ads/strategies?workspace='+encodeURIComponent(e.target.value);}}>
        {ctx.session.workspaces.map(s=><option key={s.id} value={s.id}>{s.name}</option>)}</select>:undefined}/>
    <nav className="gs-choices" aria-label="选择营销策略">{flows.map(k=>{
      const Icon=icons[k];
      return <button key={k} disabled={!!busy} aria-pressed={k===flow} onClick={()=>select(k)}>
        <Icon size={18}/>{specs[k].name}
      </button>;
    })}</nav>
    {result?<StrategyReport value={result} edit={edit}/>:<section className="mp-panel gs-stack">
      <div className="mp-between"><h2>{spec.goal}</h2><button className="text-button" disabled={!ctx||!!busy} onClick={()=>generate(true)}>用示例体验</button></div>
      <div className="gs-stack" inert={!!busy}>
        <StrategyInputs key={flow} d={d} set={set} sources={profiles} block={(i,v)=>mark(old=>{const next=[...old];next[i]=v;return next;})}/>
      </div>
      {error&&<div role="alert" className="mp-error">{error} {!ctx&&<button className="text-button" onClick={()=>refresh(n=>n+1)}>重新连接</button>}</div>}
      <div className="mp-between gs-controls">
        <small>{busy||'仅生成建议，不会投放广告、发券或联系会员。'}</small>
        <button className="button primary" disabled={!ctx||!!busy||pending.some(Boolean)} onClick={()=>generate()}>生成{spec.result}</button>
      </div>
    </section>}
  </section>;
}
