"""Identity-discovery privacy is part of EN-001, including fresh local sessions."""
import unittest
from fastapi.testclient import TestClient
from aiec.api import create_app
import test_application as foundation_fixture


class FoundationIdentityTests(unittest.TestCase):
    def setUp(self):
        self.f = foundation_fixture.WorkflowTests()
        self.f.setUp()

    def tearDown(self):
        self.f.tearDown()

    def test_session_discovery_hides_revoked_organization_and_stays_filtered_after_restart(self):
        with self.f.app.state.store.transaction() as db:
            context = self.f.app.state.store.context(db)
            hidden = next(w for w in context['workspaces'] if w['id'] == self.f.other)
            db.execute('UPDATE organization_members SET active=0 WHERE actor=? AND org=?',
                       (context['actor'], hidden['org']))
        response = self.f.client.post('/local/session')
        self.assertEqual(response.status_code, 200)
        self.assertEqual([w['id'] for w in response.json()['workspaces']], [self.f.workspace])
        self.assertNotIn(hidden['name'], response.text)
        self.assertNotIn(hidden['org'], response.text)
        self.assertEqual(self.f.client.get('/v1/workspaces/' + self.f.other + '/datasets?purpose=analytics').status_code, 404)
        with TestClient(create_app(self.f.path), base_url='http://127.0.0.1:8787', headers={'X-AIEC-Local': '1'}) as restored:
            fresh = restored.post('/local/session')
            self.assertEqual(fresh.status_code, 200)
            self.assertEqual([w['id'] for w in fresh.json()['workspaces']], [self.f.workspace])

    def test_workspace_revocation_also_filters_discovery_without_changing_other_memberships(self):
        with self.f.app.state.store.transaction() as db:
            db.execute('UPDATE members SET active=0 WHERE workspace=?', (self.f.other,))
        response = self.f.client.post('/local/session')
        self.assertEqual(response.status_code, 200)
        self.assertEqual([w['id'] for w in response.json()['workspaces']], [self.f.workspace])
        self.assertEqual(self.f.client.get(self.f.base + '/datasets?purpose=analytics').status_code, 200)

    def test_no_active_memberships_cannot_mint_session_or_disclose_workspace_metadata(self):
        with self.f.app.state.store.transaction() as db:
            names = [w['name'] for w in self.f.app.state.store.context(db)['workspaces']]
            db.execute('UPDATE organization_members SET active=0')
            before = db.execute('SELECT count(*) FROM sessions').fetchone()[0]
        response = self.f.client.post('/local/session')
        self.assertEqual(response.status_code, 403)
        self.assertNotIn('token', response.json())
        self.assertNotIn('workspaces', response.json())
        for name in names:
            self.assertNotIn(name, response.text)
        with self.f.app.state.store.connection() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM sessions').fetchone()[0], before)
