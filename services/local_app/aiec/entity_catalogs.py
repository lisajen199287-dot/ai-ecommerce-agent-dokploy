"""Versioned operator reference terms; literal matching never verifies user claims."""
from collections import deque
import json
from .store import Failure,digest,encode,now

KINDS=('brand','product','variant')
ENGINE='literal_entity_reference_catalog_v1'
MAX_ENTRIES=500
MAX_ALIASES=5000

def bounded(value,maximum,label):
    if not isinstance(value,str) or not value.strip() or not 1<=len(value)<=maximum or any(ord(c)<32 for c in value):raise Failure(422,label+'需为完整、有界的可读文字。')
    try:value.encode('utf-8')
    except UnicodeError:raise Failure(422,label+'包含无效Unicode，未替换。') from None
    return value

def literal_matches(text,entries):
    """Aho–Corasick over original code points, with ASCII name boundaries."""
    nodes=[dict(next={},fail=0,out=[])]
    for entry in entries:
        for alias in entry['aliases']:
            state=0
            for char in alias:
                target=nodes[state]['next'].get(char)
                if target is None:target=len(nodes);nodes[state]['next'][char]=target;nodes.append(dict(next={},fail=0,out=[]))
                state=target
            nodes[state]['out'].append((entry,alias))
    queue=deque(nodes[0]['next'].values())
    while queue:
        state=queue.popleft()
        for char,target in nodes[state]['next'].items():
            queue.append(target);fallback=nodes[state]['fail']
            while fallback and char not in nodes[fallback]['next']:fallback=nodes[fallback]['fail']
            nodes[target]['fail']=nodes[fallback]['next'].get(char,0)
            nodes[target]['out'].extend(nodes[nodes[target]['fail']]['out'])
    found=[];state=0
    def word(char):return char.isascii() and (char.isalnum() or char=='_')
    for end,char in enumerate(text,1):
        while state and char not in nodes[state]['next']:state=nodes[state]['fail']
        state=nodes[state]['next'].get(char,0)
        for entry,alias in nodes[state]['out']:
            start=end-len(alias)
            if word(alias[0]) and start and word(text[start-1]) or word(alias[-1]) and end<len(text) and word(text[end]):continue
            found.append(dict(entry_id=entry['id'],kind=entry['kind'],canonical_name=entry['canonical_name'],alias=alias,start=start,end=end))
            if len(found)>10000:raise Failure(413,'参考词表在此原话中命中超过10000项；未截断。')
    groups={}
    for item in found:groups.setdefault((item['start'],item['end']),[]).append(item)
    candidates=[];ambiguous=[]
    for items in groups.values():
        if len({(x['kind'],x['entry_id']) for x in items})>1:ambiguous.append(dict(reason='same_alias_multiple_referents',candidates=items))
        else:candidates.append(items[0])
    if len(candidates)>2000:raise Failure(413,'同类参考候选超过2000项，未作截断或任意选择。')
    blocked=set()
    for i,left in enumerate(candidates):
        for right in candidates[i+1:]:
            if left['kind']!=right['kind'] or left['entry_id']==right['entry_id']:continue
            crossing=left['start']<right['start']<left['end']<right['end'] or right['start']<left['start']<right['end']<left['end']
            if crossing:
                ambiguous.append(dict(reason='crossing_reference_aliases',candidates=[left,right]))
                if len(ambiguous)>2000:raise Failure(413,'重叠歧义超过2000组；未任意选择或截断。')
                blocked.update((e['kind'],e['entry_id'],e['start'],e['end']) for e in [left,right])
    candidates=[e for e in candidates if (e['kind'],e['entry_id'],e['start'],e['end']) not in blocked]
    selected=[]
    for item in sorted(candidates,key=lambda e:(-(e['end']-e['start']),e['start'],e['kind'],e['entry_id'])):
        if any(e['kind']==item['kind'] and e['start']<item['end'] and item['start']<e['end'] for e in selected):continue
        # Do not choose a shorter alias inside an explicitly ambiguous longer one.
        if any(e['kind']==item['kind'] and e['start']<=item['start'] and item['end']<=e['end'] for g in ambiguous for e in g['candidates']):continue
        selected.append(item)
    offsets=[0]
    for char in text:offsets.append(offsets[-1]+(2 if ord(char)>65535 else 1))
    for item in found:
        item['position']=dict(start=offsets[item['start']],end=offsets[item['end']],offset_unit='utf16_code_unit')
    return dict(matches=sorted(selected,key=lambda e:(e['start'],e['end'],e['kind'])),ambiguous=ambiguous)

class EntityCatalogs:
    def __init__(self,support):
        self.support=support;self.store=support.store;self.contracts=support.contracts
    def initialize(self):
        with self.store.connection() as db:db.execute('CREATE TABLE IF NOT EXISTS entity_catalog_heads(workspace TEXT,id TEXT,ref TEXT NOT NULL,PRIMARY KEY(workspace,id))')
    def guard(self,db,actor,w,write=False):
        self.support.guard(db,actor,w,'support.draft' if write else 'support.read')
        return self.support.access.guard(db,actor,w,'policy.prepare' if write else 'policy.read')
    def read(self,db,actor,w,ref,current=False):
        self.guard(db,actor,w);self.contracts.definition('common.schema.json','VersionRef',ref);v,_=self.store.object(db,w,ref['id'],'entity_reference_catalog',ref)
        if self.store.origin(db,w,ref['id'])!='first_party':raise Failure(403,'实体参考词表已撤回。','policy_unconfirmed')
        if digest({k:x for k,x in v.items() if k!='version'})!=ref['sha256']:raise Failure(409,'实体参考词表摘要不同。','version_conflict')
        if current:
            row=db.execute('SELECT ref FROM entity_catalog_heads WHERE workspace=? AND id=?',(w,v['catalog_id'])).fetchone()
            if not row or json.loads(row[0])!=ref or not v['active']:raise Failure(409,'参考词表已暂停或改版，请选择当前版本。','version_conflict')
        return v
    def current(self,db,actor,w,identifier):
        self.guard(db,actor,w);row=db.execute('SELECT ref FROM entity_catalog_heads WHERE workspace=? AND id=?',(w,identifier)).fetchone()
        if not row:raise Failure(404,'实体参考词表不可访问。','not_found')
        return self.read(db,actor,w,json.loads(row[0]))
    def save(self,db,actor,w,identifier,p):
        self.guard(db,actor,w,True);self.contracts.definition('common.schema.json','Id',identifier)
        if not isinstance(p,dict) or set(p)!={'name','entries','active','confirmed_reference_content','expected_version'} or type(p['active']) is not bool or p['confirmed_reference_content'] is not True:raise Failure(422,'词表需明确名称、完整词条、启停与参考内容确认。')
        bounded(p['name'],200,'词表名称')
        if not isinstance(p['entries'],list) or not 1<=len(p['entries'])<=MAX_ENTRIES:raise Failure(422,'词表需1至500条词条。')
        entries=[];ids=set();aliases=0
        for e in p['entries']:
            if not isinstance(e,dict) or set(e)!={'id','kind','canonical_name','aliases'}:raise Failure(422,'词条需标识、品牌/商品/规格、规范名称与明确别名。')
            self.contracts.definition('common.schema.json','Id',e['id'])
            if e['id'] in ids or not isinstance(e['kind'],str) or e['kind'] not in KINDS:raise Failure(422,'词条标识不能重复，类型需为品牌、商品或规格。')
            ids.add(e['id']);bounded(e['canonical_name'],1000,'规范名称')
            if not isinstance(e['aliases'],list) or not 1<=len(e['aliases'])<=20 or any(not isinstance(a,str) for a in e['aliases']) or len(set(e['aliases']))!=len(e['aliases']):raise Failure(422,'每个词条需1至20个不重复的明确别名。')
            for alias in e['aliases']:bounded(alias,1000,'别名')
            aliases+=len(e['aliases']);entries.append(dict(e))
        if aliases>MAX_ALIASES or len(encode(p).encode())>1048576:raise Failure(413,'参考词表超过5000别名或1MiB；未截断。')
        row=db.execute('SELECT ref FROM entity_catalog_heads WHERE workspace=? AND id=?',(w,identifier)).fetchone();old=json.loads(row[0]) if row else None
        if p['expected_version'] is not None:self.contracts.definition('common.schema.json','VersionRef',p['expected_version'])
        if old!=p['expected_version']:raise Failure(409,'参考词表已有新版本，请载入当前内容。','version_conflict')
        if old:self.read(db,actor,w,old)
        if not old and db.execute('SELECT count(*) FROM entity_catalog_heads WHERE workspace=?',(w,)).fetchone()[0]>=100:raise Failure(413,'每个空间最多100份实体参考词表。')
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='entity_reference_catalog'",(w,)).fetchone()[0]>=2000:raise Failure(413,'实体参考词表最多2000版本，旧版本未删除。')
        v=self.store.put(db,w,'entity_reference_catalog',dict(catalog_id=identifier,name=p['name'],entries=entries,active=p['active'],confirmed_reference_content=True,method=ENGINE,matching='exact_unicode_aliases_with_ascii_name_boundaries',scope='operator_supplied_reference_for_local_analysis',created_by=actor,created_at=now(),source_versions=[]),revision=old['revision']+1 if old else 1)
        db.execute('INSERT OR REPLACE INTO entity_catalog_heads VALUES(?,?,?)',(w,identifier,encode(v['version'])));return v
    def match(self,db,actor,w,ref,text,current=True):
        value=self.read(db,actor,w,ref,current)
        if not isinstance(text,str) or len(text)>32000:raise Failure(413,'单条参考匹配原话最多32000字符，未截断。')
        try:text.encode('utf-8')
        except UnicodeError:raise Failure(422,'原话包含无效Unicode。') from None
        result=literal_matches(text,value['entries']);result.update(catalog_version=ref,identity_or_business_claim_verified=False)
        return result
