import { useEffect, useState } from 'react';
import { AlertCircle, Download, RefreshCw } from 'lucide-react';
import { prepareDesignExport, type ExportInput, type PreparedExport } from '../design-export';

// Callers pass a stable request object containing a frozen export snapshot.
export function ExportDownloadPanel({ request, downloadLabel, notify }: {
  request: ExportInput; downloadLabel: string; notify: (text: string) => void;
}) {
  const [prepared, setPrepared] = useState<PreparedExport | null>(null);
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let active = true; setPrepared(null); setError('');
    prepareDesignExport(request).then(value => { if (active) setPrepared(value); }, reason => { if (active) setError(reason instanceof Error ? reason.message : '导出准备未完成，请重试。'); });
    return () => { active = false; };
  }, [request, attempt]);
  return <section className="export-download-panel" aria-label="文件下载准备">
    {error ? <div className="export-error" role="alert"><AlertCircle size={17} /><div><p>{error}</p><button className="text-button" onClick={() => setAttempt(value => value + 1)}><RefreshCw size={15} />重新准备下载</button></div></div>
      : prepared ? <><dl className="export-file-facts"><div><dt>文件</dt><dd>{prepared.filename}</dd></div><div><dt>大小</dt><dd>{prepared.byteLength.toLocaleString()}字节</dd></div><div><dt>校验值</dt><dd title={prepared.sha256}>{prepared.sha256.slice(0, 16)}…</dd></div><div><dt>链接有效至</dt><dd>{new Date(prepared.expiresAt).toLocaleTimeString('zh-CN')}</dd></div></dl>
        <a className="button primary full-width" href={prepared.url} download={prepared.filename} onClick={event => {
          if (Date.now() >= prepared.expiresAt) { event.preventDefault(); setError('下载链接已过期，重新准备即可，当前编辑内容已保留。'); setPrepared(null); return; }
          notify('文件已交给浏览器下载，请核对下载结果。');
        }}><Download size={16} />{downloadLabel}</a></>
        : <p className="export-preparing" role="status"><RefreshCw size={16} />正在按保存的版本准备文件…</p>}
    <p className="export-storage-note">文件临时保留在本机预览服务内存中，15分钟后不可继续访问；服务重启后需重新准备。</p>
  </section>;
}
