import { useState } from 'react';
import type { Conversation } from '../model';
import { lifecycleAllowed, lifecycleCommands, lifecycleCurrent, lifecycleIntentNames, lifecycleMessageKey, lifecycleNames, transitionLifecycle, type LifecycleCommand, type LifecycleIntent } from '../conversation-lifecycle';
import '../conversation-lifecycle.css';

export function LifecyclePanel({ conversation, onUpdate, onSampleMessage, onUnderstanding }: { conversation: Conversation; onUpdate: (next: Conversation) => void; onSampleMessage: () => void; onUnderstanding: () => void }) {
  const lifecycle = conversation.lifecycle!;
  const [basis, setBasis] = useState({ version: lifecycle.version, key: lifecycleMessageKey(conversation) });
  const [command, setCommand] = useState<LifecycleCommand>(lifecycle.phase === 'ended' ? 'reopen' : lifecycle.phase === 'ending' ? 'close' : lifecycle.phase === 'start' ? 'start' : 'update_topic');
  const [topic, setTopic] = useState(lifecycle.topic), [intent, setIntent] = useState<LifecycleIntent>(lifecycle.intent);
  const [messageId, setMessageId] = useState(conversation.messages.filter(message => message.from === 'customer').at(-1)?.id || '');
  const [reason, setReason] = useState(''), [ack, setAck] = useState(false), [feedback, setFeedback] = useState(''), [failed, setFailed] = useState(false);
  const stale = basis.version !== lifecycle.version || basis.key !== lifecycleMessageKey(conversation);
  const dirty = () => { setAck(false); setFeedback(''); };
  const rebase = () => { setBasis({ version: lifecycle.version, key: lifecycleMessageKey(conversation) }); setAck(false); setFeedback('已载入当前版本，请核对原话及结束依据。'); };
  return <details className="lifecycle-panel"><summary><strong>会话轨迹</strong><span>{lifecycleNames[lifecycle.phase]} · v{lifecycle.version}</span><span>{lifecycleIntentNames[lifecycle.intent]}</span></summary>
    <div className="lifecycle-body">
      <ol className="lifecycle-stages" aria-label="会话生命周期">{Object.entries(lifecycleNames).map(([key, label]) => <li key={key} aria-current={lifecycle.phase === key ? 'step' : undefined}>{label}</li>)}</ol>
      <p>最近核对意图：{lifecycleIntentNames[lifecycle.intent]} / {lifecycle.topic}。意图由运营人员核对，尚未接入状态追踪模型。</p>
      {!lifecycleCurrent(conversation) && <p className="lifecycle-warning" role="status">原话已变化，当前状态依据需重新核对。已结束会话须重新打开；人工处理权保持原值。</p>}
      {stale && <div className="lifecycle-warning"><p>记录版本或原话已变化，已保留表单输入。</p><button type="button" className="button secondary" onClick={rebase}>重新核对当前版本</button></div>}
      <form onSubmit={event => { event.preventDefault(); const result = transitionLifecycle(conversation, { id: crypto.randomUUID(), command, expectedVersion: basis.version, expectedContextKey: basis.key, topic, intent, messageIds: [messageId], reason, acknowledged: ack, at: new Date().toISOString() }); setFailed(!!result.error); setFeedback(result.error || '已保存本地轨迹；没有修改Zendesk会话或发送消息。'); if (!result.error) { onUpdate(result.conversation); setBasis({ version: result.conversation.lifecycle!.version, key: lifecycleMessageKey(result.conversation) }); setAck(false); const phase = result.conversation.lifecycle!.phase; setCommand(phase === 'ended' ? 'reopen' : phase === 'ending' ? 'close' : 'update_topic'); } }}>
        <div className="lifecycle-fields"><label>状态操作<select value={command} onChange={event => { setCommand(event.target.value as LifecycleCommand); dirty(); }}>{Object.entries(lifecycleCommands).map(([key, label]) => <option key={key} value={key} disabled={!lifecycleAllowed[key as LifecycleCommand].includes(lifecycle.phase)}>{label}</option>)}</select></label>
          <label>当前主题<input maxLength={120} value={topic} onChange={event => { setTopic(event.target.value); dirty(); }} /></label>
          <label>主要意图<select value={intent} onChange={event => { setIntent(event.target.value as LifecycleIntent); dirty(); }}>{Object.entries(lifecycleIntentNames).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>
          <label>依据原话<select value={messageId} onChange={event => { setMessageId(event.target.value); dirty(); }}>{conversation.messages.filter(message => message.from === 'customer').map(message => <option key={message.id} value={message.id}>{message.id} · {message.text.slice(0, 60)}</option>)}</select></label></div>
        {conversation.messages.find(message => message.id === messageId) && <blockquote>{conversation.messages.find(message => message.id === messageId)!.text}</blockquote>}
        <label className="lifecycle-reason">记录原因<textarea maxLength={500} value={reason} onChange={event => { setReason(event.target.value); dirty(); }} /></label>
        <label className="lifecycle-check"><input type="checkbox" checked={ack} onChange={event => setAck(event.target.checked)} />我已核对当前原话、主要意图和阶段</label>
        <div className="lifecycle-actions"><button type="submit" className="button primary">保存状态记录</button><button type="button" className="text-button" onClick={onUnderstanding}>打开语义核对</button><button type="button" className="text-button" onClick={onSampleMessage}>添加虚构后续消息</button></div>
        {feedback && <p role={failed ? 'alert' : 'status'}>{feedback}</p>}
      </form>
      <details className="lifecycle-history"><summary>查看轨迹历史（{lifecycle.events.length}）</summary><ol>{lifecycle.events.slice().reverse().map(event => <li key={event.id}><div><strong>v{event.version} · {event.command === 'import' ? '导入样例' : event.command === 'message' ? '新消息观察' : lifecycleCommands[event.command]}</strong><span>{event.previous ? lifecycleNames[event.previous.phase] + ' → ' : ''}{lifecycleNames[event.next.phase]}</span></div><p>{event.previous && <>{event.previous.topic} / {lifecycleIntentNames[event.previous.intent]} → </>}{event.next.topic} / {lifecycleIntentNames[event.next.intent]}</p><p>{event.reason}</p><small>{event.source === 'operator_review' ? '人工核对' : '本地观察'} · {event.recordedAt ? new Date(event.recordedAt).toLocaleString('zh-CN') : '记录时间未知'} · {event.ruleVersion}</small><details><summary>查看冻结原话（{event.evidence.length}）</summary>{event.evidence.map(message => <blockquote key={message.id}><p>{message.text}</p><small>{message.id} · 消息时间：{message.occurredAt || '未知'}</small></blockquote>)}</details></li>)}</ol></details>
      <p className="muted">本地内存预览；刷新会清空。结束不代表问题已解决，也不改变人工处理权。</p>
    </div>
  </details>;
}
