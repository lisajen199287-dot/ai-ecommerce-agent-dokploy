import {useEffect, useRef, useState} from 'react';
import {command, type Session} from '../local-api';
import {type ProductRead} from '../local-selling-points';

export function LocalProductUrl({session, workspace, current, disabled, onCollected}: {
  session: Session; workspace: string; current: ProductRead|null; disabled: boolean;
  onCollected: (product: ProductRead) => Promise<void>;
}) {
  const [url, setUrl] = useState(''), [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false), [error, setError] = useState('');
  const pending = useRef<{body:string; key:string}|null>(null), alive = useRef(true), guard = useRef(false);
  useEffect(() => {alive.current=true; return () => {alive.current=false;};}, []);
  useEffect(() => {setConfirmed(false);}, [current?.product.version.id]);
  const collect = async () => {
    if (guard.current || disabled || !confirmed || !url.trim()) return;
    guard.current=true;setBusy(true);setError('');
    const payload={url:url.trim(), confirmed_public_or_fictional:confirmed,
      expected_version:current?.product.source_url===url.trim() ? current.product.version : null};
    const body=JSON.stringify(payload);
    if (pending.current?.body!==body) pending.current={body,key:crypto.randomUUID()};
    try {
      const product=await command<ProductRead>('/local/workspaces/'+workspace+'/selling-points/url-products',session.token,payload,'POST',pending.current.key);
      if (!alive.current) return;
      pending.current=null;setConfirmed(false);await onCollected(product);
    } catch (e) {if(alive.current)setError(e instanceof Error?e.message:'页面读取未完成，链接已保留。');}
    finally {if(alive.current){setBusy(false);guard.current=false;}}
  };
  return <details className="selling-url"><summary>从商品链接采集详情</summary>
    <p>读取页面中的单个结构化商品，保存原始页面与详情后，可继续提取卖点。页面没有明确商品资料时，可改用详情文本。</p>
    <label className="form-field">商品HTTPS链接<input type="url" inputMode="url" value={url} maxLength={2000} disabled={busy||disabled}
      onChange={e=>{setUrl(e.target.value);setConfirmed(false);setError('');}} placeholder="https://…" /></label>
    <label className="selling-confirm"><input type="checkbox" checked={confirmed} disabled={busy||disabled}
      onChange={e=>setConfirmed(e.target.checked)} />已核对链接为允许在本机保存的公开或虚构商品资料。</label>
    {error&&<p role="alert" className="field-error">{error}</p>}
    <button className="button secondary" disabled={busy||disabled||!confirmed||!url.trim()} onClick={()=>void collect()}>
      {busy?'正在读取商品页面…':'采集并保存商品详情'}</button>
    <p className="local-table-help">不登录网站，不执行页面脚本。相同页面保留现有商品；内容变化时需先载入当前商品版本，历史不会覆盖。</p>
  </details>;
}
