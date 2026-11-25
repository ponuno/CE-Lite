# CELite Studio — portable Windows build

Run `CELiteStudio.exe` from this folder.  The application opens its own window
and starts the local Studio server on an OS-assigned loopback port.  A browser,
Python, pip and the source repository are not required.

Requirements
------------

* Windows 10 version 1809 (build 17763) or newer, or Windows 11, x64.
* Microsoft Edge WebView2 Runtime.  Windows 11 normally has it; on Windows 10
  install the official Evergreen Runtime from
  <https://developer.microsoft.com/microsoft-edge/webview2/> if the application
  reports that it is missing.  Offline machines can use Microsoft's offline
  Evergreen installer; the application never downloads or installs it silently.

This build is not code-signed.  Windows SmartScreen may show an unknown-publisher
warning.  Verify the SHA-256 checksum published with the archive and only run a
copy obtained from a trusted source.  Do not disable Windows security features to
work around the warning.

Data locations
--------------

* Read-only application resources live in this folder and its `_internal`
  directory.  Do not edit or write projects there.
* Settings, logs and the suggested project folder live under
  `%LOCALAPPDATA%\CELiteStudio`.
* Projects are ordinary folders chosen by the user.  Exports stay inside the
  project under `exports\<id>\`.
* A project can be open in only one process at a time.  The app will report that
  the project is in use instead of writing concurrently.

What this build is
------------------

It is a desktop shell over the current CELite Studio application layer.  It keeps
the existing capabilities and limitations:

* one static NIF or a file-layer asset pack (Data / ordered mods / explicit MO2
  profile);
* deterministic analysis, candidate builds, same-camera comparison, review,
  export and independent verification;
* a searchable winning-NIF catalog, winning-texture resolution from the same
  VFS snapshot, and a sequential per-asset batch agent;
* optional AI connections (OpenAI, Anthropic, OpenAI-compatible, local) and a
  bounded agent that can inspect, render, build, measure, compare and propose;
  it cannot approve or export, and a human still reviews the result;
* no effective ESM/ESP record resolver, scene builder, plugin load order,
  interactive model rotation, hardware FPS measurement or gameplay proof.

See `docs/STUDIO.md` in the project documentation for the full contract and
known gaps.

Troubleshooting
---------------

If the window does not open, read
`%LOCALAPPDATA%\CELiteStudio\logs\studio.log`.  The **Logs** button in the
window opens that folder.  A missing WebView2 runtime produces a short message
with the official installation link.

To run the same Studio command line from a source checkout, use
`py -3.13 -m tools.studio`.  The packaged executable also accepts the internal
`--studio-worker` mode; that is used by its own task scheduler and is not a
user-facing command.  For support and packaged smoke tests it also accepts
`--studio-cli <command>`; that runs the same CLI without opening a window.
