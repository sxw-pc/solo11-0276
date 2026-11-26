from .store import one
SCHEMA='''
CREATE TABLE IF NOT EXISTS nodes(id TEXT PRIMARY KEY,uid TEXT,domain TEXT,required INTEGER,weight INTEGER,status TEXT);
CREATE TABLE IF NOT EXISTS deliveries(id TEXT PRIMARY KEY,policy TEXT,node TEXT,node_uid TEXT,generation INTEGER,status TEXT);
CREATE TABLE IF NOT EXISTS node_acks(id TEXT PRIMARY KEY,delivery TEXT,policy TEXT,node_uid TEXT,digest TEXT,generation INTEGER,at INTEGER,result TEXT);
'''
def handle(db,x):
    op=x['op']
    if op=='node':
        old=one(db,'SELECT * FROM nodes WHERE id=?',(x['id'],))
        if old and old['uid']!=x['uid']:db.execute("UPDATE deliveries SET status='stale' WHERE node=?",(x['id'],))
        db.execute('INSERT INTO nodes VALUES(?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET uid=excluded.uid,domain=excluded.domain,required=excluded.required,weight=excluded.weight,status=excluded.status',(x['id'],x['uid'],x['domain'],int(x['required']),x.get('weight',1),x['status']))
        return {'decision':'node_registered'}
    if op=='deliver':
        p=one(db,'SELECT * FROM policies WHERE id=?',(x['policy'],))
        n=one(db,'SELECT * FROM nodes WHERE id=?',(x['node'],))
        scope=one(db,'SELECT 1 FROM policy_scopes WHERE policy=? AND domain=?',(x['policy'],n['domain'])) if n else None
        if not p or p['status']!='active' or not n or not scope or x['generation']!=p['generation']:return {'decision':'delivery_denied'}
        db.execute('INSERT INTO deliveries VALUES(?,?,?,?,?,?)',(x['id'],p['id'],n['id'],n['uid'],x['generation'],'queued' if n['status']=='offline' else 'sent'))
        return {'decision':'delivery_queued' if n['status']=='offline' else 'delivery_sent'}
    if op=='retry':
        d=one(db,'SELECT * FROM deliveries WHERE id=?',(x['delivery'],))
        n=one(db,'SELECT * FROM nodes WHERE id=?',(d['node'],)) if d else None
        if not d or not n or d['status'] not in ('queued','rejected') or n['status']!='online' or n['uid']!=d['node_uid'] or x['generation']<=d['generation']:return {'decision':'retry_denied'}
        db.execute("UPDATE deliveries SET status='sent',generation=? WHERE id=?",(x['generation'],d['id']))
        return {'decision':'delivery_retried'}
    if op=='ack':
        d=one(db,'SELECT * FROM deliveries WHERE id=?',(x['delivery'],))
        p=one(db,'SELECT * FROM policies WHERE id=?',(d['policy'],)) if d else None
        n=one(db,'SELECT * FROM nodes WHERE id=?',(d['node'],)) if d else None
        if not d or not p or not n or d['status']!='sent' or p['status']!='active' or x['node_uid']!=n['uid'] or x['node_uid']!=d['node_uid'] or x['generation']!=d['generation'] or x['digest']!=p['digest']:return {'decision':'ack_denied'}
        db.execute('INSERT INTO node_acks VALUES(?,?,?,?,?,?,?,?)',(x['id'],d['id'],p['id'],x['node_uid'],x['digest'],x['generation'],x['at'],x['result']))
        db.execute('UPDATE deliveries SET status=? WHERE id=?',('acked' if x['result']=='installed' else 'rejected',d['id']))
        return {'decision':'node_acked' if x['result']=='installed' else 'node_rejected'}
    return {'decision':'unknown_operation'}
