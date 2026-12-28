import { useEffect, useRef, useState } from 'react';
import { ArrowDownToLine, Check, RefreshCw } from 'lucide-react';
import { Status } from '../components/Shared';
import { command, localRequest, mergeShopifyState, type ShopifyState, type Session, type Job } from '../local-api';

const phases: Record<string, string> = { authorized_unverified: '待验证读取', verified: '商品读取已验证', failed: '本次读取未成功', revoked: '授权已撤回' };
export function LocalShopifyConnection({ session, workspace, disabled, onChanged, onChoose, onCancel }: {
  session: Session; workspace: string; disabled: boolean; onChanged: () => Promise<void>;
  onChoose: (id: string) => Promise<void>; onCancel: (job: Job) => Promise<void>;
}) {
  const [state, setState] = useState<ShopifyState | null>(null);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [offline, setOffline] = useState(false);
  const submittingRef = useRef(false);
  const refreshRef = useRef<() => Promise<void>>(async () => {});
  const actionEpoch = useRef(0);
  const changeRef = useRef(onChanged); changeRef.current = onChanged;
  const seenJob = useRef('');
  const errorHeading = useRef<HTMLParagraphElement>(null);
  const base = '/v1/workspaces/' + workspace;
  useEffect(() => {
    let stopped = false, request = 0;
    actionEpoch.current++; submittingRef.current = false; setSubmitting(false); setState(null); setError(''); setMessage(''); seenJob.current = '';
    const refresh = async () => {
      const current = ++request;
      try {
        const next = await localRequest<ShopifyState>('/local/workspaces/' + workspace + '/shopify', session.token);
        if (stopped || current !== request) return;
        setState(old => mergeShopifyState(old, next)); setOffline(false);
        const job = next.latest_job;
        if (job && ['succeeded', 'failed', 'cancelled'].includes(job.state) && seenJob.current !== job.id + ':' + job.revision) {
          seenJob.current = job.id + ':' + job.revision;
          await changeRef.current();
        }
      } catch {
        if (!stopped && current === request) setOffline(true);
      }
    };
    refreshRef.current = refresh; void refresh();
    const timer = setInterval(() => { if (!document.hidden) void refresh(); }, 1500);
    return () => { stopped = true; request++; actionEpoch.current++; clearInterval(timer); };
  }, [session.token, workspace]);
  useEffect(() => { if (error) errorHeading.current?.focus({ preventScroll: true }); }, [error]);

  const act = async (kind: 'probe' | 'read') => {
    if (!state?.profile || submittingRef.current || state.active_job) return;
    const epoch = actionEpoch.current;
    submittingRef.current = true; setSubmitting(true); setError('');
    try {
      let connection = state.connection;
      if (!connection) {
        const identifier = crypto.randomUUID();
        const saved = await command<{ data: { connection: NonNullable<ShopifyState['connection']> } }>(base + '/connections/' + identifier, session.token, state.profile, 'PUT');
        connection = saved.data.connection;
      }
      if (epoch !== actionEpoch.current) return;
      if (kind === 'probe') {
        await command<Job>(base + '/connections/' + connection.id + ':test', session.token,
          { expected_connection_revision: connection.revision, required_capabilities: ['read_products'] });
      } else {
        await command<Job>(base + '/datasets', session.token, { name: 'Shopify开发店商品规格', dataset_kind: 'product',
          source: { mode: 'connection', connection_id: connection.id, expected_connection_revision: connection.revision, resource_key: 'products', window: null },
          mapping_version: state.profile.mapping_version, purpose: 'analytics', maximum_records: 500 });
      }
      if (epoch !== actionEpoch.current) return;
      setMessage('任务已保存。可继续查看其他资料，后台状态会更新。');
      await refreshRef.current(); await changeRef.current();
    } catch (failure) {
      if (epoch === actionEpoch.current) { setError(failure instanceof Error ? failure.message : '提交未完成，请刷新连接。'); await refreshRef.current(); }
    } finally {
      if (epoch === actionEpoch.current) { submittingRef.current = false; setSubmitting(false); }
    }
  };

  const active = state?.active_job;
  const job = state?.latest_job;
  const ready = state?.connection?.phase === 'verified';
  return <section className="local-shopify" aria-labelledby="local-shopify-heading" aria-busy={submitting || !!active}>
    <div className="section-heading"><div><p className="local-eyebrow">店铺商品 · 只读接入</p><h2 id="local-shopify-heading">从已授权开发店读取</h2></div><button className="icon-button" aria-label="刷新店铺读取状态" disabled={submitting} onClick={() => void refreshRef.current()}><RefreshCw size={17} /></button></div>
    {!state ? <p role="status">{offline ? '店铺读取状态暂时不可用，请刷新重试。' : '正在核对当前经营空间的授权资料…'}</p> : !state.enabled ? <p>当前经营空间尚未配置可读取的店铺授权。请选择已授权空间，或联系管理员登记。</p> : <>
      <div className="local-shopify-account"><div><strong>{state.profile?.account.account_id}</strong><p>开发店样品 · 商品与规格 · 不读取订单、客户或库存</p></div><Status tone={ready ? 'neutral' : 'attention'}>{phases[state.connection?.phase || ''] || '授权资料已登记，待验证'}</Status></div>
      <ol className="local-source-steps" aria-label="店铺接入步骤"><li><Check size={15} aria-hidden="true" />授权资料已登记</li><li aria-current={ready ? undefined : 'step'}>{ready ? <Check size={15} aria-hidden="true" /> : '2'}验证商品读取</li><li aria-current={ready ? 'step' : undefined}>3 读取并保存版本</li></ol>
      <div className="local-shopify-actions"><button className={'button ' + (ready ? 'secondary' : 'primary')} disabled={disabled || submitting || !!active || offline} onClick={() => void act('probe')}><RefreshCw size={16} />{submitting ? '正在提交…' : ready ? '重新验证读取' : '验证商品读取'}</button><button className={'button ' + (ready ? 'primary' : 'secondary')} disabled={!ready || disabled || submitting || !!active || offline} onClick={() => void act('read')}><ArrowDownToLine size={16} />读取并保存商品</button></div>
      {!ready && <p className="local-table-help">验证成功后可读取本次商品。保存配置或已登录网页不代表接口验证通过。</p>}
      {active && <div className="local-source-active" role="status"><span>{active.operation_id === 'testConnection' ? '正在验证商品读取' : '正在读取并保存商品'} · {active.state === 'queued' ? '等待后台处理' : '后台处理中'}</span><button className="button secondary" disabled={disabled || submitting} onClick={async () => { await onCancel(active); await refreshRef.current(); }}>停止本次任务</button></div>}
      {job?.state === 'failed' && <div className="local-source-failure"><strong>{job.operation_id === 'testConnection' ? '商品读取验证未成功' : '本次商品未保存'}</strong>{job.problems.map((p, i) => <p key={i}>{p.detail}</p>)}<p>原有数据版本仍保留，可在后台任务中查看或重试。</p></div>}
      {job?.state === 'cancelled' && <p role="status">本次任务已停止，原有版本保留。</p>}
      {state.latest_dataset && <div className="local-shopify-latest"><div><strong>最近保存 {state.latest_dataset.count} 条规格记录</strong><p>{state.latest_dataset.observed_at ? new Date(state.latest_dataset.observed_at).toLocaleString() : '读取时间待核对'} · 固定数据版本</p></div><button className="button quiet" disabled={disabled || submitting} onClick={() => void onChoose(state.latest_dataset!.version.id)}>查看已保存数据</button></div>}
      {state.connection?.last_success_at && !state.latest_dataset && <p>商品读取验证于 {new Date(state.connection.last_success_at).toLocaleString()} 通过，尚未保存商品数据版本。</p>}
      {message && <p className="local-progress" role="status">{message}</p>}
    </>}
    {offline && state && <p className="field-error" role="status">连接状态暂未更新，最后已知结果保留；恢复后会继续核对。</p>}
    {error && <p className="field-error" role="alert" tabIndex={-1} ref={errorHeading}>{error}</p>}
  </section>;
}
