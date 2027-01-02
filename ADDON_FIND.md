
<find>
Look for the problems in this section in the add-on's own code, never in bundled third-party libraries. `addon.md` lists the folders a script took for bundled, going by file and folder names alone. If one holds the add-on's own code, read it at the head and review it like the rest, since `full.diff` lacks it; in a review split into parts, the run over the whole add-on does this. Follow each entry point (a plugin URL, the context menu, the service loop, a setting, an API reply) through the code to what the user gets. Each problem is a candidate until the `<decide>` section settles it.

Serious problems:
- Crash. An exception the code does not catch on a path users take, which ends the plugin call, the script, the service or the thread that does its work: a listing, playback, a changed setting, an API reply that in normal use is empty, reports an error or lacks a key. A Kodi API call that raises on the target or a newer Kodi. Kodi itself crashing, such as through a GUI read from a service or callback thread, or through a file name with a lone surrogate, as a fact says.
- Hang. A service that does not stop promptly when Kodi exits, or keeps threads, sockets or loops running. A plugin call that never ends its directory or resolves its item. Network or file work without a timeout that can block the GUI or Kodi's exit.
- Data loss. The user's files, settings or library data deleted or overwritten for good without the user asking. Any of these, or saved state the add-on can't rebuild, left half written when a step fails. A Kodi setting changed without confirmation, with nothing else lost, is only a breach of the Add-on rules.
- Security hole. In the log, with debug on too: a credential, token, license key, signed stream URL or device code, or the user's email address, real name, postal address or phone number, but not a nickname or a name in a file path; a credential, token, license key or signed stream URL in a dialog; user data sent somewhere the add-on does not say; code downloaded or written at run time and then executed; a shell command or `eval` built from outside input; unsafe deserialization of downloaded data.

User credentials in the log. In every review, search all of the add-on's own code for them, for an update also the code this change does not touch; in a review split into parts, the run over the whole add-on does this. A user credential is the user's own API key, token, password or device code, or a URL that carries one, at any log level. A key the add-on ships is none, and a signed stream URL or license key only counts here when it carries one. Find the log calls, `print` calls and stderr writes that write an exception's text, a URL, request headers or parameters, an API reply or the add-on's settings, and the requests whose exception nothing catches, because Kodi logs that text. Trace whether each can hold a credential.

Search text in the log is no problem when it is only written with Kodi's debug logging on, or with a debug setting of the add-on that is off by default. Written in any other case it is `Moderate`, neither a serious problem nor a breach of the Add-on rules, and the fix is to log it only with debug on.
</find>

<addon_rules>
What the Kodi repo forbids. "The Add-on rules" means this whole list. Report each breach:
- Kodi's databases: any access to a file in the database folder (`special://database`, `special://masterprofile/Database`), a read or a stat included. The data has to come through JSON-RPC.
- Files outside the add-on's own profile and install folders and `special://temp`, read, written or deleted without the user confirming it through a dialog, a file picker, an opt-in setting or a path the user set.
  - Allowed: reading the files and settings, logins included, of the current skin, of an add-on it requires in addon.xml and of an add-on under "Required by" in `addon.md`. When that says `not looked up`, a read only this list could allow leaves as `unproven`. Reading Kodi's thumbnail cache (`special://thumbnails`) is allowed too, writing or deleting there is not.
  - Reading any other add-on's login or token through `xbmcaddon.Addon('<id>').getSetting` counts as reading its files; reading another setting that way does not.
  - Changing another add-on's files or settings is a breach even with a confirmation; a fact says what a script may change in the current skin. Installing an add-on is allowed only from the official repo, after asking.
- Files downloaded without asking the user once, other than what the add-on's service returns for display or playback: API replies, artwork, streams, subtitles the user picked.
- Stream lists, channel lists or other content fetched at run time from the author's own server or GitHub instead of the content's provider.
- Starting a program outside Kodi, such as ffmpeg, wherever it comes from.
- A Kodi setting changed without the user starting or confirming it, also when the add-on puts it back.
- Analytics or usage tracking sent from the add-on, with or without consent. A crash report the user approves before each send is allowed.
- Making money: ads, or payment the add-on asks for itself, unless the author owns the copyright of the content. A plugin for a service the user already pays for is allowed.
- A plugin source that sets a view mode or sort order with `Container.SetViewMode` or `Container.SetSortMethod`, also through a setting the user turns on.
- Copied code: a comment or docstring says that code was ported or copied from another project, and no file of the add-on carries that project's copyright notice, or its license does not allow the one in addon.xml. A fact says which licenses fit together and which need no notice. One finding per project, at the line that names it, with the copied functions or files in `problem`. When neither the add-on's files nor the facts show the project's license, report the missing notice and ask in `fix` to check the license. Code that only follows another project's idea or reads its files is not copied, nor is code the add-on's own author holds the copyright of.
</addon_rules>
