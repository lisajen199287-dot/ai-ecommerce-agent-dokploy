import {useMemo,useState} from 'react';
import {ArrowRight,Check,ChevronDown,ChevronUp,Minus,Plus,Search,Trash2,X} from 'lucide-react';
import {Modal} from '../components/Shared';
import {operatorName,operators,type Condition,type RuleSet} from '../local-conditions';
import {describe,isNum,validateRule,valuesFor,type Member,type RuleGroup} from '../member-model';
import {blankGroup,emptySelection,screen,selectionError,selectionSummary,tagCondition,toRules,type Selection,type TargetSource} from '../targeting-model';

export function Roster({source,people,heading}:{source:TargetSource;people:Member[];heading:string}){
  const [query,search]=useState(''),[limit,expand]=useState(20);
  const filtered=people.filter(p=>p.id.toLowerCase().includes(query.trim().toLowerCase()));
  const keys=source.fields.filter(f=>source.keys.includes(f.id)).map(f=>f.label).join(' / ');
  return <div className="ta-list">
    <div className="mp-between"><strong>{heading} · {people.length} 人</strong>
      <label className="mp-search"><Search size={16}/><input type="search" placeholder="搜索用户 ID" aria-label="搜索用户 ID" value={query} onChange={e=>{search(e.target.value);expand(20);}}/></label></div>
    <div className="ta-person ta-columns"><span>{keys}</span><span>用户标签</span></div>
    {filtered.slice(0,limit).map((p,i)=><div key={i} className="ta-person"><strong>{p.id}</strong>
      <div className="mp-chips">{p.matches.map((t,j)=><span key={j}>{t}</span>)}{!p.matches.length&&'暂无标签'}
        {p.pending.length>0&&<small>资料不足 · {p.pending.join('、')}</small>}</div></div>)}
    {!filtered.length&&<p className="mp-quiet">{query?'没有找到这个用户。':'暂无符合条件的用户。'}</p>}
    {filtered.length>limit&&<button className="text-button" onClick={()=>expand(limit+20)}>查看更多用户</button>}
  </div>;
}
function properties(source:TargetSource){
  return source.fields.filter(f=>!source.keys.includes(f.id)&&!source.tags.some(t=>t.id===f.id)&&
    f.type!=='string_list'&&operators(f.type).length&&!f.id.startsWith('behavior:summary'));
}
function PropertyEditor({source,initial,save,close}:{source:TargetSource;initial?:Condition;save:(c:Condition)=>void;close:()=>void}){
  const fields=properties(source);
  const [draft,set]=useState<Condition>(initial||{field:fields[0].id,operator:'eq',value:'',negated:false});
  const field=fields.find(f=>f.id===draft.field)!;
  const ops=operators(field.type).filter(op=>op!=='in');
  const values=valuesFor(source.people,field.id).slice(0,60);
  const rules:RuleSet={combine:'and',missing:'unknown',groups:[{combine:'and',conditions:[draft]}]};
  const error=validateRule({label:'人群条件',key:'property',conditions:rules},fields,[]);
  return <Modal title={initial?'修改资料条件':'添加资料条件'} onClose={close}>
    <form className="mp-form" onSubmit={e=>{e.preventDefault();if(!error)save(draft);}}>
      <label>按什么筛选<select value={field.id} onChange={e=>set({...draft,field:e.target.value,value:'',operator:'eq'})}>{fields.map(f=><option key={f.id} value={f.id}>{f.label}</option>)}</select></label>
      <label>判断方式<select value={draft.operator} onChange={e=>set({...draft,operator:e.target.value as Condition['operator']})}>{ops.map(op=><option key={op} value={op}>{operatorName(op,field.type)}</option>)}</select></label>
      <label>{field.label}{field.type==='timestamp'?'（北京时间）':''}
        {field.type==='boolean'?<select value={String(draft.value)} onChange={e=>set({...draft,value:e.target.value===''?'':e.target.value==='true'})}><option value="">请选择</option><option value="true">是</option><option value="false">否</option></select>
          :field.type==='timestamp'?<input type="datetime-local" value={String(draft.value).slice(0,16)} onChange={e=>set({...draft,value:e.target.value?e.target.value+':00+08:00':''})}/>
          :<><input autoComplete="off" list="ta-values" inputMode={isNum(field)?'decimal':'text'} placeholder={isNum(field)?'输入数字':'输入或选择已有内容'} value={String(draft.value)} onChange={e=>set({...draft,value:e.target.value})}/>
          <datalist id="ta-values">{values.map(v=><option key={v} value={v}/>)}</datalist></>}
      </label>
      <label className="mp-check"><input type="checkbox" checked={draft.negated} onChange={e=>set({...draft,negated:e.target.checked})}/>排除符合此条件的用户</label>
      <p role="status">{error||'单独使用此条件可选中 '+screen(source,rules).matched.length+' 人。'}</p>
      <div className="mp-actions"><button type="button" className="button secondary" onClick={close}>取消</button><button className="button primary" disabled={!!error}>确定</button></div>
    </form>
  </Modal>;
}

export type TargetDraft={selection:Selection;name:string;id:string};
export function TargetSelection({source,initial,remember,create}:{source:TargetSource;initial?:TargetDraft;remember:(value:TargetDraft)=>void;create:(draft:TargetDraft)=>void}){
  const [value,set]=useState<Selection>(()=>initial?.selection||emptySelection());
  const [open,toggle]=useState(!!value.excluded.length);
  const [edit,showEdit]=useState<{group:number;index?:number}>();
  const [roster,show]=useState<'matched'|'unknown'>();
  const [filter,search]=useState('');
  const [id,identify]=useState(()=>initial?.id||crypto.randomUUID());
  const rules=toRules(value),error=selectionError(value,source);
  const chosen=rules.groups.length>0;
  const {matched,unknown}=useMemo(()=>screen(source,toRules(value)),[source,value]);
  const summary=selectionSummary(rules,source);
  const canFilter=properties(source).length>0;
  function update(next:Selection){
    const key=crypto.randomUUID();
    set(next);identify(key);remember({selection:next,id:key,name:''});
  }
  function change(index:number,patch:Partial<RuleGroup>){
    update({...value,groups:value.groups.map((g,i)=>i===index?{...g,...patch}:g)});
  }
  const counts=useMemo(()=>new Map(source.tags.map(t=>[t.id,source.people.filter(p=>p.values[t.id]==='true').length])),[source]);
  function chips(group?:number){
    const minus=group===undefined;
    const selected=minus?value.excluded:value.groups[group].conditions.map(c=>c.field);
    const visible=source.tags.filter(tag=>selected.includes(tag.id)||tag.label.toLowerCase().includes(filter.trim().toLowerCase()));
    return <div className={'ta-tags'+(minus?' ta-minus':'')}>
      {visible.map(t=>{
        const active=selected.includes(t.id);
        const disabled=minus?value.groups.some(g=>g.conditions.some(c=>c.field===t.id)):value.excluded.includes(t.id);
        return <button className="ta-tag" key={t.id} aria-pressed={active} disabled={disabled} title={disabled?(minus?'请先取消上方的同名标签':'此标签已排除'):undefined}
          aria-label={(minus?'排除':'选择')+t.label} onClick={()=>{
            if(minus)update({...value,excluded:active?selected.filter(x=>x!==t.id):[...selected,t.id]});
            else{
              const conditions=value.groups[group].conditions;
              change(group,{conditions:active?conditions.filter(c=>c.field!==t.id):[...conditions,tagCondition(t.id)]});
            }
          }}>
          <span className="ta-check">{active&&(minus?<Minus size={12}/>:<Check size={12}/>)}</span>
          <span>{t.label.replace(/(\d+) (元|[A-Z]{3})$/,'$1\u00a0$2')}</span><small>{counts.get(t.id)} 人</small>
        </button>;
      })}
      {!visible.length&&<p>{source.tags.length?'没有找到这个标签。':'这批画像没有可用标签，可以按用户资料筛选。'}</p>}
    </div>;
  }
  return <section className="mp-panel ta-chooser">
    <div className="mp-between"><h2>选择目标人群</h2>
      {chosen&&<button className="text-button" onClick={()=>{toggle(false);search('');update(emptySelection());}}>清空条件</button>}</div>
    <p>点击标签筛选用户。一个人可以有多个标签，人数会自动去重。</p>
    {source.tags.length>8&&<input className="ta-filter" type="search" placeholder="搜索标签" aria-label="搜索标签" value={filter} onChange={e=>search(e.target.value)}/>}
    {value.groups.map((group,i)=><div className="ta-group" key={i}>
      <div className="mp-between">
        <strong>{value.groups.length>1?(i?'并且满足第 '+(i+1)+' 组':'第 1 组条件'):'包含这些用户'}</strong>
        <div className="mp-inline">
          <div className="ta-segment" role="group" aria-label={'第 '+(i+1)+' 组匹配方式'}>
            <button aria-pressed={group.combine==='and'} onClick={()=>change(i,{combine:'and'})}>同时满足</button>
            <button aria-pressed={group.combine==='or'} onClick={()=>change(i,{combine:'or'})}>满足任一</button>
          </div>
          {value.groups.length>1&&<button className="text-button" aria-label={'删除第 '+(i+1)+' 组'} onClick={()=>update({...value,groups:value.groups.filter((_,j)=>j!==i)})}><Trash2 size={15}/></button>}
        </div>
      </div>
      {chips(i)}
      <div className="mp-inline ta-extras">
        {group.conditions.map((c,j)=>source.tags.some(t=>t.id===c.field)?null:<div className="ta-clause" key={j}>
          <button onClick={()=>showEdit({group:i,index:j})}>{describe({key:'clause',label:'条件',conditions:{combine:'and',missing:'unknown',groups:[{combine:'and',conditions:[c]}]}},source.fields)}</button>
          <button aria-label="移除资料条件" onClick={()=>change(i,{conditions:group.conditions.filter((_,k)=>k!==j)})}><X size={14}/></button>
        </div>)}
        {canFilter&&<button className="text-button" onClick={()=>showEdit({group:i})}><Plus size={15}/>添加资料条件</button>}
        {i===value.groups.length-1&&value.groups.length<(value.excluded.length?4:5)&&<button className="text-button" onClick={()=>update({...value,groups:[...value.groups,blankGroup()]})}><Plus size={15}/>添加条件组</button>}
      </div>
    </div>)}
    <div className="ta-exclude">
      <button className="text-button" aria-expanded={open} onClick={()=>{toggle(!open);search('');}}>{open?<ChevronUp size={16}/>:<ChevronDown size={16}/>}排除特定人群{value.excluded.length?' · 已选 '+value.excluded.length+' 个标签':'（可选）'}</button>
      {open&&<><p>带有以下任一标签的人都不会进入定向包。标签状态未知时也会暂时跳过。</p>{chips()}</>}
    </div>
    <div className="mp-between ta-submit">
      <div role="status" aria-live="polite">
        {!chosen?<strong>请先选择标签或添加资料条件</strong>:error?<strong className="ta-warning">{error}</strong>:<>
          <div className="mp-inline"><strong>符合条件 <b>{matched.length}</b> / {source.people.length} 人</strong>
            {!!matched.length&&<button className="text-button" onClick={()=>show('matched')}>查看名单</button>}
            {!!unknown.length&&<button className="text-button" onClick={()=>show('unknown')}>{unknown.length} 人资料不足</button>}
          </div>
          <p>{matched.length?summary:'未找到符合条件的用户，试试「满足任一」或减少条件。'}</p>
        </>}
      </div>
      <button className="button primary" disabled={!!error||!matched.length||!source.current} onClick={()=>create({selection:value,id,name:initial?.id===id&&initial.name?initial.name:summary.slice(0,90)})}>创建定向包<ArrowRight size={16}/></button>
    </div>
    {roster&&<Modal wide title={roster==='matched'?'核对受众名单':'暂未选入的用户'} onClose={()=>show(undefined)}>
      <Roster source={source} people={roster==='matched'?matched:unknown} heading={roster==='matched'?'符合条件':'资料不足'}/></Modal>}
    {edit&&<PropertyEditor source={source} initial={edit.index==null?undefined:value.groups[edit.group].conditions[edit.index]} close={()=>showEdit(undefined)} save={c=>{
      const conditions=[...value.groups[edit.group].conditions];conditions[edit.index??conditions.length]=c;
      change(edit.group,{conditions});showEdit(undefined);
    }}/>}
  </section>;
}
