"""Install the scene kit tools into an isolated environment, without sudo."""
import argparse
import os
from pathlib import Path
import shutil
import shlex
import subprocess
import sys
import venv

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--venv", type=Path, default=SKILL / ".venv")
    parser.add_argument("--browser", type=Path, help="Use an existing Chromium executable")
    parser.add_argument("--skills-dir", type=Path, help="Copy the skill to this discovery directory")
    args = parser.parse_args()
    if sys.version_info < (3, 10):
        parser.error("Python 3.10+ is required")
    if args.browser and not args.browser.is_file():
        parser.error("--browser must be an existing executable")
    env = args.venv.resolve()
    target = None
    if args.skills_dir:
        target = args.skills_dir.resolve() / SKILL.name
        if target != SKILL and (target.exists() or target.is_symlink()):
            parser.error(f"{target} already exists; move it before installing")
        if SKILL in target.parents:
            parser.error("The discovery folder must be outside the skill source")
        if target != SKILL and env.is_relative_to(target):
            parser.error("Choose a virtual environment outside the discovery target")
    venv.create(env, with_pip=True)
    python = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    subprocess.run([python, "-m", "pip", "--disable-pip-version-check", "install",
                    "--only-binary=:all:", "-r", HERE / "requirements.txt"], check=True)
    browser_env = {**os.environ}
    browser_env.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(env / ".browsers"))
    if not args.browser:
        subprocess.run([python, "-m", "playwright", "install", "chromium", "--only-shell"],
                       check=True, env=browser_env)
    scripts = HERE
    browser_args = ["--browser", str(args.browser.resolve())] if args.browser else []
    subprocess.run([python, HERE / "kit.py", *browser_args, "doctor"], check=True, env=browser_env)
    if target and target != SKILL:
        shutil.copytree(SKILL, target, ignore=shutil.ignore_patterns(
            ".venv", ".browsers", "__pycache__", env.name if env.is_relative_to(SKILL) else ".git"))
        scripts = target / "scripts"
    command = [str(python), str(scripts / "kit.py"), *browser_args]
    quote = subprocess.list2cmdline if os.name == "nt" else shlex.join
    print("Scene kit command:", quote(command))


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError:
        sys.exit("Install failed. Check network access and Chromium dependencies in README; "
                 "if the browser CDN is blocked, rerun with --browser.")
