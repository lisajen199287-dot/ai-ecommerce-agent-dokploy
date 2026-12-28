import { useState } from 'react';
import { ArrowLeft, ArrowRight, Info } from 'lucide-react';
import { csvSource, operations, recommendedRules, locateRecord, type Prepared } from '../integration-model';
import type { Input, Plan } from '../integration-service';
import type { RuleControl } from '../local-api';

export type Selection = {kind:'file'; file:Prepared} | Extract<Input, {kind:'remote'}>;
export function IntegrationRules({selection, onBack, onRun, busy, space}: {
  selection:Selection; onBack:()=>void; onRun:(plan:Plan)=>void; busy:string; space:string;
}) {
  const csv = selection.kind === 'file' ? selection.file : null;
  const [keys, setKeys] = useState(csv?.identity || []);
  const [custom, setCustom] = useState<Record<string, RuleControl>>({});
  const [showRaw, toggleRaw] = useState(false);
  const mapping = csv && keys.length ? csvSource(csv, keys) : null;
  const fields = selection.kind === 'remote' ? selection.source.fields.map(f=>f.target)
    : mapping?.fields || selection.file.headers.map((label,i)=>({id:'field_'+i,label,type:'text'}));
  const identity = selection.kind === 'remote' ? selection.source.identity_fields : mapping?.identity || [];
  const defaults = recommendedRules(fields);
  const controls = Object.fromEntries(fields.map(f=>[f.id, f.type==='identifier' ? defaults[f.id] : custom[f.id] || defaults[f.id]]));
  const update = (id:string, value:Partial<RuleControl>) => setCustom(old=>({...old,[id]:{...controls[id],...value}}));
  const invalid = fields.filter(f=>controls[f.id].imputation==='constant' && !controls[f.id].fill.trim());
  const missing = csv?.rows.filter(row=>keys.some(k=>!row[csv.headers.indexOf(k)].trim())).length || 0;
  const name = selection.kind==='file' ? selection.file.name : selection.name;
  const blankIds = csv?.rows.some(row=>keys.some(k=>{
    const id=row[csv.headers.indexOf(k)];
    return id && !id.trim();
  }));
  const blocked = blankIds || !identity.length || !!invalid.length || missing === csv?.rows.length;
  const submit = () => {
    if (blocked || busy) return;
    const input:Input = selection.kind === 'remote' ? selection : {kind:'csv',draft:mapping!.draft};
    onRun({fields,identity,input,controls});
  };
  const action = <button className="button primary" disabled={blocked || !!busy} onClick={submit}>
    {busy ? '处理中…' : '开始标准化'}<ArrowRight size={16}/></button>;
  return <div>
    <div className="di-line di-rules-title">
      <div><h2>确认清洗规则</h2><p>{name} · {csv ? csv.rows.length + ' 条用户记录' : '授权后只读导入'} · {fields.length} 列</p>
        {csv && csv.parts.length>1 && <details className="di-file-list">
          <summary>查看各文件的记录数</summary>
          {csv.parts.map((file,i)=><p key={i}>{file.name} · {file.count} 条</p>)}
        </details>}</div>
      <div className="di-actions"><button className="button secondary" onClick={onBack} disabled={!!busy}><ArrowLeft size={15}/>重新选择</button>{action}</div>
    </div>
    <fieldset disabled={!!busy} className="di-fieldset">
      <div className="di-keys">
        <div><h3>用哪一列识别同一个用户？</h3><p>相同用户的重复记录只留一条。资料冲突时，整组列为待核对。</p></div>
        {csv ? <label className="di-key-select"><span className="sr-only">用户标识列</span>
          <select value={keys.length>1?'__combined__':keys[0]||''} onChange={e=>setKeys(e.target.value==='__combined__'?csv.identity:[e.target.value])}>
            {!keys.length && <option value="" disabled>请选择用户 ID 所在列</option>}
            {csv.identity.length>1 && <option value="__combined__">{csv.identity.join(' + ')}</option>}
            {csv.headers.map(h=><option key={h} value={h}>{h}</option>)}
          </select></label> : <strong>{fields.filter(f=>identity.includes(f.id)).map(f=>f.label).join(' + ')}</strong>}
      </div>
      {blankIds && <p className="di-error" role="alert">用户标识中有只含空格的值，请清除空格后重新选择文件。</p>}
      {!blankIds && missing>0 && <p className="di-error" role="alert">{missing} 条记录缺少用户标识。{blocked?'请选择有效的标识列。':'这些记录需要核对，不会自动补 ID。'}</p>}
      <div className="di-line di-rule-label"><h3>格式统一与缺失值填充</h3>
        {csv && <button className="text-button" onClick={()=>toggleRaw(!showRaw)}>{showRaw?'返回清洗规则':'预览原始数据'}</button>}
      </div>
      {showRaw && csv ? <div className="di-scroll"><table><thead><tr>{csv.parts.length>1 && <th>原记录</th>}{csv.headers.map(h=><th key={h}>{h}</th>)}</tr></thead>
        <tbody>{csv.rows.slice(0,10).map((r,i)=><tr key={i}>{csv.parts.length>1 && <td>{locateRecord(i,csv.parts)}</td>}{r.map((v,j)=><td key={j} className="di-raw">{v||'（空）'}</td>)}</tr>)}</tbody></table>
        {csv.rows.length>10 && <p>仅显示前 10 条</p>}</div> :
        <div className="di-scroll"><table className="di-rules"><thead><tr><th>数据列</th><th>{csv?'原始值示例':'对应来源字段'}</th><th>格式处理</th><th>缺失时</th></tr></thead>
          <tbody>{fields.map((f,i)=>{
            const c = controls[f.id];
            const fill = c.imputation==='constant' || !!c.fill;
            const example = selection.kind==='remote' ? selection.source.fields[i].source_field
              : selection.file.rows.find(row=>row[i])?.[i];
            return <tr key={f.id}>
              <td><strong>{f.label}</strong>{identity.includes(f.id) && <span className="di-tag">去重</span>}</td>
              <td className="di-raw">{example ? (csv ? '“'+example+'”' : example) : '空值'}</td>
              {f.type==='identifier' ? <><td>保留原值</td><td>{identity.includes(f.id)?'列为待核对':'保留空值'}</td></> : <>
                <td><select aria-label={f.label+'格式处理'} value={c.operation} onChange={e=>update(f.id,{operation:e.target.value})}>
                  {Object.entries(operations).map(([op,label])=><option key={op} value={op}>{label}</option>)}</select></td>
                <td><div className="di-fill"><select aria-label={f.label+'缺失时'} value={fill?'constant':'none'}
                    onChange={e=>update(f.id,e.target.value==='constant'?{imputation:'constant',fill:defaults[f.id].fill}:{imputation:'none',fill:''})}>
                    <option value="none">保留空值</option><option value="constant">填入</option></select>
                  {fill && <input aria-label={f.label+'填充值'} value={c.fill} placeholder="填写内容" onChange={e=>update(f.id,{fill:e.target.value,imputation:'constant'})}/>}</div></td>
              </>}
            </tr>;
          })}</tbody>
        </table></div>}
      {!!invalid.length && <p className="di-error" role="alert">请填写{invalid.map(f=>f.label).join('、')}的默认值，或选择“保留空值”。</p>}
      <p className="di-note"><Info size={15}/>开始后，系统将原始记录和清洗结果分别保存到「{space}」。仅使用虚构测试数据。</p>
      {fields.length>7 && <div className="di-bottom">{action}</div>}
    </fieldset>
  </div>;
}
