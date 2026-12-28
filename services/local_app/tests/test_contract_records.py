"""Dispatched cell validation must agree with the complete source contract."""
import copy
import unittest
from jsonschema.exceptions import ValidationError
from aiec.contracts import Contracts

class RecordContractTests(unittest.TestCase):
    def setUp(self):self.contracts=Contracts()

    def record(self,kind,value,state='known',**extra):
        cell=dict(type=kind,state=state,value=value,**(dict(derivation='observed',rule_version=None,model_version=None) if state=='known' else dict(reason='Not observed')));cell.update(extra)
        return dict(record_id='r1',external=None,source_position='1',cells=[dict(field_id='value',cell=cell)])

    def compare(self,rows):
        for row in rows:
            def accepted(action):
                try:action();return True
                except ValidationError:return False
            old=accepted(lambda:self.contracts.definition('resources.schema.json','DatasetRecord',row))
            new=accepted(lambda:self.contracts.dataset_records([row]))
            self.assertEqual(new,old,repr(row))

    def test_all_cell_types_and_unknowns_keep_the_authoritative_contract_constraints(self):
        ref=dict(id='11111111-1111-4111-8111-111111111111',revision=1,sha256='0'*64)
        values=dict(text='你好 🌏',identifier='0001',decimal='12.30',integer='0',boolean=False,timestamp='2026-10-30T10:00:00.123456789Z',money=dict(amount='12.30',currency='USD'),string_list=['a','b'],version_ref=ref)
        rows=[]
        for kind,value in values.items():
            original=self.record(kind,value);self.contracts.definition('resources.schema.json','DatasetRecord',original);rows.append(original);rows.append(self.record(kind,None,'unknown'))
            for bad in [None,{},123,[],True]:rows.append(self.record(kind,bad))
            for derivation in ['normalized','imputed','calculated','model_output']:
                rows.append(self.record(kind,value,derivation=derivation,rule_version=ref if derivation!='model_output' else None,model_version=ref if derivation=='model_output' else None))
                rows.append(self.record(kind,value,derivation=derivation))
        self.compare(rows)

    def test_missing_extra_malformed_and_invalid_format_values_are_not_accepted(self):
        base=self.record('text','valid');rows=[]
        for key in base:
            v=copy.deepcopy(base);v.pop(key);rows.append(v)
        for key in base['cells'][0]['cell']:
            v=copy.deepcopy(base);v['cells'][0]['cell'].pop(key);rows.append(v)
        for mutate in [lambda v:v.update(extra=True),lambda v:v['cells'][0].update(extra=True),lambda v:v['cells'][0]['cell'].update(extra=True),lambda v:v.update(cells=[]),lambda v:v['cells'][0].update(cell=None)]:
            v=copy.deepcopy(base);mutate(v);rows.append(v)
        rows += [self.record('text','X'*10001),self.record('identifier',''),self.record('timestamp','not-a-time'),self.record('decimal','NaN'),self.record('integer','1.5'),self.record('string_list',['X'*501]),self.record('unrecognized',None,'unknown'),self.record('text','value','unknown'),self.record('text','value','other'),self.record({},'value'),self.record([],'value')]
        self.compare(rows)
