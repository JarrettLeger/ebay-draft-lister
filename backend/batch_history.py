"""Durable export history, separate from the current inventory workspace."""
import json
from datetime import datetime, timezone


class BatchHistory:
    def __init__(self, root, connect):
        self.root, self.connect = root, connect
        with connect() as conn:
            conn.execute('CREATE TABLE IF NOT EXISTS export_batches (id TEXT PRIMARY KEY, payload TEXT NOT NULL)')
            # Older installations kept the export ID on each card. Recover those
            # groups once, including cards subsequently moved to recoverable Trash.
            groups = {}
            for table in ('trash', 'cards'):
                for payload, in conn.execute(f'SELECT payload FROM {table}'):
                    card = json.loads(payload)
                    ident = card.get('last_export_id', '')
                    if len(ident) == 32 and all(c in '0123456789abcdef' for c in ident):
                        groups.setdefault(ident, {})[card['id']] = card
            for ident, cards in groups.items():
                path = root / 'exports' / f'{ident}.csv'
                created = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat() if path.is_file() else None
                self.record(conn, ident, list(cards.values()), created, reconstructed=True)

    @staticmethod
    def record(conn, ident, cards, created=None, reconstructed=False):
        payload = dict(id=ident, created_at=created or (None if reconstructed else datetime.now(timezone.utc).isoformat()),
                       reconstructed=reconstructed, cards=cards)
        conn.execute('INSERT OR IGNORE INTO export_batches VALUES (?,?)', (ident, json.dumps(payload)))

    def get(self, ident):
        with self.connect() as conn:
            row = conn.execute('SELECT payload FROM export_batches WHERE id=?', (ident,)).fetchone()
        return json.loads(row[0]) if row else None

    def list(self):
        with self.connect() as conn:
            batches = [json.loads(row[0]) for row in conn.execute('SELECT payload FROM export_batches')]
        return sorted([dict(id=b['id'], created_at=b['created_at'], count=len(b['cards']),
                            reconstructed=b['reconstructed'], csv_available=(self.root / 'exports' / (b['id']+'.csv')).is_file())
                       for b in batches], key=lambda b: (b['created_at'] or '', b['id']), reverse=True)
