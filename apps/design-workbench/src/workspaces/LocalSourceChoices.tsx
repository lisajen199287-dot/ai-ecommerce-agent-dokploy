import type {Snapshot} from '../local-api';
import type {SourceChoice} from '../local-source-batch';

export function LocalSourceChoices({anchor,available,selected,disabled,hasMore,issue,onChange,onRefresh,onMore}:{anchor:Snapshot;available:SourceChoice[];selected:SourceChoice[];disabled:boolean;hasMore:boolean;issue:string;onChange:(sources:SourceChoice[])=>void;onRefresh:()=>void;onMore:()=>void}){
  return <fieldset className="local-source-choices"><legend>共同标准化的来源</legend><p>当前来源（来源1）：{anchor.name} · {anchor.version.sha256.slice(0,12)}</p><p>可另选已映射到相同目标字段和唯一键的固定版本，原始列名可以不同。请核对字段含义、单位和标识属于同一范围。相同值保留最先选择的原记录，冲突记录整组保留核对。来源与参考合计最多8MiB，超限不会截断。</p>
    {issue&&<p role="alert" className="field-error">{issue}</p>}
    <div className="section-heading"><strong>已选 {1+selected.length} 个版本</strong><button type="button" className="button quiet" disabled={disabled} onClick={()=>onChange([])}>仅处理当前来源</button></div>
    {!!selected.length&&<ol className="local-selected-sources" start={2}>{selected.map(s=><li key={s.version.id}><span>{s.name} · {s.accepted_count.value}条 · {s.version.sha256.slice(0,12)}</span><button type="button" className="button quiet" disabled={disabled} aria-label={'移除来源 '+s.name+' '+s.version.sha256.slice(0,12)} onClick={()=>onChange(selected.filter(v=>v.version.id!==s.version.id))}>移除</button></li>)}</ol>}
    <div className="section-heading"><span>可合并的已保存版本</span><button type="button" className="button quiet" disabled={disabled} onClick={onRefresh}>刷新可合并来源</button></div>
    <div className="local-source-options">{available.length?available.map(s=>{const checked=selected.some(v=>v.version.id===s.version.id);return <label key={s.version.id}><input type="checkbox" checked={checked} disabled={disabled||selected.length>=99&&!checked} onChange={()=>onChange(checked?selected.filter(v=>v.version.id!==s.version.id):[...selected,s])}/><span>{s.name}<small>{s.accepted_count.value}条 · {s.version.sha256.slice(0,12)}{s.state==='partial'?' · 上游部分数据':''}</small></span></label>;}):<p>尚无兼容的其他来源。可继续只处理当前版本；登记新资料后刷新此列表。</p>}</div>
    {hasMore&&<button type="button" className="button secondary" disabled={disabled} onClick={onMore}>加载更多可合并来源</button>}
  </fieldset>;
}
