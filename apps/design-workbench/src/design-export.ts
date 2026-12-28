export type PreparedExport = {
  id: string; url: string; filename: string; mediaType: string; byteLength: number;
  sha256: string; expiresAt: number; width?: number; height?: number;
};
export type ExportInput = { kind: 'audience_demo' | 'expansion_demo'; filename: string; content: string }
  | { kind: 'creative_preview'; filename: string; content: string; width: number; height: number };

export async function prepareDesignExport(input: ExportInput): Promise<PreparedExport> {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 10000);
  try {
    const response = await fetch('./__design_exports', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(input), signal: controller.signal });
    let value;
    try { value = await response.json(); } catch { throw new Error('导出服务暂时不可用，当前编辑内容已保留。'); }
    if (!response.ok) throw new Error(value.error || '导出准备失败，请保留输入后重试。');
    if (typeof value.url !== 'string' || !/^\/__design_exports\/[a-f0-9-]{36}$/.test(value.url)) throw new Error('导出服务返回了无效文件地址。');
    return { ...value, url: '.' + value.url };
  } catch (error) {
    if (error instanceof Error && error.name === 'AbortError') throw new Error('导出准备超时，当前输入已保留。');
    if (error instanceof TypeError) throw new Error('导出服务暂时不可用，当前编辑内容已保留。');
    throw error;
  } finally { clearTimeout(timeout); }
}
