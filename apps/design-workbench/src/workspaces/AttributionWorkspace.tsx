import { useRef, useState } from 'react';
import { Download, FileSpreadsheet, Upload } from 'lucide-react';
import { PageHeader } from '../components/Shared';
import { downloadFile } from '../growth-service';
import { analyzeOrders, exampleCsv, limits, models, type OrderReport } from '../order-attribution';
import '../member.css';
import '../attribution.css';

const sample = analyzeOrders(exampleCsv);
const number = new Intl.NumberFormat('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const money = (minor: number) => number.format(minor / 100);

function Amount({ value, total }: { value: number; total: number }) {
  const share = total ? value / total * 100 : 0;
  const percent = share > 0 && share < 0.1 ? '<0.1%' : Number(share.toFixed(1)) + '%';
  return <td>
    <div className="attr-value"><b>{money(value)}</b><span>{total ? percent : '—'}</span></div>
    <div className="attr-bar" aria-hidden="true"><i style={{ width: share + '%' }} /></div>
  </td>;
}

function Comparison({ report, source }: { report: OrderReport; source: string }) {
  const [byAd, setByAd] = useState(false);
  const [limit, setLimit] = useState(50);
  const rows = byAd ? report.ads : report.channels;
  const label = byAd ? '广告' : '渠道';
  return <section className="mp-panel attr-results" aria-label="多模型归因分析">
    <div className="mp-between">
      <div>
        <h2>多模型归因分析</h2>
        <p className="attr-source" role="status">
          {source ? <b>{source}</b> : <span>示例数据</span>}
          {report.count} 笔订单 · 成交总额 {money(report.total)} {report.currency}
        </p>
      </div>
      <div className="attr-switch" role="group" aria-label="查看贡献">
        {[false, true].map(ad => <button key={String(ad)} aria-pressed={byAd === ad}
          onClick={() => { setByAd(ad); setLimit(50); }}>{ad ? '按广告' : '按渠道'}</button>)}
      </div>
    </div>
    <div className="attr-scroll">
      <table aria-label={label + '成交金额贡献对比'}>
        <thead><tr>
          <th scope="col">{label}名称<small>按线性分配金额排序</small></th>
          {models.map(model => <th scope="col" key={model.id}>{model.name}<small>{model.help}</small></th>)}
        </tr></thead>
        <tbody>{rows.slice(0, limit).map(row => <tr key={row.key}>
          <th scope="row">{!row.channel ? '未归因' : byAd ? row.ad || '未记录广告名称' : row.channel}
            {byAd && row.channel && <small>{row.channel}</small>}
          </th>
          {models.map(model => <Amount key={model.id} value={row.amounts[model.id]} total={report.total} />)}
        </tr>)}</tbody>
      </table>
    </div>
    {rows.length > limit && <button className="text-button" onClick={() => setLimit(limit + 50)}>查看更多{label}（已显示 {limit} / {rows.length}）</button>}
    <p className="attr-note">每列单独分配同一笔成交金额，百分比表示占成交总额的比例。
      {report.unmatched > 0 && '有 ' + report.unmatched + ' 笔订单没有点击记录，已列为未归因。'}
    </p>
  </section>;
}

export function AttributionWorkspace() {
  const [report, show] = useState<OrderReport | null>(sample);
  const [source, setSource] = useState('');
  const [error, warn] = useState('');
  const picker = useRef<HTMLInputElement>(null);
  const serial = useRef(0);

  async function open(file?: File) {
    const ticket = ++serial.current;
    warn('');
    setSource(file?.name || '');
    if (!file) { show(sample); return; }
    show(null);
    try {
      if (file.size > limits.bytes) throw new Error('请选择不超过 10 MB 的 CSV 文件。');
      const buffer = await file.arrayBuffer();
      if (ticket !== serial.current) return;
      let csv: string;
      try { csv = new TextDecoder('utf-8', { fatal: true }).decode(buffer); }
      catch { throw new Error('请将表格另存为 CSV UTF-8 格式后重新导入。'); }
      show(analyzeOrders(csv));
    } catch (e) {
      if (ticket === serial.current) warn(e instanceof Error ? e.message : '无法读取该文件，请重新选择。');
    }
  }

  return <section className="mp attr">
    <PageHeader title="效果监测优化" description="导入成交前的广告点击记录，比较各渠道和广告对成交金额的贡献。" />
    <section className="mp-panel attr-input">
      <div className="mp-between">
        <div>
          <h2><FileSpreadsheet size={19} aria-hidden="true" />订单点击明细</h2>
          <p>每次点击填一行，同一订单只计算一次成交金额。</p>
        </div>
        <div className="mp-inline">
          <button className="text-button" onClick={() => downloadFile('订单点击明细模板.csv', exampleCsv)}>
            <Download size={16} aria-hidden="true" />下载模板
          </button>
          <input hidden type="file" accept=".csv,text/csv" ref={picker} aria-label="订单点击明细 CSV"
            onChange={e => { const file = e.target.files?.[0]; e.target.value = ''; if (file) void open(file); }} />
          <button className="button primary" onClick={() => picker.current?.click()}>
            <Upload size={16} aria-hidden="true" />{source ? '重新导入 CSV' : '导入 CSV 分析'}
          </button>
        </div>
      </div>
      <details>
        <summary>表格怎么填？</summary>
        <p>下载模板，把示例替换为同一币种的已成交订单。保留订单号、成交金额、点击顺序、渠道和广告名称五列。</p>
        <p>例如，订单 A001 成交 200 元，先点了 TikTok 广告，再点了 Google 广告。填两行，订单号都写 A001，金额都写 200，点击顺序依次写 1 和 2。</p>
        <p>没有点击记录的订单只填一行，后三列留空。文件只在当前浏览器计算，无需提供姓名或手机号。</p>
      </details>
      {error && <div className="mp-error" role="alert">{source} 导入失败。{error} <button className="text-button" onClick={() => void open()}>查看示例</button></div>}
    </section>
    {report ? <Comparison report={report} source={source} /> : !error && <p role="status">正在分析订单…</p>}
  </section>;
}
