from discogify.db.access import Database
from discogify import config
from discogify.acquire import yt_download
import logging
logging.basicConfig(level=logging.INFO, format='%(message)s')

db = Database(config.DB_PATH)
with db.transaction():
    db._conn.execute(
        'UPDATE tracks SET acquire_status=? WHERE acquire_status=? AND track_id NOT IN (877,898)',
        ('resolved_hold', 'resolved')
    )
try:
    yt_download.run(db, limit=5)
finally:
    with db.transaction():
        db._conn.execute(
            'UPDATE tracks SET acquire_status=? WHERE acquire_status=?',
            ('resolved', 'resolved_hold')
        )
