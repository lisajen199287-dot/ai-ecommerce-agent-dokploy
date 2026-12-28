import { command, localRequest, standardizationDefinition, type Field, type Version, type Quality, type Job,
  type Snapshot, type Session, type Connection, type RuleControl, type Page, type Summary } from './local-api.ts';
import { connectionReadScope, connectionResourceKey, type ApiSource } from './local-api-source.ts';
import { importCsvSource } from './import-csv-source.ts';
import type { CsvImportDraft } from './local-datasets.ts';
import { reconnectLocalContext } from './local-session.ts';

export type Context = { session: Session; workspace: string };
export type HistoryItem = Summary & { asOf: string };
export type CustomerResult = { snapshot: Snapshot; quality: Quality };
export type Input = { kind: 'csv'; draft: CsvImportDraft } | { kind: 'remote'; source: ApiSource; limit: number; name: string };
export type Plan = { fields: Field[]; identity: string[]; input: Input; controls: Record<string, RuleControl> };

export async function connect(previous = ''): Promise<Context> {
  const result = await reconnectLocalContext(() => localRequest<Session>('/local/session', '', { method: 'POST' }), previous, () => {});
  return result;
}

export function integrationService({session, workspace}: Context, check: () => void, status: (text: string) => void) {
  const base = '/v1/workspaces/' + workspace;
  const local = '/local/workspaces/' + workspace;
  const token = session.token;
  async function read<T>(path: string) {
    check();
    const data = await localRequest<T>(path, token);
    check();
    return data;
  }
  async function wait(job: Job) {
    for (let i = 0; i < 150; i++) {
      check();
      if (job.state === 'succeeded') return read<{ snapshot?: Snapshot; connection?: Connection; data?: { dataset_version?: Version } }>(base + '/jobs/' + job.id + '/result');
      if (job.state === 'failed' || job.state === 'cancelled') throw new Error(job.problems?.[0]?.detail || '处理已停止，请核对来源后重试。');
      await new Promise(resolve => setTimeout(resolve, 400));
      job = await read<Job>(base + '/jobs/' + job.id);
    }
    throw new Error('任务仍在后台运行。请到“数据与设置”的“本地运行”查看进度。');
  }
  async function report(id: string): Promise<CustomerResult> {
    const { snapshot } = await read<{snapshot: Snapshot}>(base + '/datasets/' + id + '?purpose=analytics');
    if (snapshot.kind !== 'standardized' || snapshot.base_kind !== 'consumer') throw new Error('请选择已经标准化的用户数据。');
    const quality = await read<Quality>(base + '/artifacts/' + snapshot.quality_artifact.version.id + '/content');
    if (!Array.isArray(quality.rows) || quality.rows.length !== quality.input_count)
      throw new Error('清洗记录不完整，请从导入记录重新打开。');
    return { snapshot, quality };
  }
  async function remote(input: Extract<Input, {kind: 'remote'}>) {
    const {source, name, limit} = input;
    const profile = source.profile;
    if (!source.enabled || !profile || source.active_job || source.dataset_kind !== 'consumer')
      throw new Error('来源暂不可用，请刷新后重试。');
    let connection = source.connection;
    if (!connection || profile.name !== name) {
      status('保存数据源配置');
      const result = await command<{data: {connection: Connection}}>(base + '/connections/' + (connection?.id || crypto.randomUUID()), token, {...profile, name}, 'PUT');
      check();
      connection = result.data.connection;
    }
    status('验证只读连接');
    const probe = await wait(await command<Job>(base + '/connections/' + connection.id + ':test', token,
      {expected_connection_revision: connection.revision, required_capabilities: [connectionReadScope(source)]}));
    check();
    if (!probe.connection) throw new Error('连接验证没有通过，请检查该来源的读取权限。');
    status('读取用户数据');
    return wait(await command<Job>(base + '/datasets', token, {
      name, dataset_kind:'consumer', source:{mode:'connection', connection_id:probe.connection.id,
        expected_connection_revision:probe.connection.revision, resource_key:connectionResourceKey(source), window:null},
      mapping_version:profile.mapping_version, purpose:'analytics', maximum_records:limit,
    }));
  }
  async function run({input, fields, identity, controls}: Plan) {
    const definition = standardizationDefinition(fields, controls, identity);
    check();
    const raw = input.kind === 'remote' ? await remote(input) : await importCsvSource(input.draft, session, workspace, check, status, wait);
    check();
    const snapshot = raw.snapshot;
    if (!snapshot || snapshot.kind !== 'consumer') throw new Error('未读取到用户数据，请检查数据源。');
    status('正在去重、统一格式并处理空值');
    const rule = await command<{definition:{version:Version}}>(base + '/business-policies', token,
      { name:snapshot.name.slice(0, 145) + ' / 用户数据标准化', purpose:'analytics', definition });
    check();
    const done = await wait(await command<Job>(base + '/datasets:standardize', token, {
      source_versions:[snapshot.version], rule_version:rule.definition.version, calculation_mode:'evaluation', purpose:'analytics' }));
    if (!done.data?.dataset_version) throw new Error('未收到标准化结果，请在导入记录中查看。');
    status('核对处理结果');
    return report(done.data.dataset_version.id);
  }
  async function history(cursor = ''): Promise<Page<HistoryItem>> {
    // Only read the small snapshot headers. Records and quality reports load on demand.
    const page = await read<Page<Summary>>(local + '/tags/sources?purpose=analytics&limit=8' +
      (cursor ? '&cursor=' + encodeURIComponent(cursor) : ''));
    const items = await Promise.all(page.items.map(async item => {
      const {snapshot} = await read<{snapshot: {provenance: {as_of: string}}}>(
        base + '/datasets/' + item.version.id + '?purpose=analytics');
      return {...item, asOf:snapshot.provenance.as_of};
    }));
    return {items, page:page.page};
  }
  return { run, report, history, sources: () => read<{items:ApiSource[]}>(local + '/api-sources') };
}
