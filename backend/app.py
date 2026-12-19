import csv
import hashlib
import io
import json
import os
import sqlite3
import threading
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from datetime import date
from decimal import Decimal
from typing import Literal
from pathlib import Path
from uuid import uuid4

from dotenv import load_dotenv
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from . import services
from .compat import HEADER_ROW, INFO_ROWS, build_title, legacy_title
from .models import Listing, issues
from .settings import Settings
from .folder_sync import sync_folder
from .archive import archive_card
from .descriptions import build_description, description_html
from .home_access import HomeAccess
from .source_names import rename_card
from .batch_history import BatchHistory
from . import stock
from . import grading
from . import item_specifics
from .inventory_tracker import InventoryTracker, TrackerError, snapshot as tracker_snapshot, allocate as allocate_skus

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / '.env')


def create_app(data_dir=None):
    root = Path(data_dir or os.getenv('LISTER_DATA_DIR', ROOT / 'data')).resolve()
    root.mkdir(parents=True, exist_ok=True)
    photos = root / 'photos'
    photos.mkdir(exist_ok=True)
    db = root / 'inventory.sqlite3'
    lock = threading.RLock()
    stopping = threading.Event()
    worker = None
    settings = Settings(root)
    sync_lock = threading.Lock()

    def connect():
        connection = sqlite3.connect(db, timeout=30)
        connection.execute('PRAGMA journal_mode=WAL')
        return connection

    with connect() as conn:
        conn.execute('CREATE TABLE IF NOT EXISTS cards (id TEXT PRIMARY KEY, payload TEXT NOT NULL)')
        conn.execute('CREATE TABLE IF NOT EXISTS trash (id TEXT PRIMARY KEY, payload TEXT NOT NULL, removed_at TEXT NOT NULL)')
        conn.execute('CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, payload TEXT NOT NULL)')
        conn.execute('CREATE TABLE IF NOT EXISTS sync_sources (source TEXT, digest TEXT, photo TEXT, PRIMARY KEY(source,digest))')
        conn.execute('CREATE TABLE IF NOT EXISTS photo_archives (photo TEXT PRIMARY KEY, payload TEXT NOT NULL)')
        conn.execute('CREATE TABLE IF NOT EXISTS source_renames (photo TEXT PRIMARY KEY, payload TEXT NOT NULL)')
        for ident, payload in conn.execute('SELECT id,payload FROM jobs').fetchall():
            job = json.loads(payload)
            if job['state'] in ('running', 'cancelling'):
                job.update(state='interrupted', current=None)
                conn.execute('UPDATE jobs SET payload=? WHERE id=?', (json.dumps(job), ident))
        # Network work interrupted by shutdown must be recoverable.
        for ident, payload in conn.execute('SELECT id,payload FROM cards').fetchall():
            card = json.loads(payload)
            if card['state'] == 'processing':
                card.update(state='failed', error='Interrupted; retry the operation')
            elif card['state'] == 'queued':
                card['state'] = card.pop('before_queue', 'needs_review')
            card.pop('job_id', None)
            if card != json.loads(payload):
                conn.execute('UPDATE cards SET payload=? WHERE id=?', (json.dumps(card), ident))

    tracker = InventoryTracker(root, connect)
    history = BatchHistory(root, connect)

    def read(ident):
        with connect() as conn:
            row = conn.execute('SELECT payload FROM cards WHERE id=?', (ident,)).fetchone()
        if not row:
            raise HTTPException(404, 'Card not found')
        return json.loads(row[0])

    def save(card):
        with connect() as conn:
            conn.execute('INSERT OR REPLACE INTO cards VALUES (?,?)', (card['id'], json.dumps(card)))

    def decorate(card):
        card['listing'] = item_specifics.resolved({**grading.DEFAULTS, **card['listing']})
        assignment = tracker.assignment(card['id'])
        if assignment:
            card['storage_sku'] = assignment['sku']
            card['storage_section'] = assignment['section']
            card['storage_slot'] = assignment['slot']
        card['listing'].setdefault('insert_name', '')
        card['revision'] = revision(card)
        card['issues'] = issues(card)
        card['auto_description'] = not card['listing']['description'].strip() or card['listing']['description'] in (build_description(card['listing']), build_description(card['listing'], legacy=True))
        card['auto_title'] = not card['listing']['title'].strip() or card['listing']['title'] in (build_title(card['listing']), legacy_title(card['listing']))
        return card

    def revision(card):
        payload = {key: value for key, value in card.items() if key not in ('issues', 'auto_description', 'auto_title', 'revision', 'storage_sku', 'storage_section', 'storage_slot')}
        payload['listing'] = item_specifics.resolved({'insert_name': '', **grading.DEFAULTS, **payload['listing']})
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()

    @asynccontextmanager
    async def lifespan(app):
        try:
            sharing.start()
        except Exception:
            sharing.error = 'Home access could not start. Re-enable it using this PC’s current home-network address.'
        try:
            yield
        finally:
            sharing.stop()
            stopping.set()  # In-flight calls finish; no subsequent card starts.

    app = FastAPI(title='eBay Draft Lister v2', lifespan=lifespan)
    app.state.stop_background = stopping.set
    sharing = HomeAccess(app, root)
    app.state.home_access = sharing

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        # Validation failures must not echo submitted credentials.
        return JSONResponse(status_code=422, content={'detail': [
            {key: error[key] for key in ('loc', 'msg', 'type')} for error in exc.errors()]})

    def unavailable(card):
        return card['state'] in ('processing', 'queued')

    @app.middleware('http')
    async def local_only(request: Request, call_next):
        if request.scope.get('lister.remote'):
            return await call_next(request)
        host = request.headers.get('host', '').split(':')[0]
        origin = request.headers.get('origin')
        if host not in ('127.0.0.1', 'localhost', 'testserver'):
            return Response('Invalid host', 403)
        if origin and origin != f"http://{request.headers.get('host', '')}":
            return Response('Invalid origin', 403)
        return await call_next(request)

    @app.get('/api/config')
    def config(request: Request):
        return settings.public() | {'remote': bool(request.scope.get('lister.remote'))}

    @app.get('/api/tracker')
    def tracker_status(request: Request):
        assignments = tracker.assignments()
        with connect() as conn:
            exported = [json.loads(row[0]) for row in conn.execute('SELECT payload FROM cards')]
        untracked = [card['id'] for card in exported if card.get('last_export_id') and not assignments.get(card['id'], {}).get('synced_at')]
        result = dict(tracker.config, remote=bool(request.scope.get('lister.remote')), assigned=len(assignments),
                      unregistered_ids=untracked, next_sku=None, error=None)
        if tracker.config['enabled']:
            try:
                book = tracker_snapshot(tracker.config['workbook'])
                result.update(tracked=len(book['records']), sections=book['sections'], graded_sections=book.get('graded_sections',[]))
                if tracker.config.get('graded_section'):
                    graded_preview=allocate_skus([{'id':'graded-preview','listing':{'is_graded':True}}],tracker.allocation_book(book),assignments,tracker.config['start_section'],tracker.config['graded_section'])
                    result['next_graded_sku']=graded_preview['graded-preview']['sku']
                preview = allocate_skus([{'id': 'preview'}], tracker.allocation_book(book), assignments, tracker.config['start_section'])
                result['next_sku'] = preview['preview']['sku']
            except TrackerError as exc:
                if str(exc).startswith('No installed divider slots'):
                    result.update(capacity_full=True,capacity_message=str(exc))
                else:
                    result['error'] = str(exc)
        return result

    class TrackerConfig(BaseModel):
        enabled: bool
        workbook: str = Field(min_length=1, max_length=2048)
        start_section: str = Field(pattern=r'^B\d{2}-R\d+-D\d{2}$')
        graded_section: str | None = Field(default=None, pattern=r'^(?:G\d{2})?$')

    @app.post('/api/tracker/config')
    def configure_tracker(body: TrackerConfig, request: Request):
        if request.scope.get('lister.remote'):
            raise HTTPException(403, 'Manage tracker settings on the main PC')
        with lock:
            try:
                tracker.configure(body.enabled, body.workbook, body.start_section, body.graded_section)
            except TrackerError as exc:
                raise HTTPException(400, str(exc)) from exc
        return tracker_status(request)

    class TrackerRegister(BaseModel):
        ids: list[str] = Field(min_length=1)

    @app.post('/api/tracker/register-exported')
    def register_exported(body: TrackerRegister):
        if not sync_lock.acquire(blocking=False):
            raise HTTPException(409, 'Wait for sync or export to finish')
        try:
            with lock:
                if not tracker.config['enabled']:
                    raise HTTPException(400, 'Connect the inventory tracker first')
                if worker and worker.is_alive():
                    raise HTTPException(409, 'Wait for the batch to finish')
                selected = [read(ident) for ident in dict.fromkeys(body.ids)]
                if any(unavailable(card) or not card.get('last_export_id') for card in selected):
                    raise HTTPException(409, 'Choose already-exported cards that are not processing')
                try:
                    book, planned = tracker.plan(selected)
                    tracker.apply(selected, book, planned, 'register-' + uuid4().hex)
                except TrackerError as exc:
                    raise HTTPException(409, str(exc)) from exc
                return {'registered': len(selected), 'cards': [decorate(card) for card in selected]}
        finally:
            sync_lock.release()

    @app.get('/api/tracker/sku-map')
    def sku_map():
        stream = io.StringIO(newline='')
        writer = csv.writer(stream, lineterminator='\r\n')
        writer.writerow(['Storage SKU', 'Section', 'Slot', 'Card / listing title', 'Previous eBay Custom label', 'Tracker synced'])
        for ident, assignment in tracker.assignments().items():
            with connect() as conn:
                row = conn.execute('SELECT payload FROM cards WHERE id=?', (ident,)).fetchone()
                if not row:
                    row = conn.execute('SELECT payload FROM trash WHERE id=?', (ident,)).fetchone()
            title = json.loads(row[0])['listing']['title'] if row else ''
            if title.lstrip().startswith(('=', '+', '-', '@')):
                title = "'" + title
            writer.writerow([assignment['sku'], assignment['section'], assignment['slot'], title,
                             assignment.get('legacy_label', ''), assignment.get('synced_at', '')])
        return Response(stream.getvalue(), media_type='text/csv', headers={'Content-Disposition': 'attachment; filename="Storage_SKU_Map.csv"'})

    class InstallDivider(BaseModel):
        confirmed: Literal[True]

    @app.post('/api/tracker/install-divider')
    def install_divider(body: InstallDivider, request: Request):
        if request.scope.get('lister.remote'):
            raise HTTPException(403, 'Confirm physical storage changes on the main PC')
        if not sync_lock.acquire(blocking=False):
            raise HTTPException(409, 'Wait for tracker sync or export to finish')
        try:
            with lock:
                if worker and worker.is_alive():
                    raise HTTPException(409, 'Wait for the batch to finish')
                try:
                    result = tracker.install_next_divider()
                except TrackerError as exc:
                    raise HTTPException(409, str(exc)) from exc
                return dict(tracker_status(request), installed=result['installed'])
        finally:
            sync_lock.release()

    class SharingPreferences(BaseModel):
        address: str
        password: str = Field(min_length=12, max_length=128)

    @app.get('/api/sharing')
    def sharing_status(request: Request):
        if request.scope.get('lister.remote'):
            return {'remote': True, 'enabled': True, 'url': sharing.url}
        return sharing.status()

    @app.post('/api/sharing')
    def enable_sharing(body: SharingPreferences):
        try:
            return sharing.configure(body.address, body.password)
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(400, str(exc)) from exc
        except Exception as exc:
            raise HTTPException(400, 'Could not start home access. Check this PC’s network address and port 8766.') from exc

    @app.post('/api/sharing/disable')
    def disable_sharing():
        sharing.stop(disable=True)
        return sharing.status()

    @app.get('/api/sharing/laptop-kit')
    def laptop_kit():
        try:
            return Response(sharing.kit(), media_type='application/zip', headers={
                'Content-Disposition': 'attachment; filename="eBay-Lister-Laptop.zip"'})
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    class Preferences(BaseModel):
        shipping_policy: str | None = Field(default=None, max_length=250)
        payment_policy: str | None = Field(default=None, max_length=250)
        return_policy: str | None = Field(default=None, max_length=250)
        item_location: str | None = Field(default=None, max_length=250)
        default_card_condition: Literal['','Near Mint or Better','Excellent','Very Good','Poor'] | None = None
        source_folder: str | None = Field(default=None, min_length=1, max_length=2048)
        model: str | None = Field(default=None, min_length=1, max_length=120)
        provider: Literal['openai', 'claude'] | None = None
        claude_model: str | None = Field(default=None, min_length=1, max_length=120)
        api_key: str | None = Field(default=None, max_length=1024)
        claude_api_key: str | None = Field(default=None, max_length=1024)
        cloud_name: str | None = Field(default=None, max_length=120)
        upload_preset: str | None = Field(default=None, max_length=250)
        clear_api_key: bool = False
        clear_claude_api_key: bool = False
        clear_cloudinary: bool = False

        @field_validator('source_folder', 'model', 'claude_model')
        @classmethod
        def nonempty(cls, value):
            if value is not None and not value.strip():
                raise ValueError('Enter a nonempty value')
            return value.strip() if value else value

    @app.put('/api/config')
    def update_config(body: Preferences):
        try:
            return settings.update(body.model_dump())
        except RuntimeError as exc:
            raise HTTPException(400, str(exc)) from exc

    class Sync(BaseModel):
        pairing: Literal['consecutive', 'named', 'none'] = 'consecutive'
        auto_identify: bool = False

    @app.post('/api/sync')
    def sync(body: Sync):
        if not sync_lock.acquire(blocking=False):
            raise HTTPException(409, 'Folder sync is already running')
        try:
            with lock:
                if body.auto_identify and worker and worker.is_alive():
                    raise HTTPException(409, 'Wait for the current batch before syncing and identifying new photos')
                result = sync_folder(settings.public()['source_folder'], body.pairing, photos, connect, lock)
                if body.auto_identify and result['new_card_ids']:
                    try:
                        result['identification_job'] = start_batch(Batch(ids=result['new_card_ids'], operation='extract'))
                    except HTTPException as exc:
                        # Import has succeeded. Preserve it and offer manual retry
                        # rather than making a successful sync look like a failure.
                        result['identification_error'] = exc.detail
                return result
        except (ValueError, OSError) as exc:
            raise HTTPException(400, str(exc) if isinstance(exc, ValueError) else 'Cannot access the source folder') from exc
        finally:
            sync_lock.release()

    @app.get('/api/cards')
    def cards():
        with connect() as conn:
            return [decorate(json.loads(row[0])) for row in conn.execute('SELECT payload FROM cards ORDER BY rowid DESC')]

    @app.get('/api/batches')
    def export_batches():
        return history.list()

    def stock_book():
        if not tracker.config['enabled']:
            raise HTTPException(409, 'Connect your inventory workbook in Storage & SKUs first.')
        return tracker_snapshot(tracker.config['workbook'])

    @app.get('/api/stock')
    def stock_inventory():
        try:
            book = stock_book()
            records = stock.rows(book)
            with connect() as conn:
                photos_by_sku = {sku:json.loads(payload) for sku,payload in conn.execute(
                    'SELECT storage_assignments.sku,cards.payload FROM storage_assignments JOIN cards ON cards.id=storage_assignments.card_id')}
            for record in records:
                card = photos_by_sku.get(record['sku'])
                if card:record['photos'] = [card[side] for side in ('front','back') if card.get(side)]
            return dict(revision=book['digest'], records=records)
        except (TrackerError,OSError) as exc:
            raise HTTPException(409, str(exc) if isinstance(exc,TrackerError) else 'Cannot read inventory workbook') from exc

    class StockEdit(BaseModel):
        revision: str = Field(pattern=r'^[0-9a-f]{64}$')
        filing: Literal['To file','Filed','Missing','Removed']
        status: Literal['Draft','Active','Sold - to ship','Shipped','Ended']
        item_number: str = Field(default='', pattern=r'^\d{0,20}$')
        listed_price: Decimal | None = Field(default=None, ge=0, le=99999999, decimal_places=2)
        sold_date: date | None = None
        sku_status: Literal['Saved','Needs update']

    @app.put('/api/stock/{sku}')
    def edit_stock(sku: str, body: StockEdit):
        if body.status in ('Sold - to ship','Shipped') and not body.sold_date:
            raise HTTPException(422, 'Enter the actual sold date before marking sold or shipped.')
        if not sync_lock.acquire(blocking=False):
            raise HTTPException(409, 'Wait for sync or export before saving stock changes.')
        try:
            with lock:
                book = stock_book()
                if book['digest'] != body.revision:
                    raise TrackerError('Inventory changed. Refresh before saving.')
                stock.update(book['path'],root,sku,body.revision,body.model_dump(mode='json',exclude={'revision'}))
                return stock_inventory()
        except (TrackerError,OSError) as exc:
            raise HTTPException(409, str(exc) if isinstance(exc,TrackerError) else 'Could not save inventory workbook') from exc
        finally:
            sync_lock.release()

    @app.get('/api/batches/{ident}')
    def export_batch(ident: str):
        batch = history.get(ident)
        if not batch:
            raise HTTPException(404, 'Batch not found')
        # A history snapshot is deliberately not passed through mutable listing
        # generation. Existing storage assignments can decorate older snapshots.
        for card in batch['cards']:
            assignment = tracker.assignment(card['id'])
            if assignment:
                card['storage_sku'] = assignment['sku']
        return batch

    @app.post('/api/description')
    def generate_description(listing: Listing):
        # Preview only: never save or clear a card's manual edits implicitly.
        return {'description': build_description(listing.model_dump())}

    @app.post('/api/title')
    def generate_title(listing: Listing):
        return {'title': build_title(listing.model_dump())}

    class RemoveCards(BaseModel):
        ids: list[str] = Field(min_length=1)
        all_cards: bool = False

    @app.get('/api/trash')
    def trash_count():
        with connect() as conn:
            return {'count': conn.execute('SELECT COUNT(*) FROM trash').fetchone()[0]}

    @app.post('/api/trash/remove')
    def remove_cards(body: RemoveCards):
        if not sync_lock.acquire(blocking=False):
            raise HTTPException(409, 'Wait for folder sync or export to finish')
        try:
            with lock, connect() as conn:
                if worker and worker.is_alive():
                    raise HTTPException(409, 'Wait for the batch to finish')
                selected = [read(ident) for ident in dict.fromkeys(body.ids)]
                if any(unavailable(card) for card in selected):
                    raise HTTPException(409, 'Wait for processing to finish')
                if body.all_cards and set(body.ids) != {row[0] for row in conn.execute('SELECT id FROM cards')}:
                    raise HTTPException(409, 'Inventory changed. Refresh before clearing it.')
                for card in selected:
                    conn.execute('INSERT INTO trash VALUES (?,?,?)', (card['id'], json.dumps(card), datetime.now(timezone.utc).isoformat()))
                    conn.execute('DELETE FROM cards WHERE id=?', (card['id'],))
                return {'removed': len(selected)}
        finally:
            sync_lock.release()

    @app.post('/api/trash/restore')
    def restore_trash():
        with lock, connect() as conn:
            if worker and worker.is_alive():
                raise HTTPException(409, 'Wait for the batch to finish')
            rows = conn.execute('SELECT id,payload FROM trash ORDER BY rowid').fetchall()
            if any(conn.execute('SELECT 1 FROM cards WHERE id=?', (ident,)).fetchone() for ident, _ in rows):
                raise HTTPException(409, 'A card already exists; nothing restored')
            conn.executemany('INSERT INTO cards VALUES (?,?)', rows)
            conn.execute('DELETE FROM trash')
            return {'restored': len(rows)}

    class Descriptions(BaseModel):
        ids: list[str] = Field(min_length=1)

    @app.post('/api/descriptions')
    def generate_descriptions(body: Descriptions):
        with lock:
            selected = [read(ident) for ident in dict.fromkeys(body.ids)]
            if any(unavailable(card) or card['state'] == 'exported' for card in selected):
                raise HTTPException(409, 'Select unexported cards that are not queued or processing')
            # Validate every selected card before writing; commit all changes together.
            with connect() as conn:
                for card in selected:
                    card['listing']['description'] = build_description(card['listing'])
                    card['listing']['reviewed'] = False
                    card['state'] = 'needs_review'
                    conn.execute('UPDATE cards SET payload=? WHERE id=?', (json.dumps(card), card['id']))
            return {'updated': len(selected)}

    @app.post('/api/import')
    def import_photos(files: list[UploadFile] = File(...)):
        if not 1 <= len(files) <= 100:
            raise HTTPException(400, 'Import 1–100 photos at a time')
        imported = []
        try:
            for file in files:
                if Path(file.filename or '').suffix.lower() not in ('.jpg', '.jpeg', '.png', '.webp', '.heic', '.heif'):
                    raise HTTPException(400, 'Unsupported photo format')
                content = file.file.read(25 * 1024 * 1024 + 1)
                if len(content) > 25 * 1024 * 1024:
                    raise HTTPException(400, 'Each photo must be at most 25 MB')
                name = uuid4().hex + Path(file.filename).suffix.lower()
                path = photos / name
                path.write_bytes(content)
                imported.append((name, file.filename))
                services.jpeg(path)  # Decode before adding anything to inventory.
        except Exception as exc:
            for name, _ in imported:
                (photos / name).unlink(missing_ok=True)
            if isinstance(exc, HTTPException):
                raise
            raise HTTPException(400, 'Cannot decode photo; check format or HEIC support') from exc
        # Every image starts independently. Pairing is explicit, so a missing back cannot shift the batch.
        result = []
        with lock:
            for name, original in imported:
                card = dict(id=uuid4().hex, front=name, back=None, original=original,
                    front_url=None, back_url=None, listing=Listing().model_dump(mode='json'),
                    state='imported', warnings=[], error=None, usage={})
                save(card)
                result.append(decorate(card))
        return result

    @app.get('/api/photos/{name}')
    def photo(name: str, full: bool = False):
        if Path(name).name != name or not (photos / name).is_file():
            raise HTTPException(404)
        return Response(services.jpeg(photos / name, vision=not full), media_type='image/jpeg')

    @app.put('/api/cards/{ident}')
    def edit(ident: str, listing: Listing, request: Request):
        with lock:
            card = read(ident)
            expected = request.headers.get('if-match')
            if (expected is not None and expected != revision(card)) or (request.scope.get('lister.remote') and not expected):
                raise HTTPException(409, 'This card changed on another screen. Your edits have not been saved. Copy your edits before reopening the card to review the latest version.')
            if unavailable(card):
                raise HTTPException(409, 'Processing; wait before editing')
            updated = listing.model_dump(mode='json')
            previous = card['listing']
            if not updated['title'].strip() or updated['title'] == previous['title'] and previous['title'] in (build_title(previous), legacy_title(previous)):
                updated['title'] = build_title(updated)
                if updated['title'] != listing.title:
                    updated['reviewed'] = False
            # Keep generated descriptions current, while preserving custom writing.
            if not updated['description'].strip() or (updated['description'] == previous['description'] and previous['description'] in (build_description(previous), build_description(previous, legacy=True))):
                updated['description'] = build_description(updated)
            card['listing'] = updated
            card['state'] = 'ready' if not issues(card) else 'needs_review'
            save(card)
            return decorate(card)

    class Pair(BaseModel):
        back_id: str

    @app.post('/api/cards/{ident}/pair')
    def pair(ident: str, body: Pair):
        with lock:
            card, back = read(ident), read(body.back_id)
            if ident == body.back_id or card['back'] or back['back'] or any(c['state'] != 'imported' for c in (card, back)):
                raise HTTPException(409, 'Pair two unprocessed single photos')
            card.update(back=back['front'], back_original=back['original'], state='needs_review')
            with connect() as conn:
                conn.execute('UPDATE cards SET payload=? WHERE id=?', (json.dumps(card), ident))
                conn.execute('DELETE FROM cards WHERE id=?', (body.back_id,))
            return decorate(card)

    @app.post('/api/cards/{ident}/unpair')
    def unpair(ident: str):
        with lock:
            card = read(ident)
            if not card['back'] or unavailable(card):
                raise HTTPException(409, 'No removable back photo')
            back = dict(id=uuid4().hex, front=card['back'], back=None, original=card.get('back_original', 'Separated back photo'),
                front_url=None, back_url=None, listing=Listing().model_dump(mode='json'), state='imported', warnings=[], error=None, usage={})
            card.update(back=None, front_url=None, back_url=None, state='imported', warnings=[])
            card['listing']['reviewed'] = False
            with connect() as conn:
                for item in (card, back):
                    conn.execute('INSERT OR REPLACE INTO cards VALUES (?,?)', (item['id'], json.dumps(item)))
            return decorate(card)

    @app.post('/api/cards/{ident}/retry-archive')
    def retry_archive(ident: str):
        if not sync_lock.acquire(blocking=False):
            raise HTTPException(409, 'Wait for folder sync to finish before retrying archive')
        try:
            with lock:
                card = read(ident)
                export_id = card.get('last_export_id', '')
                if card['state'] != 'exported' or not export_id or not (root / 'exports' / f'{export_id}.csv').is_file():
                    raise HTTPException(409, 'Only an exported card with a saved CSV can retry its photo archive')
                archive_card(card, connect)
                save(card)
                return decorate(card)
        finally:
            sync_lock.release()

    @app.post('/api/cards/{ident}/rename-photos')
    def rename_photos(ident: str):
        if not sync_lock.acquire(blocking=False):
            raise HTTPException(409, 'Wait for sync or export before renaming')
        try:
            with lock:
                card = read(ident)
                if unavailable(card) or card.get('last_export_id'):
                    raise HTTPException(409, 'Choose an identified, unexported card that is not processing')
                if not card['listing']['player'].strip():
                    raise HTTPException(400, 'Identify the card or save a player name first')
                rename_card(card, connect)
                save(card)
                return decorate(card)
        finally:
            sync_lock.release()

    @app.post('/api/cards/{ident}/{operation}')
    def process(ident: str, operation: str):
        return process_card(ident, operation)

    def process_card(ident, operation, job_id=None, connection_values=None):
        if operation not in ('extract', 'upload', 'swap'):
            raise HTTPException(404)
        with lock:
            card = read(ident)
            if card['state'] == 'processing' or (card.get('job_id') and card['job_id'] != job_id):
                raise HTTPException(409, 'Already processing')
            if operation == 'swap':
                if not card['back']:
                    raise HTTPException(400, 'No back photo')
                card['front'], card['back'] = card['back'], card['front']
                card['original'], card['back_original'] = card.get('back_original', 'Back photo'), card['original']
                card['front_url'], card['back_url'] = card['back_url'], card['front_url']
                card['listing']['reviewed'] = False
                card['state'] = 'needs_review'
                save(card)
                return decorate(card)
            card.pop('before_queue', None)
            card.update(state='processing', error=None)
            if operation == 'extract':
                card['listing']['reviewed'] = False
            save(card)
        try:
            if operation == 'extract':
                chosen = connection_values or settings.runtime()
                with services.configuration(chosen):
                    fields, usage = services.extract([photos / card[k] for k in ('front', 'back') if card[k]])
                card['usage'] = usage
                card['extraction_provider'] = chosen['LISTER_AI_PROVIDER']
                card['extraction_model'] = chosen['ANTHROPIC_MODEL'] if chosen['LISTER_AI_PROVIDER'] == 'claude' else chosen['OPENAI_MODEL']
                card['warnings'] = fields.pop('warnings')
                if fields.pop('images_match') is False:
                    card['warnings'].append('Front/back may not match; inspect pairing')
                fields = {**item_specifics.FIELDS, **grading.DEFAULTS, **fields}
                fields.pop('card_condition',None)  # Physical condition is a human review choice.
                card['listing'].update(fields)
                card['listing']['condition_id'] = '2750' if fields['is_graded'] else '4000'
                card['listing'].update(title=build_title(fields), reviewed=False,
                    description=build_description(fields))
                with sync_lock, lock:
                    rename_card(card, connect)
            else:
                for side in ('front', 'back'):
                    if card[side] and not card[side + '_url']:
                        with services.configuration(settings.runtime()):
                            card[side + '_url'] = services.upload(photos / card[side])
                        save(card)  # Retain successful front upload when back fails.
            card['state'] = 'ready' if not issues(card) else 'needs_review'
        except Exception as exc:
            card.update(state='failed', error=services.safe_error(exc))
        with lock:
            save(card)
        return decorate(card)

    def read_job(ident):
        with connect() as conn:
            row = conn.execute('SELECT payload FROM jobs WHERE id=?', (ident,)).fetchone()
        if not row:
            raise HTTPException(404, 'Batch not found')
        return json.loads(row[0])

    def save_job(job):
        with connect() as conn:
            conn.execute('INSERT OR REPLACE INTO jobs VALUES (?,?)', (job['id'], json.dumps(job)))

    def run_batch(ident, connection_values):
        try:
            for card_id in read_job(ident)['ids']:
                with lock:
                    job = read_job(ident)
                    if job['state'] == 'cancelling' or stopping.is_set():
                        break
                    job['current'] = card_id
                    save_job(job)
                result = process_card(card_id, job['operation'], ident, connection_values)
                with lock:
                    job = read_job(ident)
                    finished = read(card_id)
                    finished.pop('job_id', None)
                    save(finished)
                    job['results'].append({'id': card_id, 'state': result['state']})
                    job['completed'] += 1
                    job['failed'] += int(result['state'] == 'failed')
                    save_job(job)
        except Exception:
            with lock:
                job = read_job(ident)
                job['state'] = 'interrupted'
                save_job(job)
        finally:
            with lock:
                job = read_job(ident)
                if job['state'] != 'interrupted':
                    job['state'] = ('cancelled' if job['state'] == 'cancelling' else
                                    'interrupted' if stopping.is_set() else 'completed')
                job['current'] = None
                # Release every reservation and restore unstarted cards atomically.
                with connect() as conn:
                    for card_id in job['ids']:
                        card = read(card_id)
                        if card.get('job_id') == ident:
                            card.pop('job_id', None)
                            if card['state'] == 'queued':
                                card['state'] = card.pop('before_queue')
                            elif card['state'] == 'processing':
                                card.update(state='failed', error='Interrupted; retry the operation')
                            conn.execute('UPDATE cards SET payload=? WHERE id=?', (json.dumps(card), card_id))
                    conn.execute('UPDATE jobs SET payload=? WHERE id=?', (json.dumps(job), ident))

    class Batch(BaseModel):
        ids: list[str] = Field(min_length=1)
        operation: Literal['extract', 'upload']

    @app.get('/api/jobs')
    def jobs():
        with connect() as conn:
            return [json.loads(row[0]) for row in conn.execute('SELECT payload FROM jobs ORDER BY rowid DESC LIMIT 20')]

    @app.post('/api/jobs')
    def start_batch(body: Batch):
        nonlocal worker
        with lock:
            if stopping.is_set() or (worker and worker.is_alive()):
                raise HTTPException(409, 'A batch is still running; wait for it to finish')
            selected = [read(ident) for ident in dict.fromkeys(body.ids)]
            if any(unavailable(card) for card in selected):
                raise HTTPException(409, 'One or more cards are already queued or processing')
            connections = settings.runtime()
            provider = connections['LISTER_AI_PROVIDER']
            required = (('ANTHROPIC_API_KEY' if provider == 'claude' else 'OPENAI_API_KEY'),) if body.operation == 'extract' else ('CLOUDINARY_CLOUD_NAME', 'CLOUDINARY_UPLOAD_PRESET')
            if any(not connections.get(key) for key in required):
                raise HTTPException(400, 'Configure the connection in Settings before starting this batch')
            job = dict(id=uuid4().hex, operation=body.operation, ids=[c['id'] for c in selected],
                state='running', completed=0, failed=0, current=None, results=[],
                created_at=datetime.now(timezone.utc).isoformat())
            if body.operation == 'extract':
                job.update(provider=provider, model=connections['ANTHROPIC_MODEL'] if provider == 'claude' else connections['OPENAI_MODEL'])
            with connect() as conn:
                for card in selected:
                    card.update(before_queue=card['state'], state='queued', job_id=job['id'])
                    conn.execute('UPDATE cards SET payload=? WHERE id=?', (json.dumps(card), card['id']))
                conn.execute('INSERT INTO jobs VALUES (?,?)', (job['id'], json.dumps(job)))
            worker = threading.Thread(target=run_batch, args=(job['id'], connections), daemon=True)
            worker.start()
            return job

    @app.post('/api/jobs/{ident}/cancel')
    def cancel_batch(ident: str):
        with lock:
            job = read_job(ident)
            if job['state'] == 'running':
                job['state'] = 'cancelling'
                save_job(job)
            return job

    class Export(BaseModel):
        ids: list[str]

    @app.post('/api/export/check')
    def check_export(body: Export):
        # Read-only preflight: do not reserve SKUs, write CSVs, or move photos.
        with lock:
            selected = [read(ident) for ident in dict.fromkeys(body.ids)]
            blockers = [{'id':c['id'],'title':c['listing']['player'] or c['original'],
                         'issues':issues(c)+(['Wait for processing'] if unavailable(c) else [])} for c in selected]
            blockers = [c for c in blockers if c['issues']]
            if not selected or blockers:
                return dict(ready=False,kind='listing',message='Review the remaining listing checks.',cards=blockers)
            if tracker.config['enabled']:
                try:
                    book=tracker_snapshot(tracker.config['workbook'])
                    planned=allocate_skus(selected,tracker.allocation_book(book),tracker.assignments(),tracker.config['start_section'],tracker.config.get('graded_section',''))
                    if sum(row['sku'] not in book['records'] for row in planned.values())>len(book['blanks']):
                        raise TrackerError('No prepared inventory rows remain in the tracker.')
                except TrackerError as exc:
                    divider=tracker.config.get('next_divider')
                    message=('Cards are ready, but storage needs another divider. Add '+divider+' physically, then confirm it in Storage & SKUs.'
                             if str(exc).startswith('No installed divider slots') and divider else str(exc))
                    return dict(ready=False,kind='storage',message=message,next_divider=divider,cards=[])
            return dict(ready=True,kind='ready',message=f'{len(selected)} cards are ready to export.',cards=[])

    @app.post('/api/export')
    def export(body: Export):
        # Do not let sync reimport a file in between export and its archive move.
        if not sync_lock.acquire(blocking=False):
            raise HTTPException(409, 'Wait for folder sync to finish before exporting')
        try:
            return export_cards(body)
        finally:
            sync_lock.release()

    def export_cards(body):
        with lock:
            selected = [read(ident) for ident in dict.fromkeys(body.ids)]
            if not selected or any(issues(c) or unavailable(c) for c in selected):
                raise HTTPException(400, 'Select reviewed cards with complete listing fields and uploaded photos')
            book, planned = None, {}
            if tracker.config['enabled']:
                try:
                    book, planned = tracker.plan(selected)
                except TrackerError as exc:
                    raise HTTPException(409, str(exc)) from exc
            stream = io.StringIO(newline='')
            graded_export = any(c['listing'].get('is_graded') for c in selected)
            header = HEADER_ROW + ','+','.join(item_specifics.COLUMNS) + (','+','.join(grading.CSV_COLUMNS) if graded_export else '')
            stream.write('\r\n'.join(INFO_ROWS + [header]) + '\r\n')
            writer = csv.writer(stream, lineterminator='\r\n')
            def safe(value):
                value = str(value)
                return "'" + value if value.lstrip().startswith(('=', '+', '-', '@')) else value
            for card in selected:
                item = card['listing']
                assignment = planned.get(card['id']) or tracker.assignment(card['id'])
                writer.writerow(['Draft', assignment['sku'] if assignment else card['id'], item['category_id'], safe(item['title']), '',
                    '' if item['price'] is None else f"{float(item['price']):.2f}", '1', '|'.join(card[s + '_url'] for s in ('front', 'back') if card[s + '_url']),
                    item['condition_id'], description_html(item['description']), 'FixedPrice'] +
                    [safe(value) for value in item_specifics.values(item,settings.values)] +
                    (['275010', grading.GRADE_IDS[item['grade']], item['certification_number']] if graded_export and item.get('is_graded') else ['','',''] if graded_export else []))
            export_id = uuid4().hex
            export_dir = root / 'exports'
            export_dir.mkdir(exist_ok=True)
            saved_csv = export_dir / f'{export_id}.csv'
            # Persist the complete CSV before any original photo is renamed or moved.
            with saved_csv.open('x', encoding='utf-8', newline='') as output:
                output.write(stream.getvalue())
                output.flush()
                os.fsync(output.fileno())
            if book:
                try:
                    tracker.apply(selected, book, planned, export_id)
                except TrackerError as exc:
                    raise HTTPException(409, str(exc) + ' Recovery CSV saved; no originals moved. Retry after resolving the tracker problem.') from exc
            archive_warning_count = 0
            with connect() as conn:
                snapshots = []
                for card in selected:
                    snapshot = json.loads(json.dumps(card))
                    snapshot.update(state='exported', last_export_id=export_id)
                    assignment = planned.get(card['id']) or tracker.assignment(card['id'])
                    if assignment:
                        snapshot['storage_sku'] = assignment['sku']
                    snapshots.append(snapshot)
                history.record(conn, export_id, snapshots)
            for card in selected:
                card['state'] = 'exported'
                card['last_export_id'] = export_id
                save(card)
                archive_warning_count += len(archive_card(card, connect))
                save(card)
        return Response(stream.getvalue(), media_type='text/csv', headers={
            'Content-Disposition': 'attachment; filename="eBay_Drafts.csv"',
            'X-Export-ID': export_id, 'X-Archive-Warnings': str(archive_warning_count)})

    @app.get('/api/exports/{export_id}')
    def download_export(export_id: str):
        if len(export_id) != 32 or any(c not in '0123456789abcdef' for c in export_id):
            raise HTTPException(404)
        path = root / 'exports' / f'{export_id}.csv'
        if not path.is_file():
            raise HTTPException(404)
        return FileResponse(path, media_type='text/csv', filename=f'eBay_Drafts_{export_id[:8]}.csv')

    dist = ROOT / 'frontend' / 'dist'
    if dist.exists():
        app.mount('/', StaticFiles(directory=dist, html=True), name='ui')
    return app


app = create_app()
