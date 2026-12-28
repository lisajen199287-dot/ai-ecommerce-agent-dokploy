import { useState } from 'react';
import { ArrowRight, Download, RefreshCw } from 'lucide-react';
import { connectionSourceLabel, type ApiSource } from '../local-api-source';
import type { Input } from '../integration-service';

export type Connector = 'mysql' | 'api';
export const connectorName = { mysql: 'MySQL', api: 'API' };

export function download(text: string, file: string, type = 'text/csv;charset=utf-8') {
  const url = URL.createObjectURL(new Blob([text], {type}));
  const a = document.createElement('a');
  a.href = url;
  a.download = file;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1500);
}

function Setup({kind}: {kind: Connector}) {
  const mysql = kind === 'mysql';
  const [error, fail] = useState('');
  const [saved, setSaved] = useState(false);
  function create(data: FormData) {
    fail('');
    const get = (k:string) => String(data.get(k) || '').trim();
    const keys = get('columns').split(/[,，]/).map(k => k.trim());
    const identity = get('identity');
    if (keys.length > 40 || keys.some(k => !k || k.length > 64) || new Set(keys).size !== keys.length)
      return fail('请用逗号分隔 1 至 40 个不同的字段名，每个字段最多 64 个字符。');
    if (!keys.includes(identity)) return fail('用户 ID 必须是上面的字段之一。');
    const fields = keys.map((k,i) => ({ source_field:k, target:{ id:'field_' + i, label:k, type:k === identity ? 'identifier' : 'text', required:false } }));
    const name = get('name');
    if (!name || (mysql && (!get('database') || !get('table')))) return fail('请补全数据源名称和连接信息。');
    let location;
    if (mysql) {
      location = {host:'127.0.0.1', port:Number(get('port')), database:get('database'), table:get('table'), order_by:[identity],
        user:'', password:'', ca_file:''};
    } else {
      try {
        const url = new URL(get('url'));
        if (url.protocol !== 'https:' || url.username || url.password || url.search || url.hash) throw new Error();
        location = {base_url:url.origin, resource_path:url.pathname, selector:get('selector') || null, authentication:get('auth')};
      } catch { return fail('请填写 HTTPS 接口地址，不含密码、密钥、查询参数或片段。'); }
    }
    download(JSON.stringify({profile:mysql?'mysql_records_readonly':'json_records_readonly', name,
      origin:'fictional', evaluation_only:true, dataset_kind:'consumer', fields, identity_fields:['field_' + keys.indexOf(identity)],
      account:{platform:mysql?'mysql':'http',account_id:name,resource_type:mysql?'table':'records',external_id:mysql?get('table'):name},
      ...location},null,2), kind + '-users.json','application/json');
    setSaved(true);
  }
  return <details className="di-setup" open>
    <summary>配置新的 {connectorName[kind]} 数据源</summary>
    <form onSubmit={e=>{e.preventDefault();create(new FormData(e.currentTarget));}} onChange={()=>{setSaved(false);fail('');}}>
      <div className="di-form">
        <label>数据源名称<input required maxLength={90} name="name" placeholder={mysql?'自营商城会员':'电商平台会员'}/></label>
        {mysql ? <>
          <label>本机 MySQL 端口<input name="port" type="number" min={1} max={65535} required defaultValue="3306"/></label>
          <label>数据库名<input name="database" required maxLength={64} placeholder="shop"/></label>
          <label>用户表名<input name="table" required maxLength={64} placeholder="members"/></label>
        </> : <>
          <label>接口地址（GET）<input required type="url" name="url" maxLength={1000} placeholder="https://example.com/users"/></label>
          <label>返回列表字段（可选）<input name="selector" maxLength={200} placeholder="顶层数组请留空"/></label>
          <label>认证方式<select name="auth"><option value="none">无需认证</option><option value="credential_binding">管理员配置令牌</option></select></label>
        </>}
        <label>读取字段<input name="columns" defaultValue="user_id,city,level" required/></label>
        <label>用户 ID 字段<input name="identity" defaultValue="user_id" required/></label>
      </div>
      <p>{mysql ? '仅支持本机只读测试库。请管理员在服务器补齐只读账号、密码和 CA 证书路径。' : '仅支持 HTTPS 测试接口。需要令牌时请管理员在服务器端填写。'}下载的配置文件不包含凭据。</p>
      <button className="button secondary" type="submit"><Download size={15}/>下载连接配置</button>
      {error && <p role="alert">{error}</p>}
      {saved && <p role="status">请将配置文件交给管理员，使用 --{kind}-profile-file 加载后，点击“刷新连接”。当前尚未连接。</p>}
    </form>
  </details>;
}

export function IntegrationConnector({kind, sources, refresh, onNext, onFile}: {
  kind:Connector; sources:ApiSource[]; refresh:()=>void; onNext:(input: Extract<Input,{kind:'remote'}>)=>void; onFile:()=>void;
}) {
  const available = sources.filter(s => s.profile?.connector === kind && s.dataset_kind === 'consumer');
  const [choice, select] = useState('');
  const selected = available.find(s=>s.id===choice) || (!choice ? available[0] : undefined);
  const [name, setName] = useState<string>();
  const [limit, setLimit] = useState('500');
  const label = name ?? String(selected?.profile?.name || '');
  return <div className="di-remote">
    <div className="di-line">
      <h3>{available.length ? '选择已授权的用户数据源' : '当前空间还没有可用的 ' + connectorName[kind] + ' 用户数据源'}</h3>
      <button className="text-button" onClick={refresh}><RefreshCw size={14}/> 刷新连接</button>
    </div>
    {available.length ? <form onSubmit={e=>{e.preventDefault();if(selected && label.trim())onNext({kind:'remote',source:selected,name:label.trim(),limit:Number(limit)});}}>
      <div className="di-form">
        <label>选择连接<select value={selected?.id || ''} onChange={e=>{select(e.target.value);setName(undefined);}}>
          {!selected && <option value="">请重新选择连接</option>}
          {available.map(s=><option value={s.id} key={s.id}>{String(s.profile!.name)}</option>)}</select></label>
        <label>数据源名称<input required maxLength={100} value={label} onChange={e=>setName(e.target.value)}/></label>
        <label>读取上限（超过则停止）<input required min={1} max={500} type="number" value={limit} onChange={e=>setLimit(e.target.value)}/></label>
      </div>
      {selected && <p>{connectionSourceLabel(selected)} · {selected.fields.length} 个字段{selected.active_job ? ' · 正在读取，请稍后刷新' : ''}</p>}
      <button type="submit" className="button primary" disabled={!selected?.enabled || !!selected.active_job || !label.trim()}>下一步，确认清洗规则<ArrowRight size={16}/></button>
    </form> : <p>可以在下方配置连接，交由管理员授权。已有导出的会员表，也可以 <button className="text-button" onClick={onFile}>直接导入 CSV</button>。</p>}
    <Setup kind={kind}/>
  </div>;
}
