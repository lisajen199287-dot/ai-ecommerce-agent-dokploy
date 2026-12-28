"""Standalone planning rules and the authenticated workbench history."""
import unittest
from decimal import Decimal
import test_profiles
from aiec.guided_strategy import Report, Failure, split


def draft(kind='launch'):
    p = dict(kind=kind,product='茶',market='中国',currency='CNY',asOf='2025-03-01',example=True,profile=None,tag='')
    if kind=='launch':
        p.update(params=dict(previous='100',recent='130',audience='家庭',selling='方便'),
                 tables=[[['TK','首页','冲泡','1000','100','6'],['TK','视频','开箱','200','3','2']]])
    elif kind=='harvest':
        p.update(params=dict(budget='1000.01',cpa='25',margin='45',window='7'),
                 tables=[[['TK','首页','冲泡','600','1800','40','3200'],['TK','首页','开箱','40','80','0','0']],
                         [['001','加购','2025-02-22','是'],['002','进入结算','2025-02-26','是'],
                          ['003','加购','2025-03-02','是'],['004','已付款','2025-02-28','是'],
                          ['005','进入结算','2025-02-28','未知']]])
    elif kind=='repurchase':
        def line(n,who,when,sku='茶',state='已付款',consent='是'):
            return [str(n),who,when,sku,'20',state,consent]
        p.update(params=dict(lead='3',coupon='10'),tables=[[
            line(1,'A','2025-01-01'),line(2,'A','2025-01-31'),line(3,'B','2025-01-10'),line(4,'B','2025-02-09'),
            line(5,'C','2025-01-22'),line(6,'D','2025-02-03',state='已退款'),line(7,'E','2025-04-02'),
            line(8,'F','2025-02-01',consent='否'),line(4,'B','2025-02-09','茶壶'),line(5,'C','2025-01-22','茶壶')]])
    else:
        p.update(params=dict(idle='30',priority='60',coupon='20'),tables=[[
            ['A','2024-12-31','','200','是','是'],['B','2025-01-30','','0','否','是'],
            ['C','2024-10-01','2025-02-28','100','是','是'],['D','','','10','否','是'],
            ['E','','2024-11-01','250','否','未知'],['F','2025-03-02','','10','是','否']]])
    return p


def amount(v):
    return Decimal(v.replace(',',''))


class GuidedRules(unittest.TestCase):
    def test_amounts_conserve_cents(self):
        for total in ('.01','1.01','9.80','1247.19'):
            for weights in ([1,1,1],[0,2,0,1],[1]*500):
                self.assertEqual(sum(split(Decimal(total),weights)),Decimal(total))

    def test_launch_evidence_and_scope(self):
        scope=dict(ids={'a','b'},name='会员',counts=[('常客',1)])
        r=Report(draft(),scope).generate()
        self.assertEqual(r['metrics'][0][1],'30.00%')
        self.assertEqual([t['name'] for t in r['tables']],['创意测试顺序','目标人群特征'])
        self.assertEqual(r['tables'][0]['rows'][0][2],'冲泡')
        self.assertEqual(r['tables'][1]['rows'][0][-1],'50.00%')

    def test_cold_start_never_invents_a_rate(self):
        p=draft()
        p['params']['previous']='0'
        p['tables']=[[['TK','信息流','首发','0','0','0']]]
        r=Report(p).generate()
        self.assertEqual(r['metrics'][0][1],'无可比基数')
        self.assertEqual(r['metrics'][3][1],'无法计算')
        self.assertIn('先小额试投',r['actions'][-1][1])

    def test_harvest_budget_cpa_and_intent_boundary(self):
        r=Report(draft('harvest')).generate()
        ads,people,skips=r['tables']
        self.assertEqual(sum(amount(a[7]) for a in ads['rows']),Decimal('1000.01'))
        self.assertEqual(ads['rows'][0][6],'0.55')
        self.assertEqual(ads['rows'][0][5],'140.00%')
        self.assertEqual([s[0] for s in people['rows']],['002','001'])
        self.assertEqual(len(skips['rows']),3)

    def test_no_winning_ad_keeps_reserve(self):
        p=draft('harvest')
        p['tables'][0]=p['tables'][0][1:]
        r=Report(p).generate()
        self.assertEqual(r['tables'][0]['rows'][0][7],'0.00')
        self.assertIn('暂留全部预算',r['actions'][1][1])

    def test_repurchase_cycle_coupon_and_new_pair(self):
        p=draft('repurchase')
        p['tables'][0].append(p['tables'][0][0])
        timing,pairs,coupons,skips=Report(p).generate()['tables']
        self.assertEqual(len(timing['rows']),3)
        self.assertEqual(timing['rows'][0][3:6],['30 天','2025-03-02','2025-02-27'])
        self.assertEqual([r[:2] for r in pairs['rows']],[['A','茶壶']])
        self.assertEqual(len(coupons['rows']),3)
        self.assertEqual(len(skips['rows']),4)

    def test_single_purchase_no_forecast_or_coupon(self):
        p=draft('repurchase')
        p['tables'][0]=p['tables'][0][:1]
        r=Report(p).generate()
        self.assertEqual(r['tables'][0]['rows'][0][-1],'样本不足')
        self.assertFalse(r['tables'][2]['rows'])

    def test_winback_priority_permission_activity_cutoff(self):
        risk,waiting,skips=Report(draft('winback')).generate()['tables']
        self.assertEqual([(r[0],r[1],r[5]) for r in risk['rows']],[('A','重点召回','短信'),('B','即将流失','App Push')])
        self.assertEqual(waiting['rows'][0][0],'E')
        self.assertEqual([r[0] for r in skips['rows']],['C','D','F'])

    def test_profile_scopes_do_not_change_ads(self):
        p=draft('harvest')
        r=Report(p,dict(ids={'001'},name='测试')).generate()
        self.assertEqual(len(r['tables'][1]['rows']),1)
        self.assertEqual(r['tables'][0],Report(p).generate()['tables'][0])

    def test_malformed_inputs_and_duplicate_conflict(self):
        for kind,idx,bad in [('launch',4,'1001'),('harvest',4,'-9'),('winback',1,'2025-02-30')]:
            p=draft(kind)
            p['tables'][0][0][idx]=bad
            with self.assertRaises(Failure): Report(p).generate()
        p=draft('repurchase')
        p['tables'][0].append([*p['tables'][0][0][:-1],'否'])
        with self.assertRaises(Failure): Report(p).generate()
        p=draft('winback')
        p['params']['priority']='30'
        with self.assertRaises(Failure): Report(p).generate()


class GuidedHistory(unittest.TestCase):
    def setUp(self):
        f=test_profiles.ProfilesTests(methodName='runTest')
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.c=f.c
        self.root='/local/workspaces/'+f.w+'/guided-strategies'

    def test_save_read_retry_and_isolation(self):
        data=draft()
        def post():
            return self.c.post(self.root,json=data,headers={'Idempotency-Key':'test-local-strategy'})
        created=post()
        self.assertEqual(created.status_code,200,created.text)
        item=created.json()['data']
        self.assertEqual(post().json()['data'],item)
        data['params']['recent']='2'
        self.assertEqual(post().status_code,409)
        ident=item['version']['id']
        self.assertEqual(self.c.get(self.root+'/'+ident).json()['data'],item)
        history=self.c.get(self.root).json()['data']['items']
        self.assertEqual([row['id'] for row in history],[ident])
        self.assertNotIn('input',history[0])
        self.assertIn(self.c.get('/local/workspaces/unknown/guided-strategies/'+ident).status_code,(403,404))
        self.assertEqual(self.c.get(self.root,headers={'Authorization':'Bearer invalid'}).status_code,401)

    def test_preview_does_not_save_member_rows_or_create_a_plan(self):
        for kind in ('launch','harvest','repurchase','winback'):
            p=draft(kind)
            if kind=='launch':
                p['params'].update(previous='',recent='')
            response=self.c.post(self.root+':preview',json=p)
            self.assertEqual(response.status_code,200,response.text)
            data=response.json()['data']
            self.assertEqual(set(data),{'report','created_at'})
            self.assertTrue(data['report']['tables'])
            self.assertNotIn('分阶段推广安排',str(data))
        self.assertEqual(self.c.get(self.root).json()['data']['items'],[])

    def test_invalid_inputs_do_not_save(self):
        for p in ({},dict(draft(),tag='bad'),dict(draft(),tables=[])):
            response=self.c.post(self.root,json=p,headers={'Idempotency-Key':'bad'})
            self.assertEqual(response.status_code,422)
        self.assertEqual(self.c.get(self.root).json()['data']['items'],[])
