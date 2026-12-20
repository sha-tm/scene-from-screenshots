# Install and run from Codex, Cursor, or Claude Code

This skill turns **local PNG, JPEG or WebP screenshots** into editable web
components, a reusable resource kit, and an offline review demo. Start in an
agent session with a writable project (an empty project is fine) and terminal
access. This is for Codex, Cursor Agent, and **Claude Code**, not a browser-only
Claude chat or a session without access to the files and a terminal.

## Paste this into the agent with your screenshots

Replace `<INSTALL.md link>` with the exact link you received:

> Read <INSTALL.md link>. Install its scene-from-screenshots skill in this
> project only, then read the installed SKILL.md and run it now on the
> original graphic files attached to this message. Deliver the editable kit,
> offline demo, and Chromium diff report. If any attachment isn't available
> as a local file, tell me which file path you need. Don't fetch source
> webpages or upload the images elsewhere.

## Runbook for the agent

1. **Resolve the inputs first.** Find the original local file for each requested
   attachment using the client's file tools or an explicit user-provided path.
   Check the files can be opened as real images (use the runtime's Python and
   Pillow once installed). A thumbnail, inline visual, filename, or remote URL
   is not a readable original. If any is missing, name it and ask the user to
   place it in e.g. `inputs/` in this project and provide the path. Don't guess,
   search unrelated directories, or substitute a web image. Preserve originals.
2. **Check out the reviewed source.** The distributed link has the format
   `https://github.com/sha-tm/scene-from-screenshots/blob/<commit>/INSTALL.md`.
   Use that exact 40-character commit as `REV`. If you got a branch link or
   a local copy, resolve its concrete commit in the official repository before
   proceeding. Use a new disposable source directory. Use host approvals
   normally; if Git, Python 3.10+, the network, or a terminal is unavailable,
   report the exact blocker. The bootstrap needs access to GitHub, Python
   wheels, and Playwright's browser download (or an existing Chromium).
   Do not pipe downloaded scripts into a shell.

   Run these commands with the actual **absolute** source and project paths
   and the commit read from the link (replace all four placeholders):

   ```sh
   git clone --no-checkout "https://github.com/sha-tm/scene-from-screenshots.git" "<source directory>"
   git -C "<source directory>" checkout --detach "<REV>"
   python3 "<source directory>/skills/scene-from-screenshots/scripts/install.py" --agent "<host>" --project "<project directory>"
   ```

   On Windows PowerShell use `py -3` if that's your Python command. Host values:
   `codex` installs under [`.agents/skills`](https://learn.chatgpt.com/docs/build-skills#where-codex-loads-local-skills),
   `cursor` under [`.cursor/skills`](https://cursor.com/blog/typescript-sdk), and
   `claude-code` under [`.claude/skills`](https://code.claude.com/docs/en/skills#choose-where-skills-load).
   The paths are relative to the chosen project, not the home directory.
   If Playwright's browser download is blocked, first retry with an existing
   compatible Chromium executable via `--browser "/absolute/path/to/chromium"`.
   If none is installed, read the exact four-part Chrome version from the
   failed Playwright download. If permitted, look up that version in the
   [official Chrome for Testing downloads](https://github.com/GoogleChromeLabs/chrome-for-testing#json-api-endpoints).
   Use the version's `https://googlechromelabs.github.io/chrome-for-testing/VERSION.json`
   to select the Chrome Headless Shell ZIP for your OS and CPU. Download the
   listed official ZIP, unpack it into isolated scratch space, check the
   binary's `--version` matches, and retry `--browser` with that executable.
   If official downloads or browser execution are blocked, report the exact
   setup error, separately from any missing image. Install receives no image
   paths and does not upload image bytes; host attachment handling and
   permission checks still apply.

3. **Run this turn.** Use the exact `First check:` command printed by the
   installer. **Open and follow the file printed after `Read skill:` now,**
   including its relative `references/runtime.md`; don't wait for a restart or
   rely on the current session's skill menu. Reuse the printed
   `Scene kit command:` prefix, quoting paths exactly. For future sessions
   the same project install is discoverable in the host's supported versions.
   Repeating installation from the same commit is safe; an existing different
   or modified skill is left unchanged. To replace it, ask before moving or
   deleting it.
4. **Build and hand off.** Put a copy of each verified attachment within a
   fresh work folder in the project, beside or below the authored `scene.json`;
   the runtime forbids escaping that folder. Preserve the source bytes and
   native dimensions. The agent judges component structure and uncertain
   regions; the runtime renders, proposes bounded fits, and scores them.
   Follow the skill's trials from the editable draft, with native references
   and no source-page inputs or screenshot tiles doing the assembly. At
   minimum, run `trial "<path to scene.json>" "<new trial directory>" --graphic-fit`
   for missing supported decorative art, or a plain trial when no art recovery
   is needed. Use the accepted `kit` and `preview` paths from `trial.json`.
   Hand off its `review.html` plus the editable spec, assets, fonts, and
   manifest; use `archive "<accepted kit>" "<output file>"` if a downloadable
   ZIP is wanted. Include `proof.json`/native diff views and measured RGB
   error and changed pixels per reference; state any unverified or uncertain
   regions. Originals remain private; the demo and kit may embed comparison
   images, so don't post them externally without permission.
