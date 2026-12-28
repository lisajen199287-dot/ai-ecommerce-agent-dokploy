"""Independent expected time/identity/history cases for explicit scenario gates."""
import copy
import unittest
from aiec import scenario_compute as s
from aiec.store import Failure

class ScenarioComputeTests(unittest.TestCase):
    def context(self):
        ref=dict(id='00000000-0000-4000-8000-000000000001',revision=1,sha256='a'*64)
        rule=dict(start='2026-11-01T00:00:00Z',end='2026-11-02T00:00:00Z',timezone='UTC',weekdays=list(range(7)),daily_start=None,daily_end=None,countries=['US'],contexts=['cart'],product_ids=['p1'],profile_rules=None,cooldown_seconds=600,maximum_event_age_seconds=7200,maximum_profile_age_seconds=86400,channel='local_receiver')
        records=[dict(record_id=n,cells=[dict(field_id='consumer_id',cell=dict(type='identifier',state='known',value=n))]) for n in ['0001','0002','900719925474099312345']]
        event=dict(event_id='e1',consumer_identity=['0001'],occurred_at='2026-11-01T05:30:00Z',country='US',context='cart',product_id='p1')
        return dict(rule=dict(scenario_id='logical-scene',definition=rule),profile=dict(records=records,snapshot=dict(fields=[dict(id='consumer_id',type='identifier')])),quality=dict(behavior_data_as_of='2026-11-01T04:00:00Z'),identity_fields=['consumer_id'],events=[dict(version=ref,consumer_namespace='fictional',stream_id='stream',as_of='2026-11-01T06:40:00Z',events=[event])],consumer_namespace='fictional',refs=[ref],observed_at='2026-11-01T06:40:00Z',receiver_id='receiver',history=[])

    def guided(self):
        c = self.context()
        c['quality'] = dict(algorithm='member-profile-v1', processed_at='2026-11-01T05:00:00Z', behavior_data_as_of=None)
        c['rule']['definition']['scene'] = dict(kind='cart', product_name='旅行包', place='纽约', delay_seconds=5400, need='')
        event = c['events'][0]['events'][0]
        event.update(place='纽约')
        c['events'][0]['events'] = [event]
        return c, event

    def test_member_snapshot_time_is_not_an_invented_event_and_delays_are_absolute(self):
        c, event = self.guided()
        row = s.calculate(c)['rows'][0]
        self.assertEqual(row['disposition'], 'matched')
        self.assertEqual(row['insight']['scheduled_at'], '2026-11-01T07:00:00+00:00')
        self.assertFalse(row['insight']['is_fact'])
        for bad in [None, '2026-11-01T08:00:00Z', '2026-10-01T01:00:00Z']:
            c['quality']['processed_at'] = bad
            self.assertEqual(s.calculate(c)['rows'][0]['disposition'], 'unknown')
        c['quality'] = dict(algorithm='typed-observed-profile-v2', processed_at='2026-11-01T05:00:00Z', behavior_data_as_of=None)
        self.assertEqual(s.calculate(c)['rows'][0]['disposition'], 'unknown')

    def test_observed_location_and_delivery_clock_are_both_checked(self):
        c, event = self.guided()
        for location, state in [(None, 'unknown'), ('上海', 'excluded')]:
            event['place']=location
            self.assertEqual(s.calculate(c)['rows'][0]['disposition'],state)
        event['place']='纽约'
        c['rule']['definition'].update(daily_start='05:00', daily_end='07:00')
        row=s.calculate(c)['rows'][0]
        self.assertEqual(row['disposition'],'excluded')
        self.assertFalse(row['gates']['send_time']['value'])

    def test_more_recent_checkout_and_opt_out_block_reminders_for_correct_person(self):
        c,event=self.guided()
        for ctx, product, count in [('paid','p1',0),('paid','p2',1),('removed_cart','p1',0),('opt_out',None,0)]:
            stop = dict(event, event_id='e2', context=ctx, product_id=product, occurred_at='2026-11-01T06:00:00Z')
            c['events'][0]['events']=[event,stop]
            self.assertEqual(s.calculate(c)['matched_count'],count)
            stop['consumer_identity']=['0002']
            self.assertEqual(s.calculate(c)['matched_count'],1)

    def test_all_four_dimensions_are_required_and_unknown_is_not_filled_from_profile(self):
        c=self.context();base=c['events'][0]['events'][0]
        self.assertEqual(s.calculate(c)['matched_count'],1)
        for patch,outcome in [({'country':'CA'},'excluded'),({'context':'view'},'excluded'),({'country':None},'unknown'),({'occurred_at':'invalid'},'unknown'),({'consumer_identity':['not-observed']},'unknown')]:
            t=copy.deepcopy(c);t['events'][0]['events']=[dict(base,**patch)];self.assertEqual(s.calculate(t)['rows'][0]['disposition'],outcome,patch)
        c['rule']['definition']['countries']=[];c['events'][0]['events'][0]['country']=None
        self.assertEqual(s.calculate(c)['matched_count'],1)

    def test_nanosecond_absolute_halfopen_window_and_explicit_unknown_offset(self):
        c=self.context();r=c['rule']['definition'];r['start']='2026-11-01T05:30:00.000000001Z';r['end']='2026-11-01T05:30:00.000000003Z'
        e=c['events'][0]['events'][0]
        for stamp,count in [('2026-11-01T05:30:00.000000000Z',0),('2026-11-01T05:30:00.000000001Z',1),('2026-11-01T05:30:00.000000002Z',1),('2026-11-01T05:30:00.000000003Z',0)]:
            e['occurred_at']=stamp;self.assertEqual(s.calculate(c)['matched_count'],count,stamp)
        e['occurred_at']='2026-11-01T05:30:00-00:00';self.assertEqual(s.calculate(c)['rows'][0]['disposition'],'unknown')

    def test_daylight_fallback_keeps_both_absolute_events_and_offsets(self):
        c=self.context();r=c['rule']['definition'];r.update(timezone='America/New_York',weekdays=[0],daily_start='01:00',daily_end='02:00')
        e=c['events'][0]['events'][0];c['events'][0]['events'].append(dict(e,event_id='e2',consumer_identity=['0002'],occurred_at='2026-11-01T06:30:00Z'))
        report=s.calculate(c);self.assertEqual(report['matched_count'],2);self.assertEqual({v['local_time'][-6:] for v in report['rows']},{'-04:00','-05:00'})

    def test_cross_midnight_uses_start_day_and_end_is_excluded(self):
        c=self.context();r=c['rule']['definition'];r.update(start='2026-11-02T00:00:00Z',end='2026-11-04T00:00:00Z',weekdays=[1],daily_start='23:00',daily_end='02:00',maximum_event_age_seconds=14400)
        c['observed_at']=c['events'][0]['as_of']='2026-11-03T02:30:00Z';c['quality']['behavior_data_as_of']='2026-11-02T22:00:00Z';e=c['events'][0]['events'][0]
        for stamp,count in [('2026-11-02T23:00:00Z',1),('2026-11-03T01:59:59Z',1),('2026-11-03T02:00:00Z',0)]:
            e['occurred_at']=stamp;self.assertEqual(s.calculate(c)['matched_count'],count,stamp)

    def test_conflicting_event_variants_are_isolated_exact_duplicate_only_counted_once(self):
        c=self.context();e=c['events'][0]['events'][0];c['events'][0]['events']+=[copy.deepcopy(e)]
        r=s.calculate(c);self.assertEqual((r['matched_count'],r['duplicate_events']),(1,1))
        c['events'][0]['events'].append(dict(e,country='CA'));r=s.calculate(c);self.assertEqual(r['matched_count'],0);self.assertEqual(r['rows'][0]['disposition'],'invalid');self.assertEqual(len(r['rows'][0]['event_variants']),2)

    def test_conflicting_profile_group_is_not_chosen_and_string_identity_is_preserved(self):
        c=self.context();e=c['events'][0]['events'][0];e['consumer_identity']=[' 900719925474099312345 ']
        r=s.calculate(c);self.assertEqual(r['rows'][0]['identity'],['900719925474099312345']);self.assertEqual(r['rows'][0]['raw_identity'],[' 900719925474099312345 '])
        conflict=copy.deepcopy(c['profile']['records'][-1]);conflict['cells'].append(dict(field_id='other',cell=dict(type='text',state='known',value='conflict')));c['profile']['records'].append(conflict)
        self.assertEqual(s.calculate(c)['rows'][0]['disposition'],'invalid')

    def test_earliest_matching_event_per_consumer_and_stable_event_key_across_rule_revisions(self):
        c=self.context();e=c['events'][0]['events'][0];c['events'][0]['events'].append(dict(e,event_id='earlier',occurred_at='2026-11-01T05:20:00Z'))
        r=s.calculate(c);self.assertEqual(next(v['event_id'] for v in r['rows'] if v['disposition']=='matched'),'earlier');self.assertEqual(sum(v['disposition']=='batch_duplicate' for v in r['rows']),1)
        keys={v['event_id']:v['event_key'] for v in r['rows']};c['rule']['version']=dict(revision=2)
        self.assertEqual({v['event_id']:v['event_key'] for v in s.calculate(c)['rows']},keys)

    def test_unknown_delivery_blocks_other_event_and_exact_elapsed_cooldown_boundary(self):
        c=self.context();h=dict(id='old',event_key='another',identity=['0001'],scenario_id='logical-scene',target='receiver',consumer_namespace='fictional',state='unknown',acknowledged_at=None);c['history']=[h]
        self.assertEqual(s.calculate(c)['rows'][0]['disposition'],'receipt_unknown')
        h.update(state='acknowledged',acknowledged_at='2026-11-01T06:30:00Z');self.assertEqual(s.calculate(c)['matched_count'],1)
        h['acknowledged_at']='2026-11-01T06:30:00.000000001Z';self.assertEqual(s.calculate(c)['rows'][0]['disposition'],'cooldown')

    def test_event_future_and_expired_profile_are_unknown_no_inferred_profile(self):
        c=self.context();c['quality']['behavior_data_as_of']='2026-10-29T00:00:00Z';self.assertEqual(s.calculate(c)['rows'][0]['disposition'],'unknown')
        c=self.context();c['events'][0]['events'][0]['occurred_at']='2026-11-01T06:40:00.000000001Z';self.assertEqual(s.calculate(c)['rows'][0]['disposition'],'unknown')

    def test_501_rows_fail_whole_input_without_a_truncated_result(self):
        c=self.context();e=c['events'][0]['events'][0];c['events'][0]['events']=[dict(e,event_id=str(i)) for i in range(501)]
        with self.assertRaises(Failure) as error:s.calculate(c)
        self.assertEqual(error.exception.status,422)

    def test_duplicate_observation_uses_all_source_as_of_bounds_regardless_of_source_order(self):
        c=self.context();first=c['events'][0];second=copy.deepcopy(first);second['as_of']='2026-11-01T05:00:00Z';second['version']=dict(first['version'],id='another-source')
        for sources in [[first,second],[second,first]]:
            c['events']=sources;result=s.calculate(c);self.assertEqual(result['matched_count'],0);self.assertEqual(result['rows'][0]['disposition'],'unknown');self.assertEqual(result['duplicate_events'],1)
