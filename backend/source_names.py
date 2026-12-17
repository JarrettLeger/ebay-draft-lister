"""Rename verified synced originals after identification, with crash recovery."""
import json
import os
from pathlib import Path

from .archive import move_no_replace, slug
from .folder_sync import digest


def rename_card(card, connect):
    warnings, renamed = [], {}
    if card.get('last_export_id') or not card['listing'].get('player', '').strip():
        return
    for side in ('front', 'back'):
        photo = card.get(side)
        if not photo:
            continue
        try:
            with connect() as conn:
                row = conn.execute('SELECT payload FROM source_renames WHERE photo=?', (photo,)).fetchone()
                sources = conn.execute('SELECT source,digest FROM sync_sources WHERE photo=?', (photo,)).fetchall()
            plan = json.loads(row[0]) if row else None
            if not plan or plan['state'] == 'renamed':
                if len(sources) != 1:
                    raise ValueError('Source location unknown; use folder sync before renaming')
                source_name, checksum = sources[0]
                source = Path(source_name)
                base = slug('_'.join(str(card['listing'].get(k) or '') for k in ('player', 'year', 'set_name')))
                target = source.with_name(f'{base}_{card["id"][:8]}_{side}{source.suffix}')
                if os.path.normcase(str(source)) == os.path.normcase(str(target)):
                    renamed[side] = str(source)
                    card['original' if side == 'front' else 'back_original'] = source.name
                    continue
                if target.exists():
                    raise ValueError('Named photo already exists; no files overwritten')
                if not source.is_file() or digest(source) != checksum:
                    raise ValueError('Source missing or changed since import; left untouched')
                plan = dict(source=str(source), destination=str(target), digest=checksum, state='planned')
                with connect() as conn:
                    conn.execute('INSERT OR REPLACE INTO source_renames VALUES (?,?)', (photo, json.dumps(plan)))
                    # Reserve the new path before moving, so a crash cannot cause reimport.
                    conn.execute('INSERT INTO sync_sources VALUES (?,?,?)', (os.path.normcase(str(target.resolve())), checksum, photo))
            source, target = Path(plan['source']), Path(plan['destination'])
            if source.parent.resolve() != target.parent.resolve() or target == source:
                raise ValueError('Renamed photo must remain in its original folder')
            if source.exists():
                if digest(source) != plan['digest'] or target.exists():
                    raise ValueError('Source changed or named photo occupied; no files overwritten')
                move_no_replace(source, target)
            elif not target.is_file() or digest(target) != plan['digest']:
                raise ValueError('No verified renamed photo found; check the source drive')
            plan['state'] = 'renamed'
            with connect() as conn:
                conn.execute('DELETE FROM sync_sources WHERE photo=? AND source=? AND digest=?',
                             (photo, os.path.normcase(str(source.resolve())), plan['digest']))
                conn.execute('UPDATE source_renames SET payload=? WHERE photo=?', (json.dumps(plan), photo))
            renamed[side] = str(target)
            card['original' if side == 'front' else 'back_original'] = target.name
        except Exception as exc:
            reason = str(exc) if isinstance(exc, ValueError) else 'Could not rename photo; check drive access, permissions or open files'
            warnings.append(f'{side}: {reason}')
    card['renamed_photos'], card['rename_warnings'] = renamed, warnings
