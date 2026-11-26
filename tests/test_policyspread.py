import json,tempfile,unittest
from pathlib import Path
import policyspread
from policyspread.store import connect,run,replay,one,rows

ROOT=Path(__file__).resolve().parents[1]
class SourceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)/'db.sqlite';self.db=connect(str(self.path))
    def tearDown(self):self.db.close();self.tmp.cleanup()
    def apply(self,command,kind):
        values=json.loads((ROOT/'fixtures'/f'{command}_{kind}.json').read_text(encoding='utf-8'))
        return [run(self.db,command,x) for x in values]
    def normal(self):
        for command in ['policy', 'delivery', 'effective']:self.apply(command,'normal')
    def test_six_fixtures_change_business_outcomes(self):
        actual=[]
        for command in ['policy', 'delivery', 'effective']:actual += [x['decision'] for x in self.apply(command,'normal')]
        for command in ['delivery', 'effective', 'policy']:actual += [x['decision'] for x in self.apply(command,'failure')]
        self.assertEqual(actual,['policy_drafted', 'policy_approved', 'policy_approved', 'policy_published', 'node_registered', 'node_registered', 'delivery_sent', 'delivery_sent', 'node_acked', 'node_acked', 'domain_effective', 'node_registered', 'delivery_queued', 'exception_active', 'domain_excepted', 'domain_partial', 'policy_revoked'])
        report=replay(str(self.path));self.assertTrue(report['verified'],report['divergences'])
    def test_demo_path_replay_and_identity_conflict(self):
        path=json.loads((ROOT/'fixtures'/'path.json').read_text(encoding='utf-8'))
        for item in path:run(self.db,item['command'],item['input'])
        self.assertEqual(replay(str(self.path))['decisions'],len(path))
        first=path[0];self.assertEqual(run(self.db,first['command'],first['input'])['decision'],'policy_drafted')
        self.assertEqual(run(self.db,first['command'],dict(first['input'],op='unknown'))['decision'],'event_identity_conflict')
    def test_module_is_local(self):
        print('module_file',policyspread.__file__)
        self.assertEqual(Path(policyspread.__file__).resolve().parents[1],ROOT)

    def test_node_uid_replacement_breaks_domain_coverage(self):
        self.normal();self.apply('delivery','failure')
        r=run(self.db,'effective',{'event_id':'reassess','op':'assess','id':'reassess','receipt':'rr','policy':'p1','domain':'A','at':24})
        self.assertEqual((r['decision'],r['missing']),('domain_partial',['n2']))
    def test_exception_expiry_and_revocation(self):
        self.normal();self.apply('delivery','failure');r=self.apply('effective','failure')
        self.assertEqual([x['decision'] for x in r],['exception_active','domain_excepted','domain_partial'])
        self.apply('policy','failure')
        self.assertEqual(run(self.db,'effective',{'event_id':'after-revoke','op':'assess','id':'after-revoke','receipt':'rr2','policy':'p1','domain':'A','at':37})['decision'],'assessment_denied')
    def test_offline_node_retries_then_restores_domain(self):
        self.normal();self.apply('delivery','failure')
        self.assertEqual(run(self.db,'delivery',{'event_id':'online','op':'node','id':'n2','uid':'u3','domain':'A','required':True,'status':'online'})['decision'],'node_registered')
        self.assertEqual(run(self.db,'delivery',{'event_id':'retry','op':'retry','delivery':'d3','generation':2})['decision'],'delivery_retried')
        self.assertEqual(run(self.db,'delivery',{'event_id':'ack-new','op':'ack','id':'ack-new','delivery':'d3','node_uid':'u3','generation':2,'digest':'dg1','at':30,'result':'installed'})['decision'],'node_acked')
        self.assertEqual(run(self.db,'effective',{'event_id':'recover','op':'assess','id':'recover','receipt':'rr3','policy':'p1','domain':'A','at':31})['decision'],'domain_effective')
    def test_optional_node_and_policy_generation(self):
        self.normal()
        run(self.db,'delivery',{'event_id':'opt','op':'node','id':'opt','uid':'uo','domain':'A','required':False,'weight':1,'status':'offline'})
        self.assertEqual(run(self.db,'effective',{'event_id':'opt-assess','op':'assess','id':'opt-assess','receipt':'opt-rec','policy':'p1','domain':'A','at':24})['decision'],'domain_effective')
        self.assertEqual(run(self.db,'delivery',{'event_id':'wrong-generation','op':'deliver','id':'wrong-generation','policy':'p1','node':'opt','generation':99})['decision'],'delivery_denied')
        run(self.db,'policy',{'event_id':'p2','op':'draft','id':'p2','name':'deny-unsafe','generation':2,'digest':'dg2','domains':['A']})
        run(self.db,'policy',{'event_id':'p2s','op':'approve','id':'p2s','policy':'p2','actor':'sec','role':'security','generation':2,'at':25})
        run(self.db,'policy',{'event_id':'p2o','op':'approve','id':'p2o','policy':'p2','actor':'ops','role':'operator','generation':2,'at':26})
        self.assertEqual(run(self.db,'policy',{'event_id':'p2pub','op':'publish','policy':'p2'})['decision'],'policy_published')
        self.assertEqual(one(self.db,"SELECT status FROM policies WHERE id='p1'")['status'],'superseded')
        self.assertEqual(run(self.db,'effective',{'event_id':'old-assess','op':'assess','id':'old-assess','receipt':'old-rec','policy':'p1','domain':'A','at':27})['decision'],'assessment_denied')

