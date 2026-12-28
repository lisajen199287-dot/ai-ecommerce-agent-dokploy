"""Local, reproducible marketing planning. All amounts belong to one operator-selected currency."""
from collections import defaultdict, Counter
from datetime import date, timedelta
from decimal import Decimal as D, ROUND_DOWN, ROUND_HALF_UP
from statistics import median
import re

from .store import Failure

TITLES = dict(launch='新品引爆方案', harvest='效果提升诊断报告',
              repurchase='会员复购机会洞察', winback='潜在流失用户清单')
FIELDS = {
    'launch': ('audience', 'previous', 'recent', 'selling'),
    'harvest': ('budget', 'cpa', 'margin', 'window'),
    'repurchase': ('lead', 'coupon'),
    'winback': ('idle', 'priority', 'coupon'),
}
COLUMNS = dict(launch=[6], harvest=[7, 4], repurchase=[7], winback=[6])


def require(ok, message):
    if not ok:
        raise Failure(422, message)


def text(v, name, optional=False):
    require(type(v) is str and len(v) <= 160 and (optional or v.strip()) and not any(ord(c) < 32 for c in v),
            f'{name}请填写 1 至 160 个字符。')
    return v.strip()


def number(v, name, minimum=0, maximum=100000000, integer=False):
    pattern = r'[0-9]{1,9}' if integer else r'[0-9]{1,9}(?:\.[0-9]{1,2})?'
    require(isinstance(v, str) and re.fullmatch(pattern, v), f'{name}请填' + ('整数。' if integer else '数字，最多两位小数。'))
    result = int(v) if integer else D(v)
    require(minimum <= result <= maximum, f'{name}应在 {minimum} 到 {maximum} 之间。')
    return result


def day(raw, label):
    try:
        value = date.fromisoformat(raw)
        if value.isoformat() == raw and 1900 <= value.year <= 2200:
            return value
    except (ValueError, TypeError):
        pass
    raise Failure(422, f'{label}请按 YYYY-MM-DD 填写有效日期。')


def money(value):
    return f"{D(value).quantize(D('0.01'), rounding=ROUND_HALF_UP):,.2f}"


def rate(part, total):
    return f'{D(part)*100/total:.2f}%' if total else '无法计算'


def ceiling_text(value):
    # Never round a bid above the maximum cost.
    rounded = value.quantize(D('0.01'),rounding=ROUND_DOWN)
    return money(rounded) if rounded else '低于 0.01，暂缓'


def split(amount, weights):
    """Largest remainder method. Amounts are exact to the cent, including ties."""
    total = sum(weights)
    require(total > 0, '请至少填写一条可分析的记录。')
    cents = int(amount * 100)
    shares = [D(cents) * v / total for v in weights]
    parts = [int(x) for x in shares]
    for i in sorted(range(len(parts)), key=lambda i: parts[i]-shares[i])[:cents-sum(parts)]:
        parts[i] += 1
    return [D(p)/100 for p in parts]


def check(payload):
    require(type(payload) is dict and set(payload) == {'kind','product','market','currency','asOf','params','tables','profile','tag','example'}, '请完整填写策略信息。')
    kind = text(payload['kind'], '策略')
    require(kind in TITLES, '请选择一种营销策略。')
    for key, name in [('product','商品或店铺'), ('market','市场'), ('currency','币种')]:
        text(payload[key], name)
    require(payload['currency'] in ('CNY','USD','EUR','GBP','SGD','MYR','THB','IDR','VND','PHP','JPY'), '请选择可用币种。')
    require(day(payload['asOf'], '分析日期') <= date.today()+timedelta(days=1), '请使用已经发生的分析日期。')
    require(type(payload['example']) is bool, '请说明数据来源。')
    text(payload['tag'], '会员标签', True)
    reference = payload['profile']
    if reference is not None:
        require(type(reference) is dict and set(reference)=={'id','revision','sha256'} and type(reference['id']) is str and type(reference['revision']) is int and type(reference['sha256']) is str, '请选择现有画像。')
    else:
        require(not payload['tag'], '请先选择会员画像。')
    params = payload['params']
    allowed = set(FIELDS[kind])
    # Read older submissions with explicit launch schedules without requiring them for new campaigns.
    require(type(params) is dict and (set(params)==allowed or
        (kind=='launch' and set(params)==allowed | {'budget','days'})), '请检查策略设置。')
    for k in params:
        text(params[k], '策略参数', True)
    tables = payload['tables']
    require(type(tables) is list and len(tables)==len(COLUMNS[kind]), '请按模板提供数据。')
    for i, (table, size) in enumerate(zip(tables, COLUMNS[kind])):
        require(type(table) is list and 1<=len(table)<=500, f'第 {i+1} 份数据需要 1 至 500 行。')
        for n, row in enumerate(table, 1):
            require(type(row) is list and len(row)==size, f'第 {n} 条记录列数不对。')
            for value in row:
                text(value, f'第 {n} 条记录', True)


class Report:
    def __init__(self, payload, scope=None):
        check(payload)
        self.p = payload
        self.kind = payload['kind']
        self.params = payload['params']
        self.product = payload['product'].strip()
        self.when = day(payload['asOf'], '分析日期')
        self.scope = scope
        self.metrics, self.actions, self.tables, self.notes = [], [], [], []
        self.excluded = []
        self.data = [[[v.strip() for v in row] for row in table] for table in payload['tables']]

    def metric(self, name, value):
        self.metrics.append([name, str(value)])

    def action(self, name, message):
        self.actions.append([name, message])

    def table(self, name, columns, rows):
        self.tables.append(dict(name=name, columns=columns.split('|'), rows=[[str(v) for v in row] for row in rows]))

    def skip(self, identity, reason):
        self.excluded.append([identity, reason])

    def outside(self, identity):
        return self.scope is not None and identity not in self.scope['ids']

    def generate(self):
        if self.scope is not None:
            self.notes.append('会员范围为'+self.scope['name']+'，共 '+str(len(self.scope['ids']))+' 人。仅筛选会员明细，不改写汇总的市场或广告数据。')
        getattr(self, self.kind)()
        if self.excluded:
            self.table('未纳入建议的记录', '会员或记录|原因', self.excluded)
        return dict(title=TITLES[self.kind], metrics=self.metrics, actions=self.actions, tables=self.tables,
                    notes=self.notes, method='local-marketing-v4')

    def launch(self):
        p = self.params
        audience = text(p['audience'],'目标人群')
        selling = text(p['selling'],'商品卖点')
        has_demand = bool(p['previous'] or p['recent'])
        previous, recent = ([number(p[k],label,integer=True) for k,label in [('previous','上期需求量'),('recent','本期需求量')]]
                            if has_demand else (None,None))
        change = rate(recent-previous, previous) if previous else '无可比基数'
        rows, channels, placements = [], defaultdict(lambda:[0,0]), defaultdict(lambda:[0,0])
        seen = set()
        for i,(channel,slot,idea,shows,actions,cost) in enumerate(self.data[0],1):
            prefix = f'第 {i} 条创意'
            require(channel and slot and idea, prefix+'请填写渠道、广告位和创意。')
            key=(channel,slot,idea)
            require(key not in seen, prefix+'与已有组合重复，请合并数据。')
            seen.add(key)
            n = number(shows,prefix+'的曝光次数',integer=True)
            a = number(actions,prefix+'的互动次数',integer=True)
            spend = number(cost,prefix+'的花费')
            require(a<=n and (n or not spend),prefix+'请检查曝光、互动和花费。没有投放过的创意请全部填 0。')
            for group in (channels[channel],placements[channel,slot]):
                group[0]+=n
                group[1]+=a
            rows.append((channel,slot,idea,n,a,spend))
        def score(n,a):
            return (D(a)/(n+100),n)
        best = max(channels,key=lambda k:score(*channels[k]))
        slot = max((k for k in placements if k[0]==best),key=lambda k:score(*placements[k]))
        rows.sort(key=lambda r:score(r[3],r[4]),reverse=True)
        total_n = sum(r[3] for r in rows)
        total_cost = sum(r[5] for r in rows if r[3] and r[5])
        paid_n = sum(r[3] for r in rows if r[5])
        evidence = any(r[4] for r in rows)
        if has_demand:
            self.metric('需求环比',change)
        else:
            self.metric('可选渠道',len(channels))
        self.metric('累计曝光',total_n)
        self.metric('已测创意',str(sum(bool(r[3]) for r in rows))+' / '+str(len(rows)))
        self.metric('历史互动率',rate(sum(r[4] for r in rows),total_n))
        if has_demand:
            trend = ('需求增长，可优先测试扩大覆盖' if recent>previous else '需求未增长，先小额验证内容') if previous else '缺少上期基数，先小额测试'
            market = f"{self.p['market']}市场需求量从 {previous} 到 {recent}。{trend}。"
        elif total_n:
            market = f"{self.p['market']}市场共记录 {total_n} 次曝光，先比较不同渠道的互动表现。"
        else:
            market = f"{self.p['market']}市场还没有投放数据，先测试创意。"
        self.action('投放目标',market+f'面向{audience}推广{self.product}，优先提高曝光量和互动量。')
        focus = '在实际使用中能解决什么问题'
        if any(k in audience for k in ('家庭','亲子','带娃','父母')):
            focus = '家庭一起用时是否省事，准备和收纳需要多久'
        elif any(k in audience for k in ('通勤','办公','上班')):
            focus = '出门、通勤和办公时能否节省时间或空间'
        elif any(k in audience for k in ('老客','回购','会员')):
            focus = '与买过的商品相比有哪些升级，是否适合搭配使用'
        elif any(k in audience for k in ('首次','新手','入门','新客')):
            focus = '第一次使用是否容易上手，如何选规格'
        segment = ''
        if self.scope:
            count = len(self.scope['ids'])
            segment = f'所选画像有 {count} 人。'
            labels = [(name,n) for name,n in self.scope.get('counts',[]) if n<count]
            if labels:
                segment += f'其中 {labels[0][1]} 人带有“{labels[0][0]}”标签，可与其他会员分组比较。'
        self.action('人群与内容',segment+f'先验证这类顾客是否关心“{focus}”。一版展示使用过程，另一版突出“{selling}”，保持渠道和预算一致，比较互动率。')
        self.action('渠道与广告位', (f'优先测试 {best} 的{slot[1]}，该位置有 {placements[slot][0]} 次曝光，互动率 {rate(placements[slot][1],placements[slot][0])}。' if evidence else f'尚无有效互动，用 {best} 的 {slot[1]} 起测，暂不判定优劣。')+'同一时间只换一个变量，比较每千次曝光成本和互动率。')
        candidates = [r for r in rows if r[4]] if evidence else rows
        self.action('优先测试',('优先复测' if evidence else '依次试投')+'、'.join('“'+r[2]+'”' for r in candidates[:2])+'。再做一版前三秒直接展示卖点的短视频作对照。')
        if paid_n:
            cpm = total_cost*1000/paid_n
            self.action('出价与止损',f'历史每千次曝光成本 {money(cpm)}。起测参考上限 {ceiling_text(cpm*D("1.10"))}，比历史高 10%。若成本超限且互动率未改善，暂停加价，换创意。')
        else:
            self.action('出价与止损','没有付费曝光基准，先小额试投，测出每千次曝光成本。仅在互动率提高时小幅提价，每次最多 10%。')
        self.table('创意测试顺序','渠道|广告位|创意|曝光|互动率|千次曝光成本|建议',[
            [c,s,t,n,rate(a,n),money(cost*1000/n) if cost and n else '无付费基准',
             '小额试投' if not n else '优先复测' if evidence and j<2 and a else '对照观察'] for j,(c,s,t,n,a,cost) in enumerate(rows)])
        if self.scope and self.scope.get('counts'):
            self.table('目标人群特征','画像标签|人数|占当前人群比例',[
                [label,n,rate(n,len(self.scope['ids']))] for label,n in self.scope['counts']])
            self.notes.append('同一会员可有多个标签。标签只说明画像内的分布，不能证明一定会购买或互动。')
        self.notes.append('市场需求需来自相邻两个等长周期的同一指标。渠道、广告位、创意分别按互动次数 ÷（曝光次数 + 100）排序，降低小样本影响。未投放创意按录入顺序起测。')

    def harvest(self):
        p=self.params
        budget = number(p['budget'],'下一轮预算',1)
        cpa = number(p['cpa'],'目标获客成本',D('0.01'))
        margin = number(p['margin'],'毛利率',D('0.01'),100)/100
        window = number(p['window'],'意向有效天数',1,90,True)
        ads, seen = [], set()
        for i,(channel,slot,idea,spend,clicks,orders,revenue) in enumerate(self.data[0],1):
            name = f'广告第 {i} 条'
            key=(channel,slot,idea)
            require(all(key) and key not in seen, name+'请填写不重复的渠道、广告位与创意组合。')
            seen.add(key)
            cost = number(spend,name+'花费')
            n = number(clicks,name+'点击量',integer=True)
            count = number(orders,name+'成交数',integer=True)
            sales = number(revenue,name+'成交金额')
            require(count<=n and (count or not sales), name+'请核对点击、成交数和成交金额。')
            gain=sales*margin
            good = bool(cost and count and cost<=count*cpa and gain>=cost)
            weight = min(gain/cost,D(10))*count/(count+3) if good else D(0)
            ads.append((channel,slot,idea,cost,n,count,sales,gain,weight))
        ads.sort(key=lambda r:r[-1],reverse=True)
        spend=sum(r[3] for r in ads)
        orders=sum(r[5] for r in ads)
        sales=sum(r[6] for r in ads)
        winners=[r for r in ads if r[-1]]
        trial = [1 if not r[-1] else 0 for r in ads]
        parts = [D(0)]*len(ads)
        if winners:
            base, reserve = split(budget,[85,15] if any(trial) else [100,0])
            parts = split(base,[r[-1] for r in ads])
            if reserve:
                parts = [a+b for a,b in zip(parts,split(reserve,trial))]
        result=[]
        for row,part in zip(ads,parts):
            channel,slot,idea,cost,n,count,s,gain,w=row
            cap = min(cpa*count,gain)/n if n and count and gain else None
            result.append([channel+' · '+slot,idea,money(cost),money(cost/count) if count and cost else '无基准',
                           f'{s/cost:.2f}' if cost else '无基准',rate(gain-cost,cost),
                           ceiling_text(cap) if cap else '暂停加价',money(part),'优先投入' if w else '仅限复测' if part else '暂停放量'])
        intents={'进入结算':4,'加购':3,'收藏':2,'浏览':1,'已付款':0,'退订':0}
        interested=[]
        people=set()
        for i,(who,kind,when,allow) in enumerate(self.data[1],1):
            label=f'行为第 {i} 条'
            require(who and who not in people,label+'请为每位会员只保留一条最新状态。')
            people.add(who)
            require(kind in intents,label+'请选择有效的最近行为。')
            require(allow in ('是','否','未知'),label+'请确认营销许可。')
            if self.outside(who): self.skip(who,'不在所选人群中'); continue
            age=(self.when-day(when,label)).days
            if age<0 or age>window: self.skip(who,'日期晚于分析日' if age<0 else '超出意向有效期'); continue
            if kind in ('已付款','退订') or allow!='是' or intents[kind]<3:
                self.skip(who,kind if not intents[kind] else '无明确营销许可' if allow!='是' else '只有浏览或收藏，意向依据不足')
                continue
            interested.append([who,kind,age,'优先跟进' if kind=='进入结算' else '二次提醒','说明运费与预计送达时间' if kind=='进入结算' else '展示商品卖点和结算优惠'])
        interested.sort(key=lambda r:(-intents[r[1]],r[2]))
        self.metric('待转化会员',str(len(interested))+' 人')
        self.metric('每单成本 CPA',money(spend/orders) if spend and orders else '无基准')
        self.metric('广告回报 ROAS',f'{sales/spend:.2f}' if spend else '无基准')
        self.metric('估算广告 ROI',rate(sales*margin-spend,spend))
        self.action('优先触达',f'先跟进 {sum(r[1]=="进入结算" for r in interested)} 位进入结算的会员，再看加购未付款人群。投放前应再次排除已下单和退订会员。' if interested else '没有符合条件的待转化会员，先检查近期行为和营销许可。')
        self.action('下一轮预算',f'优先投入 {winners[0][0]} 的“{winners[0][2]}”。对达标组合按毛利回报和订单量分配预算，'+('另留 15% 复测其他组合。' if any(trial) else '本轮全部组合达标。') if winners else f'没有组合同时达到目标成本和毛利要求，暂留全部预算 {money(budget)}。先更换素材或检查结算环节。')
        self.action('如何出价',f'每单成本控制在 {money(cpa)} 内。点击出价上限取目标成本和每单毛利的较小值乘以历史转化率。订单为零时不提高出价。')
        self.table('广告效果与下一轮分配','渠道与广告位|创意|原花费|每单成本|ROAS|估算 ROI|点击出价上限|建议预算|动作',result)
        self.table('待转化会员','会员 ID|最近行为|距今数天|优先级|建议动作',interested)
        self.notes.append('ROAS = 成交金额 ÷ 花费。估算广告 ROI =（成交金额 × 毛利率 − 花费）÷ 花费，未扣其他经营费用。达标组合权重为毛利回报倍数（最高 10）× 订单数 ÷（订单数 + 3）。会员行为按最新状态判断，不代表购买概率。')

    def repurchase(self):
        lead = number(self.params['lead'],'提前提醒天数',0,90,True)
        coupon = number(self.params['coupon'],'优惠上限',0,80,True)
        lines, seen, owners, consent = [], {}, {}, {}
        for i,raw in enumerate(self.data[0],1):
            order,who,when,sku,cash,state,allow=raw
            label=f'订单第 {i} 条'
            require(order and who and sku,label+'缺少订单编号、会员 ID 或商品。')
            require(state in ('已付款','已完成','已退款','已取消','未付款'),label+'请检查订单状态。')
            require(allow in ('是','否','未知'),label+'请确认当前营销许可。')
            at,amount=day(when,label),number(cash,label+'实付金额')
            if at>self.when:
                self.skip(order,'晚于分析日');continue
            if self.outside(who):
                self.skip(order,'不在所选人群中');continue
            consent[who]=consent.get(who,True) and allow=='是'
            require(owners.setdefault(order,(who,at))==(who,at),label+'订单编号与其他会员或日期冲突。')
            if (order,sku) in seen:
                require(seen[order,sku]==raw,label+'同一订单的相同商品记录冲突，请先合并。')
                self.skip(order,'重复订单行已合并');continue
            seen[order,sku]=raw
            if state not in ('已付款','已完成') or not amount:
                self.skip(order,state if amount else '实付为零');continue
            lines.append((who,at,sku,amount))
        dates, owned, spend = defaultdict(set), defaultdict(set), defaultdict(list)
        for who,at,sku,amount in lines:
            owned[who].add(sku)
            if sku==self.product:
                dates[who].add(at)
                spend[who].append(amount)
        if not dates:
            self.action('暂时无法推算周期','请核对目标商品名与订单表是否完全一致，并补充分析日之前的已付款订单。')
        intervals={}
        pairs=Counter()
        for who,values in dates.items():
            days=sorted(values)
            intervals[who]=[(b-a).days for a,b in zip(days,days[1:])]
            pairs.update(owned[who]-{self.product})
        personal=[median(v) for v in intervals.values() if v]
        common=int(median(personal)+0.5) if len(personal)>=2 else None
        opportunities, cross, coupons=[],[],[]
        for who,values in dates.items():
            if not consent[who]: self.skip(who,'营销许可不明或已拒绝');continue
            hist=intervals[who]
            period=int(median(hist)+0.5) if hist else common
            latest=max(values)
            predicted=latest+timedelta(days=period) if period else None
            remind=predicted-timedelta(days=min(lead,period-1)) if predicted else None
            state='样本不足' if not predicted else '已过预估日' if self.when>predicted else '可以提醒' if remind<=self.when else '等待补货期'
            basis=('个人 '+str(len(hist))+' 个间隔' if hist else '同品买家中位数' if common else '暂无可比周期')
            opportunities.append([who,latest,basis,f'{period} 天' if period else '待观察',predicted or '—',remind or '—',state])
            others=[(count,sku) for sku,count in pairs.items() if sku not in owned[who] and count>=2]
            if others:
                count,sku=sorted(others,key=lambda r:(-r[0],r[1]))[0]
                cross.append([who,sku,f'{count} / {len(dates)} 位同品买家也买过','优先推荐未购搭配'])
            if period and coupon:
                pct=coupon if state=='已过预估日' else max(1,coupon//2)
                floor=median(spend[who])
                floor=floor.quantize(D('0.01'),rounding=ROUND_HALF_UP)
                discount=(floor*pct/100).quantize(D('0.01'),rounding=ROUND_DOWN)
                if discount:
                    coupons.append([who,'补货挽回券' if state=='已过预估日' else '会员补货券',
                                  f'满 {money(floor)} 减 {money(discount)}',f'优惠 {pct}%',max(remind,self.when),'领券后 7 天'])
        order=['可以提醒','已过预估日','等待补货期','样本不足']
        opportunities.sort(key=lambda r:(order.index(r[-1]),str(r[5]),r[0]))
        due=sum(r[-1] in order[:2] for r in opportunities)
        self.metric('购买过该商品',str(len(dates))+' 人')
        self.metric('可估计个人周期',str(len(personal))+' 人')
        self.metric('近期可提醒',str(due)+' 人')
        self.metric('搭配推荐',str(len(cross))+' 人')
        self.action('补货时间',f'有 {due} 人已到提醒时间。以购买间隔中位数推算下次购买日，最多提前 {lead} 天提醒。已过期的先核对是否刚购买过。' if due else '暂时没有到期且有营销许可的会员。按建议日期跟进，缺少周期时先补充购买记录。')
        self.action('可以搭配什么',f'在买过{self.product}的会员中，优先向没有买过“{cross[0][1]}”的人介绍搭配使用方法。' if cross else '尚无足够的未购搭配证据。至少需两名同品买家买过另一商品，再推荐给没买过的会员。')
        self.action('优惠券',f'按每人该商品实付中位数设门槛，已过预估日的用 {coupon}% 优惠，其余在补货期用 {max(1,coupon//2)}%。发券前核对库存和毛利。' if coupons else '暂无适用的优惠券，先核对购买周期、许可和优惠上限。')
        self.table('补货提醒名单','会员 ID|最近购买|推算依据|复购周期|预计购买日|建议提醒日|状态',opportunities)
        self.table('交叉销售机会','会员 ID|推荐商品|共购依据|建议',cross)
        self.table('个性化优惠券','会员 ID|券类型|使用门槛与金额|折扣依据|建议发放日|有效期',coupons)
        self.notes.append('同一会员同日购买按一次计算周期。只有一次购买时，至少有两位买家的个人周期才用同品中位数估算。共购按历史买家去重，代表兴趣线索。仅保留明确同意营销的会员。')

    def winback(self):
        idle = number(self.params['idle'],'未活跃天数',1,3650,True)
        priority = number(self.params['priority'],'重点召回天数',1,3650,True)
        coupon = number(self.params['coupon'],'优惠上限',0,80,True)
        require(priority>idle,'重点召回天数须大于未活跃天数。')
        tiers=['重点召回','即将流失']
        seen, risk, waiting = set(), [], []
        for i,(who,visit,purchase,paid,sms,push) in enumerate(self.data[0],1):
            label=f'会员第 {i} 条'
            require(who and who not in seen,label+'请为每位会员保留一条记录。')
            seen.add(who)
            if self.outside(who): self.skip(who,'不在所选人群中');continue
            require({sms,push} <= {'是','否','未知'},label+'请按渠道填写许可。')
            amount=number(paid,label+'累计消费')
            dates=[day(v,label) for v in (visit,purchase) if v]
            if not dates or max(dates)>self.when:
                self.skip(who,'缺少行为日期' if not dates else '存在晚于分析日的行为，需核对');continue
            latest=max(dates)
            days=(self.when-latest).days
            if days<idle:
                self.skip(who,'近期仍活跃，距上次活动 '+str(days)+' 天');continue
            high=days>=priority
            tier=tiers[0 if high else 1]
            if sms!='是' and push!='是':
                waiting.append([who,tier,days,'暂无获准渠道，不触达']);continue
            channel='短信' if sms=='是' and (high or push!='是') else 'App Push'
            incentive=(str(coupon)+'% 回归券' if high and coupon else '会员专属福利')
            copy=(f'欢迎回来，{self.product}为你准备了{incentive}，可到会员中心查看。' if high else f'看看{self.product}最近的上新，也别忘了查看你的会员福利。')
            risk.append([who,tier,latest,days,money(amount),channel,incentive,copy])
        risk.sort(key=lambda r:(tiers.index(r[1]),-D(r[4].replace(',','')),-r[3]))
        self.metric('潜在流失',str(len(risk)+len(waiting))+' 人')
        self.metric('可安排召回',str(len(risk))+' 人')
        self.metric('重点召回可触达',str(sum(r[1]==tiers[0] for r in risk))+' 人')
        self.metric('无许可渠道',str(len(waiting))+' 人')
        self.action('重点召回',f'连续 {priority} 天以上未活跃，优先跟进累计消费较高的会员。先核对许可和权益，优先短信，未许可时仅考虑已同意的 App Push。')
        self.action('即将流失',f'{idle} 至 {priority-1} 天未活跃，优先用 App Push 介绍上新和会员专属福利，减少打扰。')
        self.action('停止和复盘','一人只选一个已许可的渠道。会员回访、下单或退订后停止提醒。7 天后比较回访率、成交率和优惠成本。')
        self.table('分层召回名单','会员 ID|层级|最近活动|未活跃天数|累计消费|建议渠道|建议福利|文案草稿',risk)
        self.table('暂不触达','会员 ID|层级|未活跃天数|原因',waiting)
        self.notes.append('取最近访问与最近购买中较晚的一天。天数按分析日计算。分层属于业务规则，不是流失概率。券和福利均为草稿，实际投放前请确认权益可用。')

