# Install and run

In Codex, Cursor Agent, or Claude Code, open a writable project, attach the original PNG/JPEG/WebP files, and paste:

> Read <INSTALL.md link>. Install the skill in this project and run it now on the attached originals. Deliver the editable kit, offline demo, and Chromium diffs. If a file isn't locally readable, ask me for its path.

## For the agent

1. **Check the inputs.** An inline preview or URL isn't a local file. Ask for the missing originals by name; don't fetch source pages or upload the images elsewhere.
2. **Install in the open project.** Use Git and Python 3.10+ (`py -3` on Windows if needed). Set `<commit>` to the commit in this guide's link, or resolve the linked ref in the official repo. Substitute the absolute paths and one host: `codex`, `cursor`, or `claude-code`.

   ```sh
   git clone --no-checkout "https://github.com/sha-tm/scene-from-screenshots.git" "<scratch checkout>"
   git -C "<scratch checkout>" checkout --detach "<commit>"
   python3 "<scratch checkout>/skills/scene-from-screenshots/scripts/install.py" --agent "<host>" --project "<project>"
   ```

   Use normal host approvals. An existing modified skill is left unchanged. If Chromium setup fails, see [browser troubleshooting](README.md#browser-troubleshooting).
3. **Run now.** Open the file printed after `Read skill:` and follow it with the printed `Scene kit command:`. Don't wait for skill discovery or restart. Put copies of the originals beside or under the scene spec; leave the originals untouched. Deliver the accepted editable kit, offline demo, and native Chromium proof privately, since they may embed the references.
