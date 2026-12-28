import { createHash, randomUUID } from 'node:crypto';

export const exportPrefix = '/__design_exports';
const pngSignature = Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]);
const allowedDimensions = new Set(['1080x1080', '1080x1350', '1200x628']);

class ExportError extends Error {
  constructor(status, message) { super(message); this.status = status; }
}

function decodeExport(input) {
  if (!input || typeof input !== 'object' || typeof input.content !== 'string') throw new ExportError(400, '缺少有效导出内容。');
  if (input.kind === 'audience_demo') {
    const versionMatch = /^aiec-demo-audience-v([1-9]\d{0,5})\.json$/.exec(input.filename);
    if (!versionMatch) throw new ExportError(400, '演示人群包文件名无效。');
    const bytes = Buffer.from(input.content, 'utf8');
    if (bytes.length > 65536) throw new ExportError(413, '演示人群包超过64KB。');
    let value;
    try { value = JSON.parse(input.content); } catch { throw new ExportError(400, '人群包不是有效JSON。'); }
    if (!value || typeof value !== 'object' || value.kind !== 'fictional_design_review_only' || value.version !== Number(versionMatch[1]) || !Array.isArray(value.sample_ids)
      || value.count !== value.sample_ids.length || value.count > 8
      || new Set(value.sample_ids).size !== value.sample_ids.length
      || value.sample_ids.some(id => typeof id !== 'string' || !/^DEMO-U0[1-8]$/.test(id))) {
      throw new ExportError(422, '当前预览只接受最多8个唯一虚构样本ID。');
    }
    return { bytes, filename: input.filename, mediaType: 'application/json; charset=utf-8' };
  }
  if (input.kind === 'expansion_demo') {
    const versionMatch = /^aiec-demo-expansion-v([1-9]\d{0,5})\.json$/.exec(input.filename);
    if (!versionMatch) throw new ExportError(400, '扩展演示包文件名无效。');
    const bytes = Buffer.from(input.content, 'utf8');
    if (bytes.length > 65536) throw new ExportError(413, '扩展演示包超过64KB。');
    let value; try { value = JSON.parse(input.content); } catch { throw new ExportError(400, '扩展包不是有效JSON。'); }
    const virtual = id => typeof id === 'string' && /^DEMO-(U0[1-8]|C0[1-4])$/.test(id);
    if (!value || value.kind !== 'fictional_design_review_only' || value.version !== Number(versionMatch[1]) || value.algorithm !== 'demo-pairwise-weighted-mean-v1'
      || !Array.isArray(value.sample_ids) || value.count !== value.sample_ids.length || value.count > 12 || new Set(value.sample_ids).size !== value.sample_ids.length || value.sample_ids.some(id => !virtual(id))
      || !Array.isArray(value.excluded_seed_ids) || !Array.isArray(value.seed_ids) || !value.seed_ids.length || value.seed_ids.some(id => !virtual(id) || !value.excluded_seed_ids.includes(id)) || value.sample_ids.some(id => value.excluded_seed_ids.includes(id))) {
      throw new ExportError(422, '扩展演示仅接受登记虚构ID，输出必须排除全部种子ID。');
    }
    return { bytes, filename: input.filename, mediaType: 'application/json; charset=utf-8' };
  }
  if (input.kind === 'creative_preview') {
    if (!/^aiec-design-creative-v[1-9]\d{0,5}\.png$/.test(input.filename)) throw new ExportError(400, '创意预览文件名无效。');
    if (!/^[A-Za-z0-9+/]*={0,2}$/.test(input.content) || input.content.length % 4 !== 0) throw new ExportError(400, 'PNG编码无效。');
    const bytes = Buffer.from(input.content, 'base64');
    if (bytes.length > 8 * 1024 * 1024) throw new ExportError(413, '创意预览超过8MB。');
    if (bytes.length < 45 || !bytes.subarray(0, 8).equals(pngSignature)
      || bytes.toString('ascii', 12, 16) !== 'IHDR' || bytes.toString('ascii', bytes.length - 8, bytes.length - 4) !== 'IEND') {
      throw new ExportError(422, '文件没有有效PNG容器标识。');
    }
    const width = bytes.readUInt32BE(16), height = bytes.readUInt32BE(20);
    if (!allowedDimensions.has(`${width}x${height}`) || input.width !== width || input.height !== height) throw new ExportError(422, 'PNG尺寸与预览规格不一致。');
    return { bytes, filename: input.filename, mediaType: 'image/png', width, height };
  }
  throw new ExportError(400, '不支持的设计导出类型。');
}

export function createExportStore({ now = Date.now, ttlMs = 15 * 60 * 1000, maxEntries = 20, maxBytes = 20 * 1024 * 1024 } = {}) {
  const files = new Map();
  const purge = () => { for (const [id, value] of files) if (value.expiresAt <= now()) files.delete(id); };
  const metadata = file => ({ id: file.id, url: `${exportPrefix}/${file.id}`, filename: file.filename, mediaType: file.mediaType, byteLength: file.bytes.length, sha256: file.sha256, expiresAt: file.expiresAt, width: file.width, height: file.height });
  return {
    create(input) {
      const data = decodeExport(input); purge();
      if (data.bytes.length > maxBytes) throw new ExportError(413, '导出超过当前预览存储限制。');
      const sha256 = createHash('sha256').update(data.bytes).digest('hex');
      const existing = [...files.values()].find(file => file.sha256 === sha256 && file.filename === data.filename && file.mediaType === data.mediaType);
      if (existing) return metadata(existing);
      const total = () => [...files.values()].reduce((sum, item) => sum + item.bytes.length, 0);
      while (files.size && (files.size >= maxEntries || total() + data.bytes.length > maxBytes)) files.delete(files.keys().next().value);
      const id = randomUUID();
      const file = { ...data, id, expiresAt: now() + ttlMs, sha256 };
      files.set(id, file);
      return metadata(file);
    },
    get(id) { purge(); return files.get(id); },
    clear() { files.clear(); },
  };
}

export function createExportMiddleware(store, { allowedOrigins = ['http://127.0.0.1:5175', 'http://localhost:5175'], bodyLimit = 12 * 1024 * 1024 } = {}) {
  const json = (res, status, value) => { res.statusCode = status; res.setHeader('Content-Type', 'application/json; charset=utf-8'); res.setHeader('Cache-Control', 'no-store'); res.setHeader('X-Content-Type-Options', 'nosniff'); res.end(JSON.stringify(value)); };
  return (req, res, next = () => { res.statusCode = 404; res.end(); }) => {
    const path = req.url?.split('?')[0];
    if (!path?.startsWith(exportPrefix)) return next();
    if (req.method === 'POST' && path === exportPrefix) {
      if (!allowedOrigins.includes(req.headers.origin)) return json(res, 403, { error: '仅接受当前本机预览发起的导出。' });
      if (req.headers['content-type']?.split(';')[0] !== 'application/json') return json(res, 415, { error: '请以JSON提交导出内容。' });
      let length = 0, rejected = false; const chunks = [];
      req.on('data', chunk => {
        if (rejected) return;
        length += chunk.length;
        if (length > bodyLimit) { rejected = true; chunks.length = 0; json(res, 413, { error: '导出请求过大。' }); }
        else chunks.push(chunk);
      });
      req.on('end', () => {
        if (rejected) return;
        try {
          let input;
          try { input = JSON.parse(Buffer.concat(chunks).toString('utf8')); } catch { throw new ExportError(400, '导出请求不是有效JSON。'); }
          json(res, 201, store.create(input));
        } catch (error) { json(res, error.status || 500, { error: error.status ? error.message : '导出准备未完成，请保留输入后重试。' }); }
      });
      return;
    }
    const match = path.match(/^\/__design_exports\/([a-f0-9-]{36})$/);
    if (req.method === 'GET' && match) {
      const file = store.get(match[1]);
      if (!file) return json(res, 404, { error: '导出链接已过期或服务已重启，请重新准备。' });
      res.setHeader('Content-Type', file.mediaType);
      res.setHeader('Content-Disposition', `attachment; filename="${file.filename}"`);
      res.setHeader('Content-Length', file.bytes.length);
      res.setHeader('Cache-Control', 'no-store');
      res.setHeader('X-Content-Type-Options', 'nosniff');
      res.setHeader('X-Content-SHA256', file.sha256);
      res.end(file.bytes); return;
    }
    json(res, 405, { error: '该设计导出路径不支持此操作。' });
  };
}

// This middleware belongs to the loopback design preview, not a production API.
export function designExportsPlugin() {
  const attach = (server, port) => {
    const store = createExportStore();
    server.middlewares.use(createExportMiddleware(store, { allowedOrigins: [`http://127.0.0.1:${port}`, `http://localhost:${port}`] }));
    server.httpServer?.once('close', () => store.clear());
  };
  return {
    name: 'aiec-design-exports',
    configureServer: server => attach(server, server.config.server.port || 5175),
    configurePreviewServer: server => attach(server, server.config.preview.port || 5175),
  };
}
