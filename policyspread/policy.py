from .store import one,rows
SCHEMA='''
CREATE TABLE IF NOT EXISTS policies(id TEXT PRIMARY KEY,name TEXT,generation INTEGER,digest TEXT,status TEXT);
CREATE TABLE IF NOT EXISTS policy_scopes(id TEXT PRIMARY KEY,policy TEXT,domain TEXT,generation INTEGER);
CREATE TABLE IF NOT EXISTS approvals(id TEXT PRIMARY KEY,policy TEXT,actor TEXT,role TEXT,generation INTEGER,at INTEGER);
'''
def handle(db,x):
    op=x['op']
    if op=='draft':
        prior=one(db,'SELECT MAX(generation) g FROM policies WHERE name=?',(x['name'],))
        if prior['g'] is not None and x['generation']<=prior['g']:return {'decision':'stale_policy'}
        db.execute('INSERT INTO policies VALUES(?,?,?,?,?)',(x['id'],x['name'],x['generation'],x['digest'],'draft'))
        for domain in x['domains']:db.execute('INSERT INTO policy_scopes VALUES(?,?,?,?)',(x['id']+':'+domain,x['id'],domain,x['generation']))
        return {'decision':'policy_drafted'}
    if op=='approve':
        p=one(db,'SELECT * FROM policies WHERE id=?',(x['policy'],))
        if not p or p['status']!='draft' or x['generation']!=p['generation'] or x['role'] not in ('security','operator') or one(db,'SELECT 1 FROM approvals WHERE policy=? AND actor=?',(x['policy'],x['actor'])):return {'decision':'approval_denied'}
        db.execute('INSERT INTO approvals VALUES(?,?,?,?,?,?)',(x['id'],p['id'],x['actor'],x['role'],x['generation'],x['at']))
        return {'decision':'policy_approved'}
    if op=='publish':
        p=one(db,'SELECT * FROM policies WHERE id=?',(x['policy'],))
        votes=rows(db,'SELECT * FROM approvals WHERE policy=? AND generation=?',(x['policy'],p['generation'])) if p else []
        if not p or p['status']!='draft' or {v['role'] for v in votes}!={'security','operator'} or len({v['actor'] for v in votes})!=2:return {'decision':'publish_denied'}
        old=rows(db,"SELECT id FROM policies WHERE name=? AND status='active'",(p['name'],))
        for previous in old:
            db.execute("UPDATE policies SET status='superseded' WHERE id=?",(previous['id'],))
            db.execute("UPDATE deliveries SET status='stale' WHERE policy=? AND status IN ('queued','sent')",(previous['id'],))
            db.execute("UPDATE domain_cases SET status='review' WHERE policy=? AND status='effective'",(previous['id'],))
        db.execute("UPDATE policies SET status='active' WHERE id=?",(p['id'],))
        return {'decision':'policy_published'}
    if op=='revoke':
        p=one(db,'SELECT * FROM policies WHERE id=?',(x['policy'],))
        if not p or p['status']!='active':return {'decision':'revoke_denied'}
        db.execute("UPDATE policies SET status='revoked' WHERE id=?",(p['id'],))
        db.execute("UPDATE deliveries SET status='cancelled' WHERE policy=? AND status='queued'",(p['id'],))
        db.execute("UPDATE domain_cases SET status='review' WHERE policy=? AND status='effective'",(p['id'],))
        return {'decision':'policy_revoked'}
    return {'decision':'unknown_operation'}
