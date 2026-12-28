import { command, localRequest, type Session, type Job, type Connection, type Snapshot, type Version } from './local-api.ts';
import { csvMapping, type CsvImportDraft } from './local-datasets.ts';

// Both the guided import and the advanced data workspace use the same reader and checks.
export async function importCsvSource(value: CsvImportDraft, session: Session, workspace: string,
    currentSource: () => void, setStatus: (status: string) => void,
    awaitJob: (job: Job) => Promise<{ connection?: Connection; snapshot?: Snapshot }>) {
    const base = '/v1/workspaces/' + workspace;
    const {text,name,kind}=value;
    const definition=csvMapping(value);
    setStatus('保存字段映射');
    const mapping = await command<{ definition: { version: Version } }>(base + '/business-policies', session.token, { name: name + ' / 字段映射', purpose: 'analytics', definition });
    currentSource();
    const bytes = new TextEncoder().encode(text);
    const hash = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', bytes))).map(v => v.toString(16).padStart(2, '0')).join('');
    currentSource();
    const form = new FormData(); form.append('purpose', 'source_data'); form.append('file', new Blob([bytes], { type: 'text/csv' }), name);
    const artifact = await localRequest<{ version: Version }>(base + '/artifacts', session.token, { method: 'POST', headers: { 'Idempotency-Key': hash }, body: form });
    currentSource();
    setStatus('保存CSV连接');
    const sources = await localRequest<{ items: { profile: { expected_version: Version | null }; connection: Connection }[] }>('/local/workspaces/' + workspace + '/api-sources', session.token);
    currentSource();
    const previous = sources.items.find(item => item.connection?.id === artifact.version.id);
    const saved = await command<{ data: { connection: Connection } }>(base + '/connections/' + artifact.version.id, session.token,
      { name: name.slice(0,100), connector:'csv', account:null, credential_binding_id:null, mapping_version:mapping.definition.version,
        expected_version:previous?.profile.expected_version || null, source:{kind:'csv',file:artifact,encoding:'utf-8',delimiter:',',header:true} }, 'PUT');
    currentSource();
    setStatus('验证CSV读取');
    const probe = await command<Job>(base + '/connections/' + saved.data.connection.id + ':test', session.token,
      { expected_connection_revision:saved.data.connection.revision, required_capabilities:['read_uploaded_records'] });
    currentSource();
    const verified = await awaitJob(probe);
    currentSource();
    if (!verified.connection) throw new Error('CSV验证尚未返回连接版本，请在来源连接中核对任务。');
    setStatus('读取CSV固定版本');
    const job = await command<Job>(base + '/datasets', session.token, { name, dataset_kind: kind,
      source: { mode:'connection',connection_id:verified.connection.id,expected_connection_revision:verified.connection.revision,resource_key:'records',window:null },
      mapping_version: mapping.definition.version, purpose: 'analytics', maximum_records: 500 });
    currentSource();
    const result = await awaitJob(job);
    currentSource();
    return result;
}
