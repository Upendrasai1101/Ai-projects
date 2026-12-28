"""Local operator-only promotion; no API route or default admin credentials."""
import argparse
import time
import uuid
from pathlib import Path
from accounts import Store


def grant_admin(db, username):
    with db.connect() as c:
        account = db.run(c,"SELECT a.id,COALESCE(r.enabled,1) AS enabled FROM accounts a LEFT JOIN account_access r ON r.account_id=a.id WHERE a.username=?",(username.lower(),)).fetchone()
        if not account or not account['enabled']:
            raise ValueError('Existing active account required.')
        db.run(c,"INSERT INTO account_access(account_id,role,enabled) VALUES(?,'admin',1) ON CONFLICT(account_id) DO UPDATE SET role='admin'",(account['id'],))
        db.run(c,"INSERT INTO admin_audit(id,actor,target,action,ts) VALUES(?,?,?,?,?)",(str(uuid.uuid4()),'local-operator',account['id'],'grant-admin',int(time.time())))

if __name__=='__main__':
    parser=argparse.ArgumentParser(description='Promote a known local Panda AI account.')
    parser.add_argument('username');parser.add_argument('--grant',action='store_true',required=True)
    parser.add_argument('--db',default='panda_local.sqlite3');args=parser.parse_args()
    path=Path(args.db)
    if not path.is_file(): parser.error('Existing local database required.')
    try: grant_admin(Store(str(path)),args.username)
    except ValueError as exc: parser.error(str(exc))
    print('Administrator role granted. Sign in again to see Admin Dashboard.')
