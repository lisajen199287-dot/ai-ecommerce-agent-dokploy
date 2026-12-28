import test from 'node:test';
import assert from 'node:assert/strict';
import { parseCsv, autoMap, defaultRules, normalizeProducts, validateMapping, validateConnector, emptyConnector, preparationFingerprint, type DataSource } from '../src/data-preparation.ts';
import { productCsvSample } from '../src/data-fixtures.ts';

function source(text = productCsvSample): DataSource {
  const parsed = parseCsv(text); assert.ok(parsed.document, parsed.error || 'document');
  return { id: 'fixture', name: 'fictional.csv', origin: 'fictional', sha256: 'a'.repeat(64), byteLength: new TextEncoder().encode(text).length, loadedAt: '2026-10-29T12:00:00Z', delimiter: ',', text, document: parsed.document };
}
test('CSV识别引号逗号、转义引号、多行和BOM，保留实际行号', () => {
  const parsed = parseCsv('\uFEFFid,title\r\n1,"A, B"\r\n2,"line 1\r\nline ""2"""\r\n');
  assert.deepEqual(parsed.document?.headers, ['id', 'title']);
  assert.equal(parsed.document?.records[0].cells[1], 'A, B');
  assert.equal(parsed.document?.records[1].cells[1], 'line 1\r\nline "2"');
  assert.equal(parsed.document?.records[1].startLine, 3); assert.equal(parsed.document?.records[1].endLine, 4);
});
test('不完整引号、字段数变化及重名表头不形成可用文档', () => {
  for (const text of ['id,title\n1,"bad', 'id,title\n1,A,extra', 'id, id\n1,2', 'id,title\n1,"A"suffix']) {
    const parsed = parseCsv(text); assert.equal(parsed.document, null); assert.ok(parsed.error);
  }
});
test('500条数据加表头可读，501条在边界处被明确拒绝', () => {
  assert.equal(parseCsv('id,title\n' + Array.from({ length: 500 }, (_, index) => `${index},Title`).join('\n')).document?.records.length, 500);
  assert.equal(parseCsv('id,title\n' + Array.from({ length: 501 }, (_, index) => `${index},Title`).join('\n')).document, null);
});
test('相同规格按账户区分，超大外部ID不经浮点转换；冲突整组排除', () => {
  const input = source(), mapping = autoMap(input.document.headers);
  const result = normalizeProducts(input, mapping, defaultRules);
  assert.deepEqual(result.summary, { input: 10, retained: 5, merged: 1, rejected: 4, unknownInventory: 1 });
  assert.equal(result.output.filter(row => row.variantId === '90071992547409931').length, 2);
  assert.ok(result.rows.filter(row => row.normalized?.variantId === 'V005').every(row => row.disposition === 'rejected'));
  assert.equal(result.summary.input, result.summary.retained + result.summary.merged + result.summary.rejected);
});
test('零库存、未知和未追踪分别保留；金额缺失不补0', () => {
  const input = source(), result = normalizeProducts(input, autoMap(input.document.headers), defaultRules);
  assert.equal(result.output.find(row => row.variantId === 'V002')?.quantity, 0);
  assert.equal(result.output.find(row => row.variantId === 'V003')?.quantityState, 'not_applicable');
  assert.equal(result.output.find(row => row.variantId === 'V004')?.quantityState, 'unknown');
  assert.equal(result.rows.find(row => row.normalized?.variantId === 'V006')?.disposition, 'rejected');
  assert.equal(result.output[0].price, '49.90');
});
test('未启用去重时不擅自选一行，规则改变使输入指纹变化', () => {
  const input = source(), mapping = autoMap(input.document.headers), rules = { ...defaultRules, mergeExact: false };
  const result = normalizeProducts(input, mapping, rules);
  assert.deepEqual(result.summary, { input: 10, retained: 4, merged: 0, rejected: 6, unknownInventory: 1 });
  assert.notEqual(preparationFingerprint(input, mapping, rules), preparationFingerprint(input, mapping, defaultRules));
  assert.equal(input.document.records[0].cells[5], '049.90');
});
test('映射错误明确指出缺失或重复来源列', () => {
  const input = source(), mapping = autoMap(input.document.headers);
  assert.ok(validateMapping({ ...mapping, variantId: null }, input.document.headers.length).variantId);
  assert.ok(validateMapping({ ...mapping, sku: mapping.variantId }, input.document.headers.length).sku);
  assert.throws(() => normalizeProducts(input, { ...mapping, currency: null }, defaultRules));
});
test('身份空格不自动改写，安全范围内负库存保留', () => {
  const text = 'store_id,product_id,variant_id,title,price,currency,tracking,quantity\nA,P,V,Title,0.00,USD,tracked,-2\n A,P,V2,Title,1.00,USD,tracked,2';
  const input = source(text), result = normalizeProducts(input, autoMap(input.document.headers), defaultRules);
  assert.equal(result.output.length, 1); assert.equal(result.output[0].quantity, -2);
  assert.equal(result.rows[1].normalized?.accountId, ' A'); assert.equal(result.rows[1].disposition, 'rejected');
});
test('配置校验不接受URL内凭据或无效端口，也不会发起连接', () => {
  assert.ok(validateConnector({ ...emptyConnector, name: 'API', baseUrl: 'https://user:secret@example.invalid' }).baseUrl);
  assert.ok(validateConnector({ ...emptyConnector, name: 'API', baseUrl: 'https://example.invalid?token=x' }).baseUrl);
  assert.deepEqual(validateConnector({ ...emptyConnector, name: 'API', baseUrl: 'https://example.invalid/api' }), {});
  assert.ok(validateConnector({ ...emptyConnector, name: 'SQL', kind: 'mysql', host: 'db.example.invalid', database: 'demo', port: '65536' }).port);
});
