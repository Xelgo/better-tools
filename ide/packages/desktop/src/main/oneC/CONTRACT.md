# 1C workspace

The reader owns the per-module platform method registry. Editor diagnostics, MCP checks and form
handler creation share its name checks. Only an explicit database command runs Designer /CheckModules.

The optional Rust reader extension performs read-only, bounded scans, SHA-256 and comparison.
The Python reader owns path policy, workspace storage, cancellation and merge permissions.
The navigator worker owns the incremental search index, including its optional Wasm instance.
Only the current revision may update the tree or complete a hint request. Load executables
from the IDE distribution or an explicitly installed development build, never from a 1C project.

The reader records outputPath only for published external builds. The workspace main
frame may request one-c:reveal-build with a journal event ID. Electron asks that
window's reader for the verified output and reveals it without opening the file.
Renderer-supplied paths and ordinary log text are never used for navigation.

The workspace may open temporary, named about:blank panel windows. The original renderer owns
the panel nodes, editor, debugger and layout. Electron owns window activation, always-on-top
and display bounds. Only the workspace main frame can control its own panels. Child navigation
and further windows are blocked. Closing a panel window returns its content to the dock.
On macOS and Linux the address fragment gives the Rust shell a fresh window id and the size.
The shell and page use this id for opening, titles, menu keys and closing. Electron reads the
panel name from the window name. On macOS the menu of the application does
not get the keys of a panel window, so its page hands Cmd+A, C, X, V, H, M and Q to the shell through
menuKey(id, letter); the shell runs that item of its menu while the window of this panel still has the
keyboard. A copy or a cut of nothing is stopped by the page: it would wipe the clipboard.

workspace_mcp owns the profile's loopback port assignments keyed by canonical workspace root.
Its persistent_connections table is the legacy workspace value of base.keepConnection. The reader copies it
once to the default application of the main configuration and sets connectionMigrated in the registry.
Starter and CLI request settings through the same Python entry point. The reader binds the
saved port before opening the workspace. Explicit test ports remain transient. Generated
stdio client configs pin requests to the workspace key, including after a port is reassigned.
No project is needed to obtain the config or list projects. A process lock on the workspace
key prevents launching a second managed reader if settings change while the first is running.
On each connection to /api/module-events the reader sends a named mcp event with the
stdio adapter's local URL, or an empty value when disabled. The footer drops the URL
on stream failure. Only an enabled reader registers the window for module events.

The reader owns at most one persistent 1C connection, scoped to the primary configuration's
default application and used by its update flow. The Designer and standalone server agents
listen only on loopback with pinned workspace-owned host keys.
WorkspaceConnection owns the persistent session. platform_execution selects a Designer or ibsrv agent
for an existing matching session and a batch Designer or ibcmd executor otherwise. The selected executor
owns the upload format, command transport and client/debug endpoints. Only ibsrv can supply an HTTP
client endpoint and a built-in debugger. Losing an admitted agent must fail the operation.
Batch ibcmd needs exclusive file access even for generation reads. While the IDE owns a live
debug client for that file database, batch Designer performs read-only preflight. Only a nonempty
write plan stops that client. Import and apply stay with the original executor.
The reader starts both transport and platform processes in its lifetime job. A generation
belongs to the current session and can replace another read only while a configuration lock
is established. Closing, replacing or losing the session discards its generation cache.

panelDock owns the working layout and named snapshots for each perspective.
The four edges hold trees of splits and tab groups. Auto-hidden panels keep their
slot, while a temporary flyout belongs only to the renderer. The reader validates
each tree and persists the complete layout.json through the existing writer.
Development reads legacy layout.json. Only debug session transitions switch perspectives automatically.
Only the 1C worker opts into larger status and numstat responses for large XML dumps. Keep the initial untracked scan bounded.
The pushInfo read returns the current HEAD, branch and available push destinations without credentials.
The HEAD dialog uses pushBranch with explicit confirmation, a checked destination and the expected
HEAD. It may add a remote, but never commits, stages files or force-pushes. Before the first commit
remoteAdd can save the configuration separately.
For network targets pushBranch probes the effective push URL with Git. A missing target can
return a creation offer without modifying the remote. The same operation with a matching offer
rechecks the destination, then uses native push-to-create or the github.com API via authenticated
gh. Visibility defaults to private for GitHub. Keep API credentials outside the renderer.

The Git index panel owns the active selection, range anchor and tree expansion. A batch of paths
is scoped to one project and validated before a single literal, NUL-delimited Git index command.
Refresh both sections after each write. Unstaging preserves working files, including before HEAD exists.

POST /api/git resolves the project ID in Workspace. Read-only filePair returns
two scoped texts (BSL or XML, including MDO) for the selected file and source. moduleHead returns the
committed text for the structure filter. Only the editor owns unsaved changes.
The current preview request and active module own their respective results.
For the unified patch, filePair and the single-file history pair accept
asPatch and return Git output in text. The object views render the same XML
pair as the text panes in an isolated read-only frame. The file view shows
the current side first, while history follows its selected revision order.
No temporary checkout or editable document is used.
A local Rust worker accepts a fixed set of Git operations.
Only the connection wizard accepts a destination
root and a relative project folder. New repositories may supply origin, validated before copying and configured locally before publication. Existing repositories retain their remotes. The reader checks both and resolves the source
from the registry. POST /api/git connect holds Workspace.writer until publication
and registry update. A move requires confirmation of the exact source folder. Verify all files, retire the old path, restore it on registry failure and remove only verified entries after saving. Progress and cancellation use the live request ID outside
the writer lock. All subsequent Git commands derive their cwd from the registry.

Electron открывает одно системное окно выбора пути за раз для текущего окна IDE.
oneCChooseFolder(path) и oneCChooseFile(mode, path) задают начальное значение, возвращают
путь или пустую строку. Режимы processor, restore, cf, cfe, backup определяют фильтры.
Только исходное поле открытого диалога принимает ответ. В браузере остаётся POST /api/browse.
Папки выбирают мастер проектов и импорта, свойства приложения, экспорт XML, сравнение,
клонирование, подключение и отправка Git. Файлы по пути выбирают подключение внешнего
объекта, загрузка и выгрузка DT, сохранение CF и CFE. Экспорт настроек использует общий
выбор места для JSON. Для импорта настроек, BSL Analyzer, картинок и вариантов, макетов
при создании и редактировании, патчей Git нужен File из системного окна Chromium.
Экспорт картинки, макета, патча, XSD и журнала использует download.

Аргумент запуска или open-file → desktop_file.py → корень рабочей области и файл проекта
→ блокировка по корню → первое окно или second-instance → готовность навигатора
→ открытие существующего узла. Владелец очереди до готовности страницы — главный процесс.
Фокус получает окно рабочей области, включая случай с откреплённой панелью.
Для файла другой области из Finder запускается та же IDE с путём к файлу.
На macOS файл из Finder открывается и при закрытой IDE: до вопроса о папке окно до 3 секунд
ждёт ответ системы.
Запрос не меняет реестр проектов, не повторяется при перезагрузке страницы.
For a picked or pasted infobase folder, POST /api/workspace with op fileBase checks the
absolute path for 1Cv8.1CD and returns a file connection without changing the launcher
or workspace. The assistant passes it to listExtensions and databaseImport as usual.

panelList in showPanel.js is the only list of panels. The page sends the quick panels with
oneCPanelsMenu.update([{ id, title, reason, icon }]). A non-empty reason disables the item.
The optional icon is a PNG data URL, rendered and decoded just like debug menu icons. The window
menu returns the panel ID or "others" through onCommand. The page opens the panel with its existing
command and ignores the menu while a dialog is open. Without the preload it shows its own menu.

The bar of buttons and its list belong to toolbar.js. A native menu cannot start a drag, so the window menu has one
item and oneCToolbar.onOpen(handler) asks the page to open its own list. The page ignores it while a dialog is open.
POST /api/toolbar takes { toolbar: { perspective: [command or "|"] } } and changes only these perspectives in
toolbar.json, null returns the default set. The import adds replace: true and replaces all the sets. flushTabs()
also waits for the last change of the bar.
The reader checks the form of the names, not their meaning: names of a newer version stay in the file. It puts the
stored sets into data-toolbar of the page. A damaged file means the default sets. ideSettings.run(id) is the only way
to run a command for its key and its button.
POST /api/server-calls takes { serverCalls: { off?: true, light?, dark? } }, the color of the calls to the server. It is kept
in serverCalls.json and comes back as data-server-calls of the page: older versions refuse unknown keys of ide-settings.json.

The reader validates GET/POST /api/ide-settings snapshots next to the layout. The renderer
owns command bindings, profile editing and any continuation of a debug request.
The preload exposes oneCDebugMenu.look({ keys, icons }) next to update(). The page sends the
current combinations and PNG data URLs of the icons by command. The native menu only shows
them and never registers accelerators, so the page stays the single keyboard handler. macOS
passes a key to the menu only when the page has not handled it. A click handler of the menu
always sends the command: Enter in an open menu also reports triggeredByAccelerator.
The main process looks up only its own commands and drops values that are not short strings.
The preload exposes oneCTheme(theme) in the application of the IDE. The page sends system, light or dark, the main
process passes it to nativeTheme and repaints the window background. Before the window opens it reads the saved
theme from .BetterTools itself. The reader writes the same choice into data-theme of the page.
The preload exposes oneCSaveSettings(name, text). Electron owns the save dialog and the write.
It returns canceled, error or an empty object.
The Rust window on Linux and macOS exposes oneCReadClipboard(mime). WebKitGTK shows the page
only text/plain, so the shell reads the GTK CLIPBOARD selection itself; macOS reads the general
NSPasteboard. Both return the text of that target or null when the owner has none. Only the three
targets of the web copies are accepted: form items, members and objects. Another target is refused
as unknown-type, a text over 32 MB as too-large, a text that is not UTF-8 as not-text, and nothing
reaches the page.
clipboardData.js reads through it where it exists, shows its own translated text for that
refusal and keeps navigator.clipboard in Electron and the browser. A read never opens a
dialog: it waits for its own answer while another request is pending.
The Rust window on Linux and macOS exposes oneCWriteClipboard(mime, text, data). WebKit forgets
the gesture of the user after the answer of the server, and WebKitGTK may refuse a write that
comes after it as well, so a copy of the page is written by the shell on both systems. The shell
checks the three targets, both texts and the 32 MB limit before anything is written. On macOS it
clears the general NSPasteboard and writes the plain text as public.utf8-plain-text and the data under
the type of the copy (com.bettertools.form-items, .members or .objects) as one copy. On Linux the
shell owns the GTK CLIPBOARD selection and serves the same two kinds: the mime of the copy under
its own name and the plain text under the text targets of GTK. The page hears of it only after
the clipboard is owned; a refusal is named unknown-type, too-large, not-text or not-written
and clipboardData.js shows its own translated text for it. The macOS pasteboard is the general
one, so a copy made in one window of the IDE pastes in another; the Linux selection is served by
the window that made it, so that copy goes away with the window. A copy is one request of up to
80 MB: every other request of the page stays under 512 KB. A paste that starts while a copy is in
progress waits for it and shows its refusal, so the previous clipboard is never pasted instead.
General settings files are read and checked by the renderer, see exported() and imported().
The BSL settings dialog exports better-tools-bsl.json through the same file picker. The reader
validates imports and writes profile and project preferences via /api/bsl-settings. It builds
the analyzer configuration in workspace storage and invalidates only affected language servers.
Profiles accept optional typed parameters and severity maps keyed by rule. The reader
owns their schema, validates imports, merges native settings and applies severity to results.
The editor formats the selection or the whole writable module in one undo step. Only
paired insertion bodies are editable by the formatter inside ChangeAndValidate methods.
Tree commands are scoped to the focused navigator. Their shortcuts may overlap editor-only
commands, but never global commands. Menu hints and keyboard dispatch share one command
list. The reader validates named keys and the same conflict rules within each workspace.
Minus and plus are stored as KeyboardEvent.code (Minus, Equal, NumpadSubtract, NumpadAdd), the
native menu gets their Electron names. ArrowLeft and ArrowRight are allowed only with Alt. Older
versions reject a file with these keys, so the renderer does not write them while they are the
defaults. The default keys of codeBack and codeForward depend on the system.
The reader resolves tree-property requests against registered owners. /api/save validates
the owner and resource revision before publishing characteristics, indexes or a help page.
Tree duplication uses /api/create for files and /api/preview for embedded members.
Search-only reports cannot authorize removal.
After a successful debug start or attach the reader records lastLaunched separately from
the settings selection. F5 and the launch dialog use that profile, falling back to selected
when there is no launch history. Deleting a profile remaps or clears the history index.
A read-only debugCheck runs in the existing update queue. Only a matching chain, application
and revision may proceed. A successful update explicitly reports synchronized=true.
Debug client selection is a closed enum. Profiles cannot specify executables or passwords.

Platform owns one HTTP debugger per workspace. The local editor sends launch options with
the application command and uses authenticated same-origin POST /api/debug for snapshots,
settings, execution and frame evaluation. The session and stop IDs fence commands.
RunToCursor takes a module path and base line at the current stop. DebugSession alone owns
the temporary breakpoint. A repeated stack or a return to another target of the same
seanceNo keeps it. A new stop, the last target's exit, manual detachment of the original
target, disconnect or loss of contact cancels it. The panel, bulk removal or disabling of
points and a base update can also cancel it via cancelCursor.
The editor and MCP share only permanent points, including bulk changes made in the editor.
The reader sends a private pipe notification when an attached target first pauses or the error window
of 1C asks to open the module. The place of that error is in one snapshot only. The reader resolves
the module by UUID and module slot within the configuration or its linked extension. If the dump
index misses, the reader checks the source descriptors for that module slot within the same project.
The desktop error notification requests a snapshot immediately. After the editor opens the module
and positions the cursor, the renderer asks its own window to raise, using the pending error
notification once. If Electron cannot apply the topmost flag on Windows, the helper acknowledges
the change before the window starts its raise interval. After the raise request completes, the
editor flashes the destination line three times in yellow, or shows it briefly with reduced motion
enabled. A new pause raises a background workspace window directly from the reader using
the same temporary topmost interval. An already focused window keeps its stacking order. Browsers receive the
debug snapshots without a window activation request.
The sandboxed workspace preload sends only command availability and recording state to
the window menu. Menu clicks return command IDs to the same editor. Panel placement
belongs to panelDock. Only the current session's own live client process can be
terminated by the terminate operation. Disconnect and workspace close leave that client running.
The reader registers a local dbgs as a supervised service before attaching. One session owns
that service until disconnect, termination, client exit or workspace close. Cleanup waits for
its exit even on failed startup. Explicit server addresses never transfer process ownership.
Debug expressions and evaluated values stay in memory. RunToCursor is only available in the IDE.
The watch entry, watch dialog and breakpoint condition dialog use independent in-memory
models without syncing drafts to the language server. Watches follow the selected frame.
Conditions use the breakpoint location and can inspect the selected frame in the same
module. Only applying a condition updates the debugger's breakpoint list. Context inspection accepts an
identifier, property names and literal indexes only and returns properties and the receiver type when available.
The editor requests context properties or collection pages with the same session, stop and
frame as evaluation. It discards responses from earlier frames or selections. Value assignment
uses the 1C debug server's modifyValue operation on the selected expression or property path.
Each value dialog owns its selection and page position. Descendants extend the same
expression path with indexes and property names. A frame change invalidates the stack.
The optional workspace density preference controls IDE spacing independently of the code editor.

MCP list_projects returns configuration labels and safe application summaries. update_database
requires projectName and confirm=true. Workspace resolves a unique binding and admits the same
automatic update used by the desktop. Platform owns the current operation ID, progress and comparison.
get_database_update reads the current operation and pages review rows. get_database_difference reads
the two sides of a row using the review token. resolve_database_update consumes a matching decision
once (cancel, project or update). Writes require explicit selection and confirmation. A new operation for the same application
invalidates the previous operation ID. Neither polling nor a repeated start accepts a review.
On a session question, report the block and allow cancellation without terminating other sessions.

Workspace owns a background source guard for registered roots. A private file watcher reports relative
paths, never commands. The reader coalesces changes and maintains local hashes independently of
confirmed database snapshots. GET /api/source-changes?after=N returns a bounded sequence of scoped
changes and a reset signal for missed history. The renderer applies updates only to the same project
and document revision, retaining unsaved drafts and manual refresh. Loss of the watcher requires
reconciliation. Closing the workspace stops the watcher and background scans.
On Windows the watcher excludes last-access notifications at subscription time. SourceGuard
coalesces queued work per project until a snapshot marker or the start of processing. A pending
full reconciliation covers earlier paths in that batch. Changes during a scan belong to later work.

workspace_mcp stores hashThreads (1–32, default 16) per workspace root in the profile.
Starter and CLI use create/settings --hash-threads. On first use, prefer the first valid non-default
configuration value, then an extension value. Workspace snapshots the limit at launch for SourceGuard
and Update, including imports. Project and databaseImport requests cannot override it. Only the coordinator reports
progress. A disposable profile cache keyed by the local root can reuse SHA-256 on Windows, Linux and macOS for
unchanged single-link files. Cache publication never advances the confirmed database snapshot.
Full updates, lock checkpoints and uncertain file identities require fresh reads.

For listExtensions, databaseImport and bind, Workspace accepts a write-only base.password
or base.passwordFrom (an existing application ID for the same kind, file path or
server and ref, and 1C login). Windows authentication discards both fields.
The workspace projection exposes only hasPassword for a stored password. The reader
advertises windowsAuthSupported. Linux uses Secret Service for a per-user key,
AES-GCM bound to the connection for the stored password, and an anonymous in-memory
file descriptor for /@. The reader resolves tool names and version directories
from the host installation, independently of workspace or renderer input.
On Windows the registry holds a user-scoped
DPAPI blob bound to the connection. The ibcmd runner sends a single UTF-8 line on stdin.
For 1cv8 and 1cv8c, the reader passes /@ with an EFS-encrypted temporary command
file containing /N, /WA- and /P. Failure to encrypt prevents launch with credentials.
The file is removed at process exit or after 30 seconds, whichever happens first.
The reader drains both pipes concurrently, aborting on unexpected interactive prompts.
The Designer option base.windowsAuth requests /WA+ without explicit credentials.
Changing the connection invalidates pending extension results in the assistant.

POST /api/local-platform accepts a loopback server address with an optional cluster
port. The response contains version, an exact build or an empty string. This lookup
does not receive login data. The binding form discards stale replies and preserves
saved versions, explicit four-part versions and manual selection.

ScheduledJob uses the owner document and save endpoints. The reader resolves Ext/Schedule.xml from the registered descriptor and supplies its own revision and structured schedule. The modal edits a copy. Confirmation updates the object draft, cancellation discards the copy. Save validates support, values and both revisions and rolls back the schedule on descriptor failure. A property-only save leaves the schedule untouched.

For FilterCriterion the reader resolves the project from path in POST /api/criterion-fields, checks the descriptor revision and returns eligible attribute references for the supplied type selection. The picker owns tentative checks until acceptance. The tab owns structure.types and structure.criterionContent through preview, undo and save. Only the current document can accept a response. The reader checks support and validates membership against saved object descriptors before publishing the criterion.

EventSubscription documents expose source kinds and event signatures from the module registry. The read-only subscription-modules query uses the resolved project and returns writable server CommonModules registered in Configuration.xml. Passing a common module descriptor path restricts the same check to that module on confirmation. The renderer edits the subscription and BSL in their existing drafts. Each save retains its own permission and revision checks.

TemplateType selects the fixed companion path and editor for CommonTemplate and Template. The local reader validates the descriptor, permission and resource revision at save. Monaco owns text and HTML drafts. The file dialog holds a selected file until confirmation. Create and save accept a template upload as an octet stream with a single JSON metadata line followed by the original bytes. The template-file endpoint returns only a matching resource at the requested revision. The client never chooses a destination on the server.

CommonPicture uses the owner document and save endpoints. The renderer owns the picture draft in the object's undo history. The reader validates the registered owner, support, descriptor revision and separate resource revision before replacing Ext/Picture.xml and its fixed-name image or variant archive. Archive members never become filesystem paths. Reading and downloading an image are side-effect free.

XDTOPackages/<name>/Ext/Package.bin is a managed XML document. The reader resolves only registered packages and local imports. The document endpoint returns the tree and a combined revision of the package and descriptor. Preview validates the draft and can return XSD without writing. Save checks support and both versions, synchronizes Namespace and targetNamespace and rolls back the package if descriptor publication fails. The renderer owns undo and redo and starts the XSD download.

The exchange plan composition tab uses the existing document and save endpoints. The reader resolves ExchangePlans/<name>/Ext/Content.xml through the registered plan, exposes eligible objects and persisted AutoRecord values, and accepts only per-reference changes (Allow, Deny or null for exclusion). Check the owner, support and file revision before publication. Opening a missing composition has no side effects.

The reader keeps workspace settings, pinned tabs and layout in the selected directory's .BetterTools, isolated by a profile-issued ID. The active workspace owns temporary files, logs, caches, builds and backups under .metadata/BetterTools. Child operations inherit the workspace context. Never use an attached source as a scratch directory. The profile index records workspace roots, IDs and registry snapshots for recovery and shared-source checks. Legacy data is copied before publishing an ID. Service files never participate in discovery or document resolution.

Removal is scoped to a workspace project ID at a revision. Only explicit confirmation of the permanent deletion preview permits unlinking the validated files and removing the empty source directories after the registry commit. Never accept client-supplied removal paths or create a recovery copy. Retain the workspace directory and surviving project IDs. Removing an owner leaves dependent projects unbound.

The reader admits creation and database exports through the workspace writer. The platform uses fixed commands and installed versions only. Wizard previews never register projects. New sources use new directories, while names, versions and optional bindings belong to the workspace registry.

POST /api/workspace with databaseImport creates new projects only. importConfiguration defaults to true and requires label when selected. extensions contains only checked name/label pairs. A new configuration owns all selected extensions and binds the database unless bind is false. base.useStandalone selects the tool of the import. The optional application object holds useStandalone and keepConnection of the saved binding, without it the binding repeats base. Both tools report the same generation, so the snapshot of the import serves either binding. For extensions alone, require a nonempty selection. Workspace leaves owner empty when no configuration exists, infers a sole configuration and requires a valid configuration ID in owner when several exist. Reject unrelated owner IDs and do not create or replace application connections for this mode. Reject replacement IDs, missing selections and conflicting project labels (trimmed, case-insensitive) before starting Platform. Platform serializes the export with other commands and builds. The worker prepares a private registry copy outside the workspace lock. Only the workspace writer can publish it at the admitted revision. Progress reports workspaceRevision after publication. The renderer refreshes older workspace views from GET /api/workspace without replaying the import.

The application menu uses databaseExport on POST /api/workspace. It accepts the saved application id,
optional one-time engine, revision and targets containing name and absolute path. An empty name denotes
the main configuration. The reader checks distinct, non-overlapping new or empty directories before
starting Platform. All selected dumps are staged and verified in workspace scratch before publication.
The operation does not register projects, change bindings or synchronization snapshots, or return a
workspaceRevision. Use databaseImport in the project assistant for registration.

listExtensions accepts a saved application id and optional engine in place of the wizard's base.
Workspace admits one lookup under its guard, then waits outside both workspace locks for at most
60 seconds. The wizard passes a requestId and can send cancelExtensionList with the same id.
A cancellation that arrives before its own request is remembered for a short while, so the
late request does not start Platform.
The result contains only extension names. Designer mode runs the selected platform's
`DESIGNER /DumpDBCfgList -AllExtensions` and reads `/Out` from workspace scratch storage.
It uses the same client authentication as other Designer commands. Standalone mode uses
`ibcmd config extension list` with the same authentication as config export. A supplied
username goes in `--user` even for an empty password. A nonempty password goes through stdin.
Neither lookup exports configuration files or falls back to export.
The renderer uses only the latest response for the open export dialog. For run commands import
and importExtension, attach=true requests registration of the exported folder. The optional
owner is a configuration project ID for an attached extension only. Workspace verifies the XML
and publishes the new project once at the admitted revision after a successful Platform command.
Progress carries workspaceRevision as for databaseImport. Omitting attach keeps the file-only export.

Workspace publishes project registrations and update selections in one registry revision.
A new application starts with its configuration and linked extensions. Existing applications
add only newly registered extensions owned by their configuration to updates, preserving
manual exclusions. Registration never starts an update or changes another configuration's selection.

The local reader exposes guarded discovery of a directory or a new Git checkout. Discovery grants no document access. The workspace validates and registers selected Designer descriptors together at one revision. The canonical source path identifies a working copy. The descriptor UUID is metadata and may repeat across copies. Optional configuration links reference stable workspace project IDs and live only in the workspace profile.

The selected directory identifies the workspace profile. A directory without Configuration.xml may have no projects. The reader registers the first attached project as main through the existing project command. The project kind (configuration, extension or external) is independent of address and owner. Extensions and external objects may link to a configuration. External document access is scoped to the registered XML and its same-stem directory. Explicit EPF/ERF import produces a separate source copy. Only registered sources can resolve document addresses.

After a changed external save, the reader resolves the linked configuration's default application. Platform owns the serialized queue, publishes only current Designer builds to the workspace project's bin directory and reports progress separately from save success. The client cannot supply build paths or commands. External objects never participate in database updates.

Panel positions and split sizes belong to the renderer. The reader accepts complete, validated layout snapshots through the same local request guard as pins. The initial root selects the profile file. Attached projects share it. Restoring a layout never opens a document, runs an application or edits project settings.
The layout endpoint accepts version 1 lists of panel IDs and version 2 lists of tab areas per edge. Each area contains ordered tabs, an active member ID and a relative weight. The renderer upgrades legacy layouts on the next committed change.

Workspace owns a bounded event journal in .metadata/BetterTools/logs under the root selected in the launcher, independent of .build, attached sources and the profile. Only the reader assigns IDs, timestamps and sources. Guarded POST /api/events accepts renderer warnings or exceptions. GET /api/events?after=<id> returns later records in ID order and the retention limit. Reads never log themselves. Platform reports command outcomes independently of progress polling. The renderer serializes reads and owns the selection, filters and export of a fixed snapshot. No client-supplied file path enters the reader.

Electron main owns every native BSL Analyzer (Rust) process as a direct child of the workspace window's Electron process. Windows desktop prefers the versioned Rust Node-API module in a dedicated Electron child per project. Otherwise the reader resolves a standalone application. The reader owns the pinned upstream release catalog, installation in the shared application profile and verification before launch. Workspace downloads are staged in workspace storage. A checked copy from a previous workspace installation can populate the profile without network access. Only the private reader pipe supplies the selected binary. Electron fixes the arguments and returns process failures on that channel. Workspace-wide retry invalidates failed sessions only. Both distributions use the same BetterTools LSP adaptations. The blocking analyzer loop never runs in the main or renderer process. The reader owns one LSP session per project. Desktop warms the first editable project at startup and starts others on demand. The progress endpoint exposes separate BSL snapshots for installation and startup, independent of platform chains. The renderer owns manual scan progress. Offline import streams a bounded binary body through the local same-origin BSL endpoint. Its private stdio carries the initial URL followed by channel IDs and start, pid, data or close frames. Electron reports the child PID privately so the reader can track its own help extraction. The reader supplies the absolute help cache directory in the private start frame. Electron forwards it unchanged in BSL_PLATFORM_HELP_CACHE_DIR. Without a workspace path, Electron uses the directory beside its temporary folder. After successful initialization the reader can share a local package of the pinned analyzer or module if both archive digests and the corpus digest match. Extraction, temporary files and fallback storage stay in the workspace. The reader serializes extraction and publication across workspaces per package when file locks are supported and accepts cancellation only for the current startup token. Neither renderer nor project can pass an executable or command arguments. Reader exit and window closure stop all analyzers. Standalone Python owns its children when launched without Electron. File discovery and search work independently of the analyzer.

BSL diagnostics return the availability of a matching quick fix as a boolean. The reader keeps code actions, edits and absolute URIs private. The renderer filters reports by qualified document address and never applies actions from the Problems tree.

For Ext/Predefined.xml the local document API accepts a missing file only under a supported descriptor. Its revision includes the owner. The desktop tab submits structured rows on save. The reader validates hierarchy, identity and support and builds Designer XML from the persisted nodes and the owner's schema. Opening a tab never creates a file.

The reader projects Designer spreadsheet templates by file revision. Desktop sheet drafts use the same local save boundary as metadata, with validated cell and layout changes only. The template descriptor owns support for its entire spreadsheet. Preview and editing do not run template code or call the platform.

The local reader owns Designer support permissions and admits writes and diagnostics. Confirmed rule edits in Ext/ParentConfigurations.bin may change only the user-mode byte of each selected rule. A separate confirmed enableEditing command on the same revision-checked endpoint can transition a locked delivery to Normal/File after the reader builds or verifies the supplier CF via a temporary 1C database. For this transition the reader uses the configuration's local UUID from Configuration.xml, enables editing with support for that root. The optional field objects sets one rule for all other mapped objects: 0 locks them (default), 1 enables editing with support except where the supplier prohibits it. A missing or supplier-prohibited root blocks the transition. Return the resulting modes to refresh open documents and the tree. Preserve UUID mappings, provider rules and default policies. File presence alone does not establish a verified baseline. Keep an original copy under Workspace/.metadata/BetterTools/projects/<key>/support. On success refresh the originating project's tree, permissions and diagnostics in place. Keep document drafts, revisions and undo history in the renderer.

Monaco owns the draft. Completion, signature, hover and diagnostics can read the current buffer through the existing loopback boundary. An explicit project check lists and diagnoses BSL files inside the export using the same session. Open models own their live results. Closed modules are read from disk for the check only. The query builder edits the draft only. No query execution or connection to a database.

The query model owns statement boundaries, union branches, selection expressions and references to selected fields. The dialog owns navigation and a snapshot of the insertion range and model revision. Visual import must succeed for the whole batch before replacing the editable text. Cancel or an unchanged confirmation leaves the model untouched. Apply checks the model identity and revision and records one undoable edit.

Only one local metadata window can own the child reader. Reopening focuses it. Only switching the initial workspace folder requires closing that window. Additional project roots attach in place. The sandboxed page accesses XML and BSL via the reader, with no agent bridge. Failed reads leave the export untouched.

Drafts stay in the renderer. The local service accepts explicit same-origin saves of supported properties, sibling order and BSL at a specified file revision. When the page vetoes closing or reloading, the desktop shell asks whether to discard unsaved drafts. Cancelling preserves the page and the local service.

The creation wizard requests the reader's Designer kind catalog and configuration revision. Only explicit creation can register a top-level object. Structural previews and ordinary saves share the reader's validation and generation path. Draft additions and type changes belong to the object tab until saved.

The navigator command "Добавить в состав…" opens the content tab of the selected subsystem
or filter criterion, or the composition editor of an exchange plan. It preserves the selected
project and nested path. Creating a child remains a separate command.

The initial root identifies the local workspace. The reader resolves linked project IDs, owns application settings and routes all document access to registered dumps. The UI presents sibling roots in one navigator. Application commands are explicit and scoped to the chosen configuration or a linked extension. Unbinding never deletes a database. The reader accepts no arbitrary executable or command line.

The role editor requests projected permissions and sends explicit draft deltas. Only the reader may resolve Roles/<name>/Ext/Rights.xml and commit on behalf of its owning descriptor. Never change a database or support policy while editing a role.

The metadata catalog defines the ordered subsystem member kinds. The reader supplies project-scoped synonyms on demand. A subsystem tab submits direct references in structure.subsystemContent on the existing revision-checked save path. The reader validates additions against Configuration.xml and retains unchanged references from the original descriptor, including unresolved ones. The subsystem filter continues to include descendants.

Comparison and merge use the existing local workspace writer. A preview returns scoped selection IDs, metadata paths and values. The reader resolves both sides and enforces support again on apply. Platform preflights every update target, exposes pending review through progress, and records the observed post-update database version only after success. Desktop review cannot change the bound application, target set or source paths.

Workspace admits each database review token once and returns initial progress immediately. Platform owns
the review until cleanup, verifies selected files, commits through the workspace writer and resumes only
an explicitly confirmed update. Desktop-initiated updates assume exclusive database use until upload
and reuse the reviewed index without a second query or local inventory. For MCP-initiated reviews,
verify the database versions and project hashes again before accepting a delayed user decision.
Process snapshots report mergedProjects after commit, including on subsequent failures. Refresh clean
views once per merge without dropping drafts or replaying the command on refresh.
For newly added managed forms and common modules, resolve the UUID from the incoming descriptor
after validating its kind and name. Apply local support rules and bind the descriptor, form layout
when applicable, optional module and separable owner reference to one selection.
Only Platform may mark an export as a database source. The reader exposes both support modes by UUID.
Protected files accept an explicit, exact incoming copy only. Same-delivery rule changes are selected by
server-owned IDs, linked to affected files and committed with their backups. Never accept client module
text for these files, auto-apply protected changes or overwrite the supplier archive. A delta may reuse
unchanged rules only after checking the saved hash.

The stdio metadata adapter uses the local reader's main configuration catalog, create and document
operations. XML is generated only by the reader. Validation owns only disposable databases.
The module list includes writable form module slots when Designer omits the empty file.
Opening a slot is read-only. The first save checks the registered owner and the missing-file
revision. Code search and the language server continue to enumerate physical files only.
The registry accepts an optional boolean base.useStandalone on file bindings. Platform resolves
each XML, CF or DT transfer from this preference (default Designer) and an optional one-command
engine override. The database import wizard uses the selected connection for discovery and export.
Any binding may also set the optional boolean base.keepConnection. Workspace owns one session: it opens the
default application of the main configuration and moves to another such base when that base is used.
On Windows each workspace reader owns a kill-on-close job. All batch Designer and ibcmd
commands inherit it at process creation. A failed job assignment blocks batch launches.
Closing the Electron input pipe prevents new commands and stops active batch processes
before the reader cleans up temporary files.
Reader exit also stops remaining workers and their descendants, including on abnormal exit.
Only interactive Designer, Enterprise and debug client launches request breakaway.

Workspace admits concurrent sync chains for distinct database addresses. Each Platform owns one
chain and its review, session question and stop token. A merge writing shared project files is
exclusive with other users of those files. SourceGuard owns the independent background cache chain.
GET /api/progress includes chains with stable chainId, per-chain process and state. The top-level
fields remain the default projection for single-operation clients. Selection is local to the panel.
A stop targets one current worker token, never the selected index, application name or title.
Discard interrupted cache results and keep watching files.

Platform publishes the latest batch or build as an optional process snapshot in
the existing progress response. It includes completed stages, total stages and timed steps,
with safe operation names and actual return codes where available. The local renderer displays
the snapshot without replaying commands or accepting late polls from an older job.
Platform assigns a fresh stopToken per running operation, including queued builds. The desktop
sends stopOperation with that token. Kill the matching batch process immediately, including writes. Stop does not
roll back completed work, terminate interactive clients or close the workspace. A cancelled operation
cannot continue into another stage. Ignore stale poll responses and reject obsolete stop tokens.
On exclusive access failures show the native 1C session report for the failed application.
Designer contention is an error only. Never infer sessions from OS processes, close windows,
or automatically rerun an update. Offline ibcmd has no standalone server session endpoint.
For active sessions blocking an apply, Platform retains its queue slot and publishes a single-use
question through progress. The workspace sessionDecision operation accepts the question token
and an explicit cancel, terminate or retry decision only. Direct file access (Designer or offline
ibcmd) only allows immediate retry of the blocked apply or cancel, without additional probes,
including clients started with debugging. Only a supported client/server Designer apply may request
termination after revalidating database and source snapshots. Later attempts do not inherit permission.
Update owns the per-workspace database and extension snapshot of generation, ConfigDumpInfo and source digests.
The local ibsrv adapter passes a separate baseline file to change-list and delta exports. A debug check
only requests the change list when generations differ and the baseline is valid. For partial imports
stage a copy of the verified index with the inputs. Designer agents for file and server databases use
the import index and the generation from the apply reply without another export. A new operation on
a server database still checks the live generation. Keep the index returned by the load command private
to the operation until application and validation of all targets succeed. Never use a project's original
dump as a substitute for a missing synchronization index.
Database imports and attached XML exports bracket each export with generation reads for that target.
Only stable generations can accompany the exported index and source digests. A changed generation
aborts registration. An unavailable generation retains index-based verification. File-only exports
never seed synchronization. Reusing the snapshot requires matching configuration identity. Guard selective exports with a second
version check and restrict comparison to requested paths. Publish review for incoming differences
even when the local project is unchanged. Only explicit selection and confirmation in the review
authorize the backup and merge writer. Cancellation leaves files and synchronization snapshots intact.
For automatic selective review the reader reports local file changes outside the incoming scope
in outgoing. These display-only entries have no selection ID or database text. They cannot trigger
review on their own. Resolve ZIP contents again after confirmation from current project hashes.
Prepare temporary ZIPs only
after preflight for all targets. Existing independently versioned modules and top-level descriptors
with unchanged object identity and child membership may use partial ZIPs. A new top-level object
requires its registration in Configuration.xml, descriptor and new files under its own directory.
Verify added UUIDs and names against the returned index before advancing the snapshot.
For verified support mode edits, VersionIndex includes the root and ParentConfigurations in the
same partial import as the owner. Match the editor backup against the snapshot digest and replay
only user modes. Stage the unchanged supplier CF and linked descriptors as dependencies. Account
for their descriptor versions during verification. Keep the full path for unverified deliveries. Name support changed outside the editor as its reason.
Partial updates include changed or newly added root application, session and external connection
modules under Ext. Match the indexed configuration name, allow its version to change and verify
new module names in the returned index. Other changed projects use full ZIPs. Show the reason
in the ZIP preparation step, using only relative source paths. Skip unchanged targets. Keep import and apply separate.
The application menu starts auto with the binding's configured projects. The click supplies the
application ID as confirmation. Sync actions omit the engine override. Full update can explicitly
target the owner alone via fullTarget or a linked extension via the extension command. Neither changes
the binding. A review still requires a separate decision.
For update and extension commands, syncMode defaults to auto. Full mode keeps the same confirmation
and conflict checks but always sends complete ZIPs. Compare mode exports only the owner or selected
extension and can never import, apply, resume an update or advance a snapshot.
Never advance the snapshot on cancellation or failure, or accept archive paths from clients.
Both engines share confirmation, target validation and the Update preflight, review and postflight
for configuration and extension changes. A client never supplies executable paths or flags.


Main-project UI actions for test loading and BSL search share the MCP reader endpoints.
A test load must never select or change an attached application.

The reader returns scoped version stamps for registered XML paths under the writer lock. A local
renderer watches loaded metadata only. Rereading a branch is a projection update, never navigation
or an implicit save. Drafts and module editor models remain renderer-owned.

Catalog object forms accept named fields through the existing create and save operations.
The reader owns bindings, IDs, authorization and revision checks. No client supplies XML.

A managed form binding names the button, command and handler in its own module. The reader
checks both revisions and derives both paths. UI and MCP use the same save operation.
Only explicit handler creation can append a client procedure. Rebinding keeps existing code.

The reader also owns event signatures and command definitions without buttons. The desktop
owns drag selection and sibling order drafts. MCP reorder uses the same XML permutation rules.

The renderer owns multi-selection and mixed values. A group edit produces a single changes map.
MCP addresses elements by snapshot refs at the same revision and uses the same editor constraints.

The reader resolves scoped event targets from a saved form ref at the requested revision.
The UI shows signatures and handler links in the property palette. Module-only handlers
are authored in a Monaco draft using local signature data. No database action is involved.

For a new linked extension, Workspace resolves the selected saved configuration and reads
CompatibilityMode. Project creation sets ConfigurationExtensionCompatibilityMode in the staged
extension only. Configuration root fields share the regular property draft and revision guard.
The reader distinguishes extension properties from inherited read-only fields and validates
the available interface modes against the XML format on save.

A shared owner-to-module registry drives creation, lazy tabs, and first-save checks.
Resolve only fixed module paths on registered descriptors and respect support and revision.
Missing modules are empty drafts. No file is created by reading or navigating.

The reader uses one module signature catalog for BSL diagnostics and editor handler lists.
Implicit callbacks are determined from the qualified module path and the analyzed source.

### Live metadata drafts and form control removal
- The selected form attribute owns the XML reference. A projected member of its declared object is read-only and opens its descriptor only on explicit navigation. The form draft stores attribute, attributeType, renameAttribute and removeAttribute operations in formSteps. An optional table name scopes a column to a value table or tree. The reader checks the declared object, support, names and data paths before writing. Renaming updates form data paths and UseAlways fields in the same XML patch. It leaves BSL unchanged.
- Structural previews update the navigator and an open form's owner attributes immediately. Undo, redo, discard and save keep them consistent. Preserve independent form edits.
- Delete and the form element context menu remove selected controls in the form draft. Undo and redo work before save. Both the editor and MCP remove_form_elements use a revision-checked XML patch that preserves owner attributes, form data, commands and module code. Reject protected nodes, invalid selections and implicit subtree deletion.

### Add bound form controls
- In the managed form designer, the Elements toolbar, Insert key and context menu open a dialog for the data path, element name, title, kind and container. Dragging a form or owner attribute from the upper right pane to the outline or preview creates a bound control at the indicated position.
- Keep additions, existing edits, order and removal in one undoable draft. Validate the data path, name, container, support and revision on the reader before writing. Preview may resolve the owner's unsaved structure. Save must resolve paths against persisted metadata. MCP add_form_element uses the same placement rules. Test with temporary files only.

### Review before removing object attributes
- Only user-defined Attribute nodes of an editable owner or tabular section are eligible. Both the navigator and object card offer Delete and a context action, separate from removing a visual control.
- Before confirmation, search the project's XML and BSL, including locked modules. Highlight qualified references, form bindings and possible name matches with paths, line numbers and excerpts. Include open editor changes. No silent truncation or permission to delete on incomplete scans. Show an explicit warning even for zero matches. Cancellation leaves the object unchanged.
- Confirmation stages only the chosen attribute in the local draft. Support undo, redo, discard and revision-checked save. Revalidate references before commit. Never remove dependent fields, code or rights automatically. MCP must review first and supply a matching review token and explicit confirmation.
- Exercise using temporary XML and BSL files only.

### Folder comparison performance and top-level object removal
- Compare inventories and file contents with bounded concurrent I/O, progress and deterministic change order. Size and timestamps alone never prove equality. Preserve all existing supplier restrictions, selection rules and stale-file checks. Measure against the same inputs without applying changes.
- Offer top-level metadata object deletion from the navigator with a mandatory dependency review. Resolve direct and composite types, including tabular attributes, by metadata kind and owner. Include form, BSL, UUID and possible name matches. Exclude the object's own files and registration from external dependencies. Reject stale confirmation, protected objects, unsafe paths and conflicting edits. Archive removed sources locally with the original registration and restore on publication failure. Keep unrelated objects and their references unchanged. MCP follows the same review and explicit confirmation workflow.

### BSL module merge review

The module gear in comparison opens read-only project and incoming sources around an editable result with aligned differences, navigation and per-block transfer. Keep direct two-pane preview. Offer skip, take incoming, prefer project, prefer incoming and manual modes. Priorities keep conflicting routines and top-level code from the preferred file and import unique routines from the other when safe. No common ancestor text is assumed. A module decision is staged per comparison until explicit Apply. Locked files remain read-only. Incoming deletions remain explicit file removals.

The merge request may include moduleResults, a list of {index, text} for distinct selected writable BSL additions or modifications. Validate against the same snapshot and support rules, preserve BOM and line endings and commit alongside selected XML changes with the existing rollback. Cancel discards staged results. Verify with disposable sources without platform or database operations.

The review advertises `moduleMerge: true` to the desktop client. A client with a legacy server cannot stage module overrides.

```text
Comparison token + row -> checked source pair -> module dialog
  center revision -> alignment worker -> only matching revision renders
  Cancel -> discard editor state
  OK -> comparison drafts keyed by row -> selected results on Apply
  Apply -> verify token, support and hashes -> commit files or roll back
```

### Designer XML conversion

The local reader owns ordered XML profiles, source inventory, conversion, conflict reporting and publication. The metadata catalog exposes xmlVersion and conversionTargets. The MCP tool convert_xml_sources uses POST /api/convert-xml on the main configuration. Supply targetVersion to preview a plan, then the matching revision to publish a copy under Workspace/.metadata/BetterTools/projects/<key>. The client cannot choose the destination. Recheck input and output hashes before publication. Reject stale plans, unsupported versions, incompatible values and overwrites. The CLI shares these rules and accepts an explicit new destination outside the source tree. No database access or in-place migration.

