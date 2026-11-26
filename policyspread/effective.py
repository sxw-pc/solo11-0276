from .store import one,rows
SCHEMA='''
CREATE TABLE IF NOT EXISTS domain_cases(id TEXT PRIMARY KEY,policy TEXT,domain TEXT,at INTEGER,status TEXT,missing TEXT);
CREATE TABLE IF NOT EXISTS exception_leases(id TEXT PRIMARY KEY,policy TEXT,domain TEXT,actor TEXT,starts INTEGER,expires INTEGER,status TEXT);
CREATE TABLE IF NOT EXISTS effective_receipts(id TEXT PRIMARY KEY,case_id TEXT,at INTEGER,result TEXT);
'''
def handle(db,x):
    op=x['op']
    if op=='exception':
        p=one(db,'SELECT * FROM policies WHERE id=?',(x['policy'],))
        if not p or p['status']!='active' or x['expires']<=x['starts'] or not x['actor']:return {'decision':'exception_denied'}
        db.execute('INSERT INTO exception_leases VALUES(?,?,?,?,?,?,?)',(x['id'],p['id'],x['domain'],x['actor'],x['starts'],x['expires'],'active'))
        return {'decision':'exception_active'}
    if op=='assess':
        p=one(db,'SELECT * FROM policies WHERE id=?',(x['policy'],))
        scope=one(db,'SELECT 1 FROM policy_scopes WHERE policy=? AND domain=?',(x['policy'],x['domain']))
        if not p or p['status']!='active' or not scope:return {'decision':'assessment_denied'}
        nodes=rows(db,'SELECT * FROM nodes WHERE domain=?',(x['domain'],))
        missing=[];covered_weight=0;total_weight=sum(n['weight'] for n in nodes)
        for n in nodes:
            ack=one(db,"SELECT 1 FROM deliveries d JOIN node_acks a ON a.delivery=d.id WHERE d.policy=? AND d.node=? AND d.node_uid=? AND d.status='acked' AND a.result='installed'",(p['id'],n['id'],n['uid']))
            if ack:covered_weight+=n['weight']
            elif n['required']:missing.append(n['id'])
        e=one(db,"SELECT 1 FROM exception_leases WHERE policy=? AND domain=? AND status='active' AND starts<=? AND expires>?",(p['id'],x['domain'],x['at'],x['at']))
        status='effective' if nodes and not missing and 3*covered_weight>=2*total_weight else 'excepted' if e else 'partial'
        db.execute('INSERT INTO domain_cases VALUES(?,?,?,?,?,?)',(x['id'],p['id'],x['domain'],x['at'],status,','.join(missing)))
        db.execute('INSERT INTO effective_receipts VALUES(?,?,?,?)',(x['receipt'],x['id'],x['at'],status))
        return {'decision':'domain_'+status,'missing':missing}
    return {'decision':'unknown_operation'}
