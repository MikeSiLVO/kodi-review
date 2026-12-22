# More add-on runtime facts, for a full review

These facts bear on the code quality a full review judges. They follow the same kinds and citations as the facts above.

## Abort, services and threads

- unverified: a settings save reloads only the first `xbmcaddon.Addon()` instance created; a long-running service that keeps one instance reads stale settings unless it builds a fresh one in `onSettingsChanged`.

## Python API behavior

- verified: `Addon().getLocalizedString(N)` reads the add-on's own strings in any id range and returns an empty string for a missing id; `xbmc.getLocalizedString(N)` and numeric labels in a script window's XML read Kodi's strings, except that from Piers on ids 31000-31999 read the skin's. | at: xbmc/resources/LocalizeStrings.cpp:214-224@Piers
- verified: `xbmcvfs.exists` treats a path ending in a slash as a folder and anything else as a file, so a folder path without the slash usually reports False. | at: xbmc/interfaces/legacy/ModuleXbmcvfs.cpp:exists@Piers
- verified: `InfoTagVideo.setIMDBNumber` writes the current default unique id slot, so `setUniqueIDs({...}, "tmdb")` followed by `setIMDBNumber("tt...")` replaces the tmdb id. | at: xbmc/interfaces/legacy/InfoTagVideo.cpp:setIMDBNumberRaw@Piers
- verified: Kodi reads the `inputstream` ListItem property; `inputstreamaddon` still works but logs a deprecation on every play. | at: xbmc/cores/VideoPlayer/DVDInputStreams/InputStreamAddon.cpp:87-92@Piers
- verified: builtins run through `xbmc.executebuiltin` are passed verbatim; `$INFO[...]` in their arguments is not expanded. | at: xbmc/application/Application.cpp:ExecuteXBMCAction@Piers
- verified: an `XBMC.` prefix on a builtin name (`XBMC.Notification(...)`) makes it an unknown builtin from Matrix on; Leia stripped the prefix. | at: xbmc/Util.cpp:1062@18.9-Leia, xbmc/Util.cpp:SplitExecFunction@19.5-Matrix
- verified: `System.HasAddon(id)` is true for an installed add-on whether it is enabled or not; `System.AddonIsEnabled(id)` is the enabled check. | at: xbmc/addons/AddonManager.cpp:993-997@Piers, xbmc/guilib/guiinfo/AddonsGUIInfo.cpp:197-202@19.5-Matrix
- verified: Without `offscreen=True`, each `ListItem` setter takes the GUI lock once per call, `setArt` once for its whole dict; the constructor takes none. | at: xbmc/interfaces/legacy/AddonUtils.cpp:23-41@Piers, xbmc/interfaces/legacy/ListItem.cpp:35-54, 134-142@Piers
- verified: WindowXML and WindowXMLDialog load the XML from the current skin first, then the add-on's `resources/skins/<skin id>`, then the folder named by its `defaultSkin` argument (`Default` when left out), so a skin file of the same name replaces the add-on's window. An image given by relative name comes from the current skin first, then from the `media` folder of the `resources/skins/<folder>` the XML was loaded from. Includes and constants resolve in the current skin, and a font name the current skin lacks falls back to `font13`. | check: a window XML or image name that skins also use (`DialogSelect.xml`, `button.png`) shows the skin's file, and a name with the add-on's own name in it (`script-<name>-main.xml`, `<name>-button.png`) avoids that; a window in `Default` uses no include or constant that only some skins define | at: xbmc/interfaces/legacy/WindowXML.cpp:WindowXML@21.3-Omega, @Piers, :AllocResources@21.3-Omega, @Piers; xbmc/guilib/TextureManager.cpp:HasTexture, GetTexturePath@21.3-Omega, @Piers; xbmc/guilib/GUIWindow.cpp:168@21.3-Omega, :171@Piers; xbmc/guilib/GUIFontManager.cpp:361-363@21.3-Omega, :369-371@Piers
- verified: `WindowXMLDialog.show()` returns at once and the dialog still takes input, since WindowXMLDialog reports itself modal; `doModal()` only adds the wait. | at: xbmc/guilib/GUIWindowManager.cpp:HandleAction@Piers, xbmc/interfaces/legacy/WindowXML.h@Piers
- verified: action ids: 9 is ACTION_PARENT_DIR, 10 is ACTION_PREVIOUS_MENU, 92 is ACTION_NAV_BACK. | at: xbmc/input/actions/ActionIDs.h@Piers
- unverified: `Player().getVideoInfoTag()` polled in a loop retains memory per call.

## JSON-RPC

- unverified: playback updates the play count and resume point through the same notifications as a manual change, so a sync add-on must tell its own writes apart. `userrating` takes an int from 0 to 10.

## Plugins and context items

- verified: an add-on's `<news>` is what users see before installing. From Nexus on, an installed add-on with an empty `<news>` shows its `changelog.txt`; Matrix reads only `<news>`, and the repo listing never reads the file. | at: xbmc/addons/addoninfo/AddonInfoBuilder.cpp:362-363@19.5-Matrix, :536-556@20.5-Nexus, :566-580@Piers
- verified: each plugin call runs in a new Python sub-interpreter, so module globals start fresh and heavy top-level imports cost every call. With `reuselanguageinvoker` true, Kodi reuses the interpreter when the same script finished last and no other script ran in between; then globals and changed interpreter state (`gc.disable()`, patched modules) carry into the next call. | check: with reuselanguageinvoker true, state that must reset per call is reset at entry or restored in `finally` | at: xbmc/interfaces/python/PythonInvoker.cpp:158-182@Piers, xbmc/interfaces/generic/LanguageInvokerThread.h:32-35@Piers, xbmc/interfaces/generic/ScriptInvocationManager.cpp:180-195, 222-236@Piers
- verified: `endOfDirectory(cacheToDisc=True)` lets Kodi cache the listing on disk only when the window's directory fetch, plugin run included, took over 1000 ms; False never caches it. | at: xbmc/filesystem/PluginDirectory.cpp:199-212@Piers, xbmc/windows/GUIMediaWindow.cpp:749-766@Piers
- verified: for a stream that reports no length, as live streams usually do, Kodi takes the time played as the total time, so with the defaults of `ignorepercentatend` (8) and `playcountminimumpercent` (90), stopping it counts as finished: Kodi clears the resume point, marks the item watched and does not offer to resume it. A stream that does report a length, such as one with a timeshift window, can keep a resume point. | check: a missing guard against a resume prompt is not a finding for a stream that reports no length; an add-on that syncs watched state tells such a stop from a finished video | at: xbmc/settings/AdvancedSettings.cpp:158-159@21.3-Omega, xbmc/cores/VideoPlayer/VideoPlayer.cpp:4970-4974, 2561-2562@21.3-Omega, :6031@22.0rc2-Piers; xbmc/application/ApplicationPlayerCallback.cpp:124-142@21.3-Omega, :174, 277, 334, 382@22.0rc2-Piers

## Weather add-ons

- verified: from 22.0a2-Piers on, before each run of a weather add-on Kodi clears every property on the weather window that was not there when Kodi created the window, including properties the skin set later, so a value a run does not set is empty rather than left from an earlier run. Omega and older clear nothing. Closing the add-on's settings dialog after a change fetches again on every version. | check: for a submission to the piers branch or later, never ask the add-on to clear its own window properties; for omega or older, a property a run can skip (an optional field, a map that comes and goes) is cleared or set empty by the add-on | at: xbmc/weather/WeatherJob.cpp:60@22.0a2-Piers, absent @22.0a1-Piers; xbmc/weather/WeatherJob.cpp:60-62@Piers, :61@master, xbmc/weather/GUIWindowWeather.cpp:47, 81-84, 279-298@Piers, xbmc/weather/WeatherManager.cpp:320-325@Piers; absent from WeatherJob.cpp@21.3-Omega, refresh at WeatherManager.cpp:184-185@21.3-Omega

## Not findings

- the "left several classes in memory" log line at exit, unless the class it names is `xbmcaddon.Addon` in a service that reads settings through a long-lived instance (see the settings reload fact above)
