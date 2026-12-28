// Independent fictional CSV fixtures for product interaction design.
export const productCsvSample = '\uFEFF' + [
  'store_id,product_id,variant_id,title,sku,unit_price,currency,inventory_tracking,inventory_quantity,status',
  'DEMO-STORE-A,P001,90071992547409931," Folding camp table, small ",DEMO-CT-001,049.90,usd,tracked,120,ACTIVE',
  'DEMO-STORE-A,P001,90071992547409931,"Folding camp table, small",DEMO-CT-001,49.90,USD,tracked,120,active',
  'DEMO-STORE-A,P002,V002,Trail Pack,DEMO-BP-002,39.90,USD,tracked,0,active',
  'DEMO-STORE-A,P003,V003,Travel Organizer,DEMO-OR-003,12.90,USD,untracked,,draft',
  'DEMO-STORE-A,P004,V004,"Portable lamp\nwith handle",DEMO-LT-004,29.90,USD,,,active',
  'DEMO-STORE-A,P005,V005,Picnic Mat,DEMO-PM-005,30.00,USD,tracked,10,active',
  'DEMO-STORE-A,P005,V005,Picnic Mat,DEMO-PM-005,31.00,USD,tracked,10,active',
  'DEMO-STORE-B,P010,90071992547409931,Camp Table International,DEMO-CT-010,59.90,EUR,tracked,20,active',
  'DEMO-STORE-A,P006,V006,Camp Chair,DEMO-CH-006,,USD,tracked,5,active',
  'DEMO-STORE-A,P007,V007,Trail Bottle,DEMO-TB-007,9.90,ZZZ,tracked,7,active',
  '',
  '',
].join('\r\n');
export const malformedCsvSample = 'store_id,product_id,variant_id,title\r\nDEMO-STORE-A,P001,V001,"Unclosed title';
