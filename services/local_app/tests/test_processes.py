"""Real loopback HTTP and process exits, isolated from the user's running application."""
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import httpx


class ProcessTests(unittest.TestCase):
    def test_worker_exit_recovery_and_api_restart(self):
        with tempfile.TemporaryDirectory() as folder, socket.socket() as port_socket:
            port_socket.bind(('127.0.0.1', 0))
            port = port_socket.getsockname()[1]
            port_socket.close()
            processes = []
            log = open(Path(folder) / 'processes.log', 'wb')
            environment = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1]))

            def launch(*args):
                process = subprocess.Popen([sys.executable, *args], env=environment, stdout=log, stderr=log)
                processes.append(process)
                return process

            def stop(process):
                if process.poll() is None:
                    process.terminate()
                    try: process.wait(timeout=5)
                    except subprocess.TimeoutExpired: process.kill(); process.wait(timeout=3)

            def eventually(action):
                until = time.monotonic() + 8
                while time.monotonic() < until:
                    try:
                        value = action()
                        if value: return value
                    except httpx.TransportError:
                        pass
                    time.sleep(0.05)
                self.fail('Loopback application did not reach the expected state')

            try:
                api_args = ['-m', 'aiec', 'api', '--data-dir', folder, '--port', str(port)]
                api = launch(*api_args)
                with httpx.Client(base_url=f'http://127.0.0.1:{port}', headers={'X-AIEC-Local': '1'}, timeout=3, trust_env=False) as client:
                    context = eventually(lambda: client.post('/local/session').json())
                    client.headers['Authorization'] = 'Bearer ' + context['token']
                    workspace = context['workspaces'][0]['id']
                    base = '/v1/workspaces/' + workspace
                    artifact = client.post(base + '/artifacts', data={'purpose': 'source_data'},
                        files={'file': ('sample.csv', b'id,title\n90071992547409931,Example\n')},
                        headers={'Idempotency-Key': 'file'}).json()['data']['version']
                    mapping = client.post(base + '/business-policies', json=dict(name='Mapping', purpose='analytics',
                        definition=dict(kind='field_mapping', dataset_kind='product', identity_fields=['id'], fields=[
                            dict(source_field=key, target=dict(id=key, label=key, type=kind, required=True))
                            for key, kind in [('id', 'identifier'), ('title', 'text')]])),
                        headers={'Idempotency-Key': 'mapping'}).json()['data']['definition']['version']
                    job = client.post(base + '/datasets', json=dict(name='Process test', dataset_kind='product',
                        source=dict(mode='artifact', artifact_version=artifact), mapping_version=mapping,
                        purpose='analytics', maximum_records=10), headers={'Idempotency-Key': 'import'}).json()['data']
                    self.assertEqual(job['state'], 'queued')
                    crash = launch('-c', 'from aiec.store import Store; from aiec.worker import Worker; import os,sys; '
                        'assert Worker(Store(sys.argv[1]),1).claim(); os._exit(23)', folder)
                    self.assertEqual(crash.wait(timeout=5), 23)
                    self.assertEqual(client.get(base + '/jobs/' + job['id']).json()['data']['state'], 'running')
                    worker = launch('-m', 'aiec', 'worker', '--data-dir', folder, '--lease-seconds', '1')
                    eventually(lambda: client.get(base + '/jobs/' + job['id']).json()['data']['state'] == 'succeeded')
                    before = client.get(base + '/jobs/' + job['id'] + '/result').json()['data']
                    stop(api); api = launch(*api_args)
                    after = eventually(lambda: client.get(base + '/jobs/' + job['id'] + '/result').json().get('data'))
                    self.assertEqual(after['snapshot'], before['snapshot'])
                    self.assertEqual(after['availability']['current_source_origins'], before['availability']['current_source_origins'])
                    records = client.get(base + '/datasets/' + before['snapshot']['version']['id'] + '/records?purpose=analytics').json()['data']['items']
                    self.assertEqual(records[0]['cells'][0]['cell']['value'], '90071992547409931')
                    stop(worker)
            finally:
                for process in processes: stop(process)
                log.close()


if __name__ == '__main__':
    unittest.main()
