"""Validate the existing contract files without permitting remote schema retrieval."""
import json
import copy
from pathlib import Path
from urllib.parse import urljoin

from jsonschema import Draft202012Validator, FormatChecker
from jsonschema.exceptions import ValidationError
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

ROOT = Path(__file__).resolve().parents[3] / 'contracts'


def absolute(value, base):
    if isinstance(value, dict):
        return {k: urljoin(base, v) if k == '$ref' else absolute(v, base)
                for k, v in value.items()}
    if isinstance(value, list):
        return [absolute(v, base) for v in value]
    return value


class Contracts:
    def __init__(self):
        missing={'date-time','uri','uri-reference'}-set(FormatChecker().checkers)
        if missing:
            raise RuntimeError('Contract format validators unavailable: '+', '.join(sorted(missing))+
                               '; install services/local_app/requirements.lock before starting the API or worker.')
        self.documents = {}
        registry = Registry()
        for file in ROOT.glob('*.json'):
            document = absolute(json.loads(file.read_text()), file.as_uri())
            self.documents[file.name] = document
            registry = registry.with_resource(file.as_uri(), Resource.from_contents(
                document, default_specification=DRAFT202012))
        self.registry = registry
        self.operations = {}
        for name, document in self.documents.items():
            if name.endswith('.paths.json'):
                for methods in document['paths'].values():
                    for operation in methods.values():
                        if isinstance(operation, dict) and 'operationId' in operation:
                            self.operations[operation['operationId']] = operation

    def validate(self, schema, data):
        Draft202012Validator(schema, registry=self.registry,
                             format_checker=FormatChecker()).validate(data)

    def input(self, operation, data):
        op = self.operations[operation]
        schema = op['requestBody']['content']['application/json']['schema']
        self.validate(schema, data)

    def output(self, operation, status, envelope):
        schema = self.operations[operation]['responses'][str(status)]['content']['application/json']['schema']
        self.validate(schema, envelope)

    def definition(self, file, name, data):
        self.validate({'$ref': (ROOT / file).as_uri() + '#/$defs/' + name}, data)

    def dataset_records(self, records):
        """Validate the same record contract using its disjoint cell discriminators.

        Keep every constraint in the selected original branch. Avoid trying all
        known cell types for every observed field in a bounded profile batch.
        Validators and their iteration state are local to this call.
        """
        definitions=self.documents['resources.schema.json']['$defs']
        record_schema=copy.deepcopy(definitions['DatasetRecord'])
        record_schema['properties']['cells']['items']['properties']['cell']={}
        make=lambda schema:Draft202012Validator(schema,registry=self.registry,format_checker=FormatChecker())
        structure=make(record_schema);known={};unknown=None
        for branch in definitions['Cell']['oneOf']:
            props=branch['properties'];state=props['state']['const']
            if state=='unknown':
                assert unknown is None
                unknown=make(branch)
            else:
                assert state=='known' and props['type']['const'] not in known
                known[props['type']['const']]=make(branch)
        assert unknown is not None
        if not isinstance(records,list):raise ValidationError('Dataset records must be an array')
        for record in records:
            structure.validate(record)
            for item in record['cells']:
                cell=item['cell']
                if not isinstance(cell,dict):raise ValidationError('Dataset cell must be an object')
                kind=cell.get('type')
                validator=unknown if cell.get('state')=='unknown' else known.get(kind) if cell.get('state')=='known' and isinstance(kind,str) else None
                if validator is None:raise ValidationError('Unknown cell state or type')
                validator.validate(cell)
