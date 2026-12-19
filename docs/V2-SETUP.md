# eBay Draft Lister v2 — Windows setup

## Everyday use

Follow the five steps across the top of the app. The line beneath them explains the next action and the buttons show how many cards are waiting.

1. **Add photos** opens the source-folder/import tools. Sync the existing source folder to add new photos. Already imported versions stay skipped.
2. **Identify** sends only new unidentified cards to your configured AI provider when clicked. This uses API credits; already identified cards do not need another call.
3. **Review** opens the unreviewed cards with photos beside the fields. Correct any details, then use **Mark reviewed & next**. It saves the card, marks review complete and opens the next unreviewed card. The last review switches to the Reviewed list. **Save edits only** keeps a draft without marking it reviewed. Changing listing fields clears the review until you confirm again.
4. **Upload photos** uploads missing photos for reviewed cards. You do not need to select every card manually. The Reviewed view stays visible and labels show which cards still need uploads.
5. **Export CSV** exports all currently ready cards, saves a recovery copy and moves their originals to Listed. To export a smaller group, select its checkboxes and use **Export selected CSV**. Incomplete cards remain in inventory; **Show checks to fix** opens the exact listing problems. Price is optional and belongs in your final eBay draft review before publishing.

Status labels distinguish **To review**, **Reviewed · upload photos**, **Fix listing**, **Ready to export** and **CSV exported**. Exported means the file was generated, not that eBay accepted or published it. The usual review view hides maintenance controls. **Add photos & tools** reveals source settings, optional batch actions and a collapsed **Inventory tools & Trash** section. **Photo tools** holds pairing corrections and deliberate per-card reprocessing. Optional pricing and category/condition IDs are collapsed under Optional details; descriptions still generate for export.

## Start here

1. Install Python 3.12+ (include the `py` launcher) and Node.js 22 LTS+ (includes npm).
2. Download or check out `feature/openai-v2-ui`. Double-click `setup-windows.cmd`. Internet access is required for dependency downloads. Setup creates a project-local Python environment and builds the UI.
3. Open **eBay Draft Lister** from the desktop shortcut, or double-click `eBay Draft Lister.vbs` (the existing `launch-windows.cmd` also starts desktop mode). The app opens in its own native Windows window, with no browser tab or command window required. Open **Settings & connections** to choose OpenAI or Claude and enter its API key, plus your Cloudinary cloud name and unsigned upload preset. Changes apply immediately. Leave connections blank to use sync, pairing and manual editing offline. Keep the preset restricted to image uploads in Cloudinary.
4. Close the app window to stop its local server. Unsaved edits or running work trigger a close warning. No Node server is needed after setup. Advanced users can still use `.env` or environment variables; saved Settings overrides those values. Restart after manually changing `.env`, and never commit it.

The default launcher is a native Windows window built with pywebview and Microsoft Edge WebView2. It owns the local FastAPI server; your browser is not required. Inventory, source folder, encrypted API keys and recovery CSVs remain in the same existing data folder. No migration or re-import is needed. The local workspace can optionally be shared with your laptop over your home network.

Setup installs the desktop component, builds the interface and creates the desktop shortcut with a card icon. Python 3.12+ and the Microsoft Edge WebView2 Evergreen Runtime are required on Windows. The desktop component also uses the Windows .NET Framework runtime. If desktop startup fails, install the missing runtime and rerun setup. See [pywebview’s Windows documentation](https://pywebview.flowrl.com/guide/installation.html).

For an existing installation, finish any running batch and close the old browser server’s command window before opening desktop mode. The launcher reserves its server port before opening inventory and refuses to attach to another running copy. `launch-browser.cmd` remains an explicit browser fallback; keep its command window open while using browser mode. The default desktop launcher does not open a browser automatically.

The desktop shortcut depends on this project folder and its virtual environment; keep the folder in place. Recreate the shortcut with `install-shortcut.ps1` if you relocate the folder. A signed standalone installer/executable distribution is not included in this increment.

## Desktop window behavior

CSV export and recovery downloads open the native Windows **Save As** dialog. Choose a location and save the CSV as usual. The server recovery copy is already saved, so cancelling that dialog does not undo an export or any completed archive moves; use **Download saved CSV** to save it later without creating another export. Photo import uses the native file picker inside the app window. Folder sync still reads your saved source folder directly.

Closing a clean, idle app exits immediately. If unsaved edits, a request or a batch is running, a warning lets you stay in the app. If you proceed, the launcher stops new batch work and shuts down its owned server. In-flight work may be interrupted; restart recovery retains completed work and makes unfinished cards retryable. Finish a sync/export/batch before closing when possible.

Startup errors appear in a Windows message box. Diagnostic logs are rotated in `data/logs/desktop.log` (or the configured data folder’s `logs` directory). The desktop renderer does not expose a Python control bridge to the UI. Downloads are enabled; file-URL navigation and developer tools are disabled by default. Your API credentials remain in the backend’s protected settings, not browser storage.

## Workflow

- **Sync folder** defaults to `Z:\Match Day Cards\eBay`. It reads all supported photos directly in that folder without a 100-photo batch limit, copies new/changed images into `data/photos`, and skips previously synced source-file versions. It does not recurse into Listed, Done, Needs Review or any other subfolder. Sync itself leaves originals untouched; identification renames verified synced originals. A source file modified since the last sync becomes a new inventory item; its previous item and edits are preserved. Run again after dropping more photos into the folder. The source drive must be connected in the Windows session running the app.
- In **Pairing suggestions**, matching `_front`/`_back` filenames are grouped first. The default then groups unnamed photos in natural filename order (1, 2, 10, 11), two at a time. These are suggestions, not verified identities: every pair is flagged for review and an odd leftover remains a single. Choose filename-only matching or keep all photos separate when order is unreliable. Existing edited/processed cards are not regrouped. A deliberate separation is respected on repeat sync. A later named back photo can join its previously synced unprocessed named front.
- The **Import photos** file picker remains available. Select as many photos as needed; the UI sends them in chunks of 100, so the underlying per-request limit no longer limits one selection. Picker-imported photos remain separate until manually paired, or recognized by a later folder sync with the same filename/content. Browser file pickers cannot be forced to open a fixed drive folder, so **Sync folder** is the default-path workflow. Both methods support JPEG, PNG, WEBP and HEIC/HEIF with a 25 MB per-photo limit. Corrupt/unreadable folder files are reported without discarding successful imports.
- Select the front image. Choose another unprocessed image as its back and click **Pair**. Use **Swap sides** or **Separate photos** to correct a pairing. Singles are permitted; the review checkbox includes the decision to proceed without a back.
- **Identify with OpenAI** or **Identify with Claude** sends resized JPEGs only to your selected provider and vision model and validates its structured output. It creates an optimized title of at most 80 characters. Unknowns and mismatches require human inspection. Re-identifying replaces extracted fields/title/description, clears review, and retains manual price. It is a deliberate additional API call, not an automatic background action. Token usage is stored per card; no potentially stale dollar estimate is shown.
- Edit player, set, flags, title, description, price, category and condition IDs. Condition defaults to the original raw-card ID; verify it for your card. There are no asserted Mint grades, on-card autograph claims, shipping promises, comps, or generated prices. The generated description is a starting point.
- Save edits before other actions. **Upload listing photos** sends full-resolution, orientation-corrected JPEGs to Cloudinary, including HEIC inputs. These are public hosted listing photos. The API key never reaches the UI. Uploaded sides are cached and reused after a partial failure.
- Review all fields and photos, leave price blank to set it in eBay (or optionally enter a positive USD price with at most two decimals), use Mark reviewed & next to save and confirm review. The checklist shows remaining blockers. Select eligible cards in inventory and **Export selected CSV**.
- Export creates drafts only. Upload the file to Seller Hub → Reports → Upload. Review drafts, current category/condition requirements, shipping, location, return/payment policies and price in Seller Hub before publishing. The CSV keeps the original template information rows, exact column order and identifiers, CRLF line endings, and pipe-separated photo URLs. A stable inventory ID is now populated in the existing SKU column. Formula-like text is escaped for spreadsheet safety.

### Buyer-friendly descriptions

New card identification automatically generates a buyer-friendly description from the extracted fields: a player/parallel/print-run headline, a year/set/player/team introduction, card-detail bullets, a condition-photo reminder and a simple invitation to ask questions. Missing fields are omitted. Rookie, autograph and relic details appear only when their corresponding card flags are enabled; no autograph type, grade, shipping promise, value/comps, investment claim or unsupported rarity claim is invented.

For cards already in inventory, correct the fields and click **Generate description** in the review editor. This is a local template action with no AI request or API charge. It replaces the draft description, clears review and shows a preview; click **Save changes** or **Save & next** to keep it. The existing saved description and manual price remain untouched until you save. Existing/custom descriptions are never replaced automatically. To update a batch, save any open edits, use **Select visible** (or check specific cards), then **Generate selected descriptions**. This explicitly replaces and saves the selected unexported cards’ descriptions from their saved fields, preserves their prices, and clears review so you can check them before exporting. No AI connection or API credit is needed. Exported/queued/processing cards are protected, and invalid selections are rejected without partial updates. Apply a search/filter first to limit the batch. If you edit fields later, click Generate description again to update the copy, or edit the description text yourself.

The preview updates as you type. Descriptions are edited as plain text: blank lines become paragraphs and lines beginning `- ` become bullet points. CSV export converts this text into escaped HTML paragraphs/bullets so the layout survives in the eBay description column. Do not paste HTML markup into the editor; it is treated as text, not executable formatting. The existing CSV information rows, columns, photo URLs and price handling are unchanged. Review the final description against the actual photos before approving/exporting.

### Reviewing a batch efficiently

Use **Search inventory** to find cards by player, set, card number, title or original photo filename. Multiple search words must all match. Filters include **Needs attention**, **No price set (optional)**, **Not reviewed**, **Photos not uploaded**, and **Archive warnings**, in addition to processing states. Sort by newest, player name or natural photo order. The visible count and selection count are shown separately; changing the search/filter clears the selection. **Select visible** skips queued, processing and already exported cards. You can still select an exported card individually for a deliberate re-export, or use its saved CSV download to avoid creating a second export.

**Previous** and **Next** browse cards; unsaved changes prompt before switching. **Mark reviewed & next** is the main completion action: it saves and confirms the review, then opens the next unreviewed card. **Save edits only** saves work without completing the review. New edits clear review, so confirm them again before export. The export checklist shows any remaining title or photo requirements. Prices are optional; entered prices must be positive with at most two decimal places.

Click either card photo to enlarge the full-resolution local image, useful for reading small text and checking parallels. Close it with Escape, the Close button or the backdrop. This does not send photos to an external service.

Service failures now give specific next steps for rejected API keys/access, unavailable model IDs, rate/credit limits, timeouts, connection problems, invalid requests and temporary server problems. Raw provider response bodies and credentials are never shown. A missing configured key or refused/incomplete extraction remains actionable, and unknown failures retain a generic safe message. No automatic cross-provider fallback is introduced.

### Background batches

Use the inventory checkboxes or **Select visible** to select cards, then choose **Identify selected** or **Upload selected photos**. The former 100-card batch cap is removed. Save unsaved edits first. Identification sends the selected photos to your chosen provider and replaces extracted fields; upload sends them to Cloudinary. Selecting incomplete cards is allowed for processing, while **Export selected CSV** remains disabled until every selected card meets its checklist.

### Choosing OpenAI or Claude

Open **Settings & connections → Identification provider** and choose **OpenAI** or **Claude (Anthropic)**. Enter the matching API key in that provider’s field and click **Save settings**. Only the selected provider’s model field is required; leaving the other model blank preserves its saved value. Both providers’ keys and model names are stored independently; switching providers does not erase the other connection. Blank key fields keep saved keys, while each remove checkbox clears only its own provider. Existing installations keep OpenAI selected and preserve the previous OpenAI model/key.

The default model fields are `gpt-4.1-mini` for OpenAI and `claude-sonnet-4-6` for Claude. You can enter another model ID with vision and structured-output support available to your account. API keys must belong to the selected provider; the app never substitutes the other provider when a key is missing or a request fails. The sidebar and identification buttons name the selected provider. “Configured” means a key is saved, not that it has been verified with the service.

Changes apply to new identification requests. Each background identification batch keeps a snapshot of its starting provider, model and credentials, so changing Settings cannot send later cards in that batch to a different service. The job records its provider/model; cards record the provider/model from their latest successful extraction. Keys are never included in job/card records. An existing listing is not re-identified merely because you switch providers; manually re-identifying replaces extracted fields and clears review, while retaining your manual price. Both providers use the same card schema, title rules, review checks and CSV export.

Advanced environment configuration: `LISTER_AI_PROVIDER=openai` or `claude`, `OPENAI_API_KEY`, `OPENAI_MODEL`, `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL`. Saved Settings takes precedence. If upgrading a different checkout, rerun `setup-windows.cmd` to install the new Claude SDK and rebuild the UI. Restart the server and refresh the browser after updating application code.

The Claude adapter uses the Messages API’s Pydantic structured-output helper, JPEG image blocks, token usage recording and refusal/incomplete-response checks: [Claude structured outputs](https://platform.claude.com/docs/en/build-with-claude/structured-outputs). No live account calls were made during automated verification.

### Settings and credentials

**Settings & connections** is available in the sidebar and beside **Sync folder**. Change the source folder, identification provider, each provider’s model/API key, and Cloudinary connection there. Blank credential fields preserve the current values; explicit remove checkboxes disable the connections, including environment-variable fallback. API keys and upload presets are never returned to the browser after saving. On Windows, credentials are encrypted with DPAPI for your current Windows account and stored in `data/settings.json`; other systems can use environment variables. Copying encrypted settings to another Windows account will not transfer access: remove/recreate that settings file and enter credentials again. Keep backups private. The folder and model are ordinary preferences.

Sync is manual (click to rescan), not a continuous folder watcher. It does not call either AI provider or upload to Cloudinary. Review suggested pairs first, then start identification/upload explicitly. Very large syncs may take time while files are copied and checked; the button shows “Syncing folder…” until the report is ready. Repeat sync after files finish copying if they changed during the scan.

One batch runs at a time, processing cards sequentially. Its progress panel shows finished and failed counts and stays available after refreshing the page. You can browse and edit other, unqueued cards while it runs. Polling preserves unsaved edits. Queued/in-flight cards reject edits, pairing changes and duplicate processing; finished cards become editable again. Individual failures do not stop the remaining batch.

**Cancel batch** finishes the current card and skips the remaining cards. It cannot undo an API call already sent. Completed fields and upload URLs stay saved, while unstarted cards return to their prior states. The panel records cancelled/completed/interrupted status; the latest 20 batch records are available through the local API, and the UI displays the latest one. To retry, filter the inventory for failed cards or select unfinished cards and start another batch.

On shutdown, the worker stops before starting another card. A hard shutdown may interrupt an in-flight call; startup marks that card failed, restores unstarted cards, and records the batch as interrupted. Work is never automatically resubmitted or charged again after restart. Jobs and reservations use the existing SQLite database; adding the jobs table is automatic and preserves existing inventory.

### Renaming and moving exported photos

After you finalize and export selected cards, the app first saves the complete eBay CSV in `data/exports/<export-id>.csv`. Only after that succeeds does it rename the original synced photos and move them into a `Listed` folder alongside those originals. For your default source, this is `Z:\Match Day Cards\eBay\Listed`.

Names include the player, year, set, a stable card ID suffix and side, for example `Jane_Player_2024_Test_Set_a1b2c3d4_front.jpg` and `_back.jpg`. Original photo bytes and file formats are preserved: HEIC originals retain `.heic`; hosted listing photos remain JPEG. Collisions receive a numeric suffix, and existing files are never overwritten. The copied inventory photos stay intact so previews and recovery continue to work.

Only cards included in the successfully generated CSV are archived. Failed/incomplete or unselected cards stay where they are. The app checks each original against the imported content before moving; changed photos are left untouched with a warning. It uses the source location recorded during sync, even if you later change the configured source folder. Picker-only photos have no reliable original path, so sync their source folder first if you want originals archived automatically.

If the network drive is disconnected, a photo is locked, missing or changed, or another move fails, the CSV is still available. The export summary and card’s **Export & photo archive** section show warnings. Use **Retry photo archive** in the exported card’s archive section to retry without generating another CSV; successfully moved photos are not moved again. A journal recovers a rename completed just before an interruption. Exporting again generates another CSV, so avoid uploading duplicate drafts to eBay.

Archive retry is available only for an exported card with a saved CSV; it preserves that export and does not call AI or Cloudinary. Each exported card has **Download saved CSV**, which recovers its last export without creating another export or moving more files. This also covers a failed browser download after the server has saved the CSV and moved the photos. Back up `data/exports` with the rest of `data`. “Listed” means a CSV was generated, not that eBay accepted or published the listing. Tests used generated temporary photos only; real source files were not moved during development.

Export status records file generation, not confirmed Seller Hub import. Repeat export is allowed for recovery; importing twice can create duplicate eBay drafts. No eBay credentials or publishing API are used.

## Persistence and recovery

Inventory fields, photo references, extraction results, token usage, warnings, successful upload URLs, batch progress and states persist in `data/inventory.sqlite3`. Card states are imported, queued, processing, needs_review, ready, failed, exported. Restart converts interrupted processing into a retryable failed state. Failed requests retain fields and photos. The single server serializes inventory changes and rejects edits while a card is queued or processing. API/network timeouts are bounded; Both AI SDKs use a 60-second request timeout and two retries for transient failures, while Cloudinary retries network failures, 429 and server errors up to three attempts. A crash after a remote upload succeeds but before its URL is saved may create an orphan hosted image on retry.

Back up the entire `data` folder with the app stopped; keep the database and photos together. `LISTER_DATA_DIR` may point to another local folder. No permanent photo cleanup or legacy inventory migration is included yet. Never delete `data` to troubleshoot without a backup. Avoid concurrent instances on the same data folder.

### Review, descriptions and Trash

The interface uses dark mode and opens in focused review by default. Photos remain visible beside the listing fields, which scroll independently on desktop and laptop screens. **Add photos & tools** reveals import and batch setup controls. The description preview is removed; Description and Category & condition IDs are collapsed to keep the review compact. Descriptions are still generated and exported, and custom text remains editable when you expand Description. Switch between Both photos, Front and Back; click a photo for its full-resolution view. The compact photo action buttons share a single row, with horizontal scrolling on small windows. Use Previous, Next or Save & next to work through the filtered inventory.

Sync does not run identification. After importing/pairing, use **Identify new cards** to submit the unidentified inventory to the configured provider. This makes paid API calls only when clicked. Descriptions start generating once both player and set are known; empty imported cards do not acquire an unsaved placeholder description that blocks identification. Completed batch banners are shown only when their cards remain in inventory; active batches remain visible.

Descriptions are generated during identification and automatically previewed as you change card details. Generated text is saved with the listing. Typing in Description text switches that card to manual writing; subsequent edits preserve that text. Generate description explicitly returns to automatic generation. Existing custom descriptions are preserved when you open the updated app. Generation uses verified card fields and costs no API credits. Pricing can be completed in eBay; entering a price in this app is optional. There is no market-price estimation service.

**Remove selected** and **Clear inventory** move card records to persistent Trash. Clearing the entire inventory requires typing CLEAR and rejects an inventory that changed since the confirmation opened. **Restore Trash** restores every removed card, its fields and photo references. Removal never deletes original photos, inventory photo copies, Cloudinary images or recovery CSVs. Previously synced source images remain recorded as imported, so syncing does not immediately bring removed cards back. Trash does not reclaim disk space. Removal waits until processing, folder sync and export are finished; restoration waits for batches.

### Using the laptop at home

Use **Home access** at the top of the main PC app. This is opt-in: the ordinary app still listens only on localhost until you enable sharing. The laptop uses the same running backend, inventory database, photo copies and API connections as the desktop. Only the main PC needs access to `Z:\Match Day Cards\eBay`; photo previews are sent to the laptop by the host. Both PCs see saved changes through polling. Keep the main PC awake with the app open.

1. On the main PC, open **Home access**. Check its detected private IPv4 address, choose a separate password of at least 12 characters, and click **Enable home access**.
2. Run `setup-home-network.cmd` on the main PC and approve the Windows administrator prompt. It creates an inbound rule for the app's `pythonw.exe`, TCP 8766, Private profiles and LocalSubnet clients only, with edge traversal blocked. Your trusted home Ethernet/Wi-Fi connection must be marked **Private** in Windows Settings; the script does not change that trust setting. Do not forward this port on your router.
3. In Home access, choose **Download laptop setup**. Copy the ZIP through your shared folder or OneDrive, extract it on the laptop, and run **Setup laptop.cmd**. Compare the displayed SHA-256 certificate fingerprint with the main PC's Home access screen before typing TRUST. This explicitly trusts this host certificate for your Windows user and creates **eBay Draft Lister - Home** on the laptop Desktop. No administrator rights, Python install or API keys are needed on the laptop. Microsoft Edge is required.
4. Open the new laptop shortcut and sign in using the home-access password. It opens a dedicated Edge app window. Use the regular inventory workflow, including reviewing, identifying, uploading and exporting. Exports download to the laptop while the main PC moves originals into Listed and keeps its recovery CSV.

The host serves HTTPS on its selected private IPv4 address, port 8766. Login is required before inventory, photos, CSVs or app assets are accessible. Sessions use Secure, HttpOnly, SameSite=Strict cookies, expire after 12 hours, and are revoked when sharing stops, credentials change or the host app restarts. Login attempts are rate-limited. Foreign hosts/origins and non-private client addresses are rejected. Connection/API settings and sharing controls are available only on the main PC. The TLS private key is encrypted and its unlocking password is protected by Windows DPAPI; the login password is stored as a salted scrypt hash. The laptop ZIP contains only the public certificate and setup instructions, never passwords or API credentials.

The laptop is another window into the same data, not another database. Listing saves include a revision check: if another screen changed the card, the app rejects the stale save and keeps your unsaved text visible. Copy any edits you want to keep before reopening that card. This prevents silent overwrites; it does not merge edits automatically. Batch operations deliberately replace fields as described in the UI, so coordinate identification/review between screens.

**Turn off home access** closes the shared listener and revokes sessions. The narrow firewall rule can remain for future use, or be removed by an administrator with `Remove-NetFirewallRule -Name eBayDraftLister-Home-HTTPS`. The certificate can be removed later from the laptop's Current User Trusted Root store. If the main PC's address changes or the certificate expires after one year, re-enable access with the current address and download/install a fresh laptop kit. Existing local inventory is unaffected when sharing cannot start. The laptop connection indicator checks the main PC every ten seconds.

The two-computer workflow was verified using two browser screens and isolated generated photos on this PC, including real HTTPS certificate validation, login, shared changes, conflicting edits, photo renaming and export. A physical connection from your upstairs laptop and its Windows firewall/Wi-Fi path still need a first-use check. OneDrive may carry the setup ZIP or shortcut; do not put the live SQLite database there or run a second app server against it. No public internet hosting, router port forwarding, remote Windows service or unattended startup is configured.

### Source photo naming and Listed

Successful identification renames synced originals in their existing source directory to `Player_Year_Set_uniqueID_front.ext` and `Player_Year_Set_uniqueID_back.ext`. The card suffix prevents duplicate-player collisions. Original bytes and file types are preserved; inventory copies and hosted photo URLs remain valid. The source mapping is updated so repeat sync does not reimport renamed photos. A journal reserves the new name before the move and recovers interrupted renames. Changed originals, ambiguous paths, unavailable drives and occupied names are reported without overwriting files or discarding extracted fields.

For cards identified before this update, use **Select visible → Rename selected photos**, or open a card and use **Update source photo names**. This uses saved fields without another AI call. Correct and save a misidentified player before updating names. Picker-only imports need a folder sync to establish a verified source location first.

New CSV exports save the recovery CSV before moving the selected originals into the source folder's **Listed** directory. Already completed historical archives in **Done** remain in place, and existing recovery journals remain valid; those files are not moved again automatically. Listed means the CSV was produced, not that eBay accepted or published it. Review and upload the CSV in Seller Hub as usual.

## Storage SKUs and the inventory workbook

Open **Storage & SKUs** beside the review controls. Connect the existing tracker workbook and choose a starting divider. This installation is configured for `Z:\Match Day Cards\Inventory\Matchdaycards-Inventory-Tracker.xlsx`, starting at `B01-R3-D04`, as requested. The first batch is assigned `B01-R3-D04-001` through `B01-R3-D04-025`; the next batch starts at `B01-R1-D05-001` after you confirm that divider is physically installed. Row 1 fills through Divider 06 before adding Row 2 Divider 05. It does not fill the unused slot in the preceding divider unless you deliberately change the starting divider.

When tracker integration is enabled, CSV export reserves permanent storage SKUs, writes those SKUs into eBay's Custom label column, saves its recovery CSV, and updates the tracker before moving originals into Listed. A missing, locked, changed, unsupported or full tracker blocks the export and leaves originals in place. A recovery CSV may already exist after a failed tracker save; retry through the app after resolving the error. Stable card-to-SKU assignments prevent a retry from allocating different numbers or adding duplicate tracker rows. They remain reserved when cards are shipped, removed or moved to Trash.

Box 01 has three rows with room for six dividers per row. Four dividers are currently installed in each row: 12 dividers hold 300 raw cards, expanding to 450 with all 18 installed. Existing SKUs stay unchanged. In **Storage & SKUs**, physically add the displayed next divider, check **I have physically added this divider**, and click **Enable**. Planned sections are not automatically available for allocation; the app stops when confirmed installed capacity is full. Row 4 is not part of Box 01. The earlier unused slot remains skipped for this batch.

The workbook's confirmed installed Storage sections and their 25-card capacities determine allocation. PSA slabs use the separately configured graded section; raw divider allocation remains separate. Existing tracker SKUs are never reused, even when Shipped. No new boxes or unprepared worksheet rows are fabricated; the app stops when prepared capacity or blank inventory rows are exhausted. New records receive To file, Draft and Needs update for eBay SKU verification. Actual eBay item numbers, sold dates and unknown prices stay blank. Existing Active/Sold/Shipped statuses, filing decisions, item numbers, notes and prices are preserved. Draft titles may be refreshed from their matching app card.

A backup is saved in `data/tracker-backups` before each workbook change. The app stages and reopens the updated XLSX, verifies unchanged cells/layout and SKU ownership, and replaces the original only after checks pass. Keep the workbook closed in Excel on both PCs during updates. XLSX writing uses openpyxl and does not require an Excel license. Formulas remain formulas, with automatic/full recalculation requested when the workbook is opened. Workbook-level cache values may remain blank until a spreadsheet application recalculates them. Verification included reopening a saved copy and the live workbook read-only in Excel to check Overview totals and divider assigned/to-file counts.

The app and SQLite inventory remain on the host PC; the workbook can stay on Z:. The laptop accesses the same host integration, and tracker settings can only be changed on the main PC. The app is not a live eBay listing/sales synchronizer. Set Active and actual item numbers after publication, keep sold/shipped updates factual, and mark Filed only after physically labeling and placing the card.

**Already exported cards:** Storage & SKUs can register them without creating another eBay CSV or moving photos. Their earlier CSV and online Custom labels remain unchanged. Download **SKU / filing map** to match each old label to its new storage SKU, then edit existing drafts/listings in eBay. New exports automatically contain the correct storage SKU. A registration mapping can also be kept at `data/exports/Storage_SKU_Map.csv`.

An internal Draft Lister reference is kept in each added row's Notes, so sorting the complete Inventory table does not break the card match. Keep that reference and the assigned SKU intact. The app does not label a CSV as an accepted or active eBay listing, and it does not automatically renumber physical cards.

## Development and checks

```powershell
.venv\Scripts\python.exe -m pytest -q
cd frontend
npm install
npm run build
cd ..
.venv\Scripts\python.exe launcher.py
```

The tests use temporary SQLite databases and mocked external providers; they do not spend API credit or upload photos. Live OpenAI/Claude/Cloudinary calls and real Seller Hub acceptance require separate testing with your accounts and a representative card batch. The OpenAI implementation follows the official structured-output Responses API guide: https://developers.openai.com/api/docs/guides/structured-outputs.

`requirements-lock.txt` records the exact tested Python dependencies (Windows/Python 3.12); `requirements.txt` records supported direct dependency ranges. `frontend/pnpm-lock.yaml` records the tested UI dependency resolution; developers using pnpm can run `pnpm install --frozen-lockfile` and `pnpm run build`. The Windows setup uses npm for accessibility and resolves the ranges in `package.json`.

The original `ebay_draft_lister.py` remains unchanged as a legacy reference; it still requires Anthropic if run independently. V2 never imports the legacy script; it uses its own structured extraction adapters for OpenAI and Claude. Pure title/CSV definitions were copied into `backend/compat.py`, with a regression test comparing template constants. Legacy rename/list/repair CLI workflows remain available in the original file, but are not integrated into v2. In v2, re-uploading JPEGs and exporting again can rebuild a draft; existing eBay drafts must be managed manually.

## Next steps beyond this foundation

Signed standalone Windows installer; configurable shop description templates; better searchable inventory and audit history; legacy sidecar import; automated pairing suggestions; dependency update/CI automation; real-account integration checks. There is no automatic pricing or sold-comps service planned into this foundation.

Review list cleanup: focused review uses compact rows with single-line player/set labels and full-text hover titles. Identification and pairing warnings are retained under a collapsed Review notes count; processing errors and photo rename/archive failures remain visible in their existing sections. Expand notes to inspect uncertain card details before approving.


### Print runs and insert names in titles

Generated titles reserve space for a known print run (such as /250) and the named Insert / subset before shortening a long set name. Player identity is retained when practical, and the limit remains 80 characters. Generic Common/Base/Regular/Standard labels are not advertised as parallel names. They do not establish collector rarity. Insert / subset is separate from Set and Parallel; enter a confirmed insert such as Merlin's Gamers there. The insert also appears in the generated description. No rare, SSP, case-hit or price claims are created from that field.

Generated titles update as you edit card details. Existing titles matching the old generator can be rebuilt automatically when opened or saved; this clears review if the text changes. Custom title edits switch to manual mode and remain protected. Use Rebuild title to deliberately regenerate a custom/stale title without an AI call. Export is blocked if a known print run is missing from the saved title. Existing listings remain compatible with the new optional insert field, which starts empty; enter known corrections manually or deliberately re-identify. Re-identification is a paid API call and can replace fields. The vision instructions ask both providers to inspect named inserts separately, flag uncertain identity, and avoid equating game rarity labels with collector rarity. Vision extraction still requires human review and does not perform a live checklist lookup.

Successful completed batch banners are hidden automatically in both inventory views; active, interrupted, cancelled or failed batches remain available. The title and Rebuild title action are pinned at the top of the review-fields panel so the action remains visible while scrolling.

Blank prices no longer block draft export. They produce an empty Price cell, preserving the CSV column layout and any explicit prices on other cards. Review, title/print-run and uploaded-photo checks still apply. Set final prices in Seller Hub before publishing.

When selected cards block export, the app now lists their names and exact outstanding checks beside the export controls. Review opens a blocked card directly. Keep only ready cards selected excludes unfinished selections without exporting or removing them.


## Current work and saved batches

The default **Current work** workspace shows unfinished cards. Exported cards stay saved and no longer clutter the next batch. Import or sync the next photos without clearing inventory. **All saved inventory** shows both finished and unfinished cards.

Open **Batch history** above the review controls to choose a past export by date and card count, browse its cards and photos, see storage SKUs, or download the original CSV. Each successful export creates a persistent, read-only snapshot, independent of later inventory edits or recoverable Trash removal. Downloading a past CSV does not create new drafts; importing that CSV into eBay again can create duplicates.

Older exports are recovered once from saved inventory/Trash export references. Their recovered details reflect those available at migration time rather than a guaranteed original snapshot. Missing CSV files are identified explicitly. Keep the app data folder, including SQLite, photos, and exports, together in backups. This history records CSV exports, not publication, sales, or current eBay draft status.


## Sync and identify in one step

Take front/back photos, finish copying them to the configured NAS photo folder, then open **Add photos & tools** and click **Sync & identify new cards**. **Automatically identify new cards after sync** is enabled by default; turn it off to import without AI processing. This sends newly imported card photos to the selected OpenAI or Claude connection and uses API credits. Identification runs in the existing cancellable background queue and generates listing titles/descriptions; photo pairing and extracted details still require review.

A repeat sync skips unchanged imported photos and does not re-identify existing cards. Newly added photos are handled on the next click; the folder is not watched continuously. If the AI connection is missing or identification fails, imported photos stay saved. Fix the connection and use **Identify new cards** to retry. Uploading listing photos and exporting the CSV remain separate steps.


## Inventory & storage

Use the **Inventory & storage** button at the top of the app to browse every existing workbook record, including cards entered before the app. Search player/title, SKU, box, row, divider, or eBay item number. Select a card to see its readable storage location. Photos are available when the workbook SKU maps to an app card; older workbook-only cards may have no photos.

Listing status, filing status, eBay item number, listed price, actual sold date, and eBay SKU verification can be edited. For a real sale, select **Sold - to ship**, enter the actual sold date, and save. Change to **Shipped** after dispatch. **Filed** means the card has actually been placed in its assigned location. These manual updates save directly to the workbook, preserve notes/formulas/layout, and create backups. Sold/shipped SKUs stay reserved. A stale workbook revision blocks saving until refreshed, preventing another PC's updates from being overwritten. Close Excel on both PCs during saves.

The listed-price field retains the workbook's existing meaning; it is not a net-proceeds or sale-price ledger. The app does not automatically import eBay orders or modify online listings when you change stock status. Use **Refresh tracker** after outside Excel changes. Unsaved stock edits must be saved or discarded before changing app sections.

## PSA graded cards

Identification now reads professional slab labels separately from card details. PSA company, label grade, and certification number are editable in the review screen. Unreadable values remain empty and require manual review; a protective case alone does not establish professional grading. Re-identify an existing card or enable **Professionally graded / PSA slab** and enter verified label values. No real cards are reprocessed automatically by this software update.

Titles reserve the PSA grade within the 80-character limit, and descriptions include the grade/certification number. PSA exports use condition 2750 and append the Professional Grader, Grade, and Certification Number descriptor columns. All CSVs retain the original 11 columns first, followed by item specifics and saved policy fields; graded exports also append PSA descriptor columns. Leading zeros in certification strings are preserved in app data and CSV text. Other grading companies and qualifiers need manual handling; the app does not authenticate slabs or verify certificates online. Complete grade/certification values and a reviewed title are required before graded export.

Under **Storage & SKUs**, choose an existing physical graded section (such as G01) before exporting slabs. It continues after the highest recorded/reserved graded slot, rather than using raw-card divider slots or reusing gaps. Existing assignments are never silently converted between raw and graded locations. If numbering exceeds 999, configure another physical graded section; this numbering limit is not a claim about slab storage capacity.

Descriptor IDs follow [eBay's trading-card condition documentation](https://developer.ebay.com/api-docs/user-guides/static/mip-user-guide/mip-enum-condition-descriptor-ids-for-trading-cards.html). Sample CSV serialization and descriptor values are tested locally; a real graded CSV has not been uploaded to Seller Hub as part of this change. Review the imported eBay draft before publication.


The app opens to the full Draft lister dashboard with source-folder sync controls visible. Use **Focused card review** (or the Review workflow step) for the compact photo-and-fields workspace, then **Back to dashboard** to return.


## Guided next step

The dashboard and focused review show a sticky **Your next step** panel. It directs you through sync/identification, review, **Upload reviewed photos**, storage setup, and **Export eBay CSV**. The full sequence is available under **See all workflow steps** rather than competing with the main action. Photo upload hosts images on Cloudinary for eBay; it does not publish a listing.

Export now performs a read-only preflight before writing CSVs, reserving storage SKUs, or moving originals. If card details/photos are ready but physical storage is full, the guide explains this and opens **Storage & SKUs**. Add the displayed divider physically, check its confirmation, and click **Enable**. Existing slots are not silently reused. Graded cards still require separately configured slab storage. After resolving storage, use the export action again. **Photos & details ready** is a card-readiness count, not a promise that storage has capacity.


## Automatic item specifics and policy defaults

New CSV exports append item-specific columns for sport, player, season, manufacturer, parallel, features, set, team, league, autograph status, card number, type, year manufactured, and verified country of origin. Identification can extract those details; existing records can recover an explicit season such as 2024-25, a visible Topps/Panini brand, and unambiguous soccer/league wording from their set/title. A calendar year alone is not assumed to establish a season. Unknown manufacturing country stays blank. Review or override details in **eBay item specifics & condition** on each card.

**Settings & connections → eBay export defaults** stores exact shipping/payment/return policy names, item location, and a default raw-card condition. This installation uses the user-selected **Cards Under $20 - Standard Envelope**, **Standard Payments - Immediate Payment Required**, and **Near Mint or Better** for ungraded cards. A per-card raw condition overrides the default; PSA slabs keep Graded and their label grade, without an ungraded descriptor. Policy defaults affect new exports, not previously downloaded CSVs or online drafts. Review policy eligibility in eBay, particularly for higher-value cards and slabs. Packaging measurements are not invented.

Raw card condition exports through the condition descriptor field, while policy names reference existing eBay business policies. Return policy and item location are available as optional settings; unknown fields remain empty. The expanded CSV keeps original columns in their original order, appending additional data. Tests verify serialization, safe text, persistence, blank optional pricing, and PSA compatibility; real Seller Hub import of this expanded template still needs verification on the next batch before publication.
