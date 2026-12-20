"""Install the scene kit tools into an isolated environment, without sudo."""
import argparse
import os
from pathlib import Path
import shutil
import shlex
import subprocess
import sys
import tempfile
import venv

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
LAUNCHER_TAG = "Managed by the scene-from-screenshots installer"


PROJECT_ROOTS = {"codex": ".agents", "cursor": ".cursor", "claude-code": ".claude"}
PROJECT_MARKER = ".scene-kit-project"
PROJECT_TAG = "scene-from-screenshots project installer v1\n"


def skill_files(root):
    files = {}

    def visit(path):
        if path.is_symlink():
            raise OSError(f"Refusing a symbolic link in the skill: {path}")
        if path.is_dir():
            for child in path.iterdir():
                if child.name != "__pycache__":
                    visit(child)
        elif path.is_file():
            files[path.relative_to(root)] = path.read_bytes()
        else:
            raise OSError(f"Expected a regular skill file: {path}")

    for name in ("SKILL.md", "scripts", "references"):
        visit(root / name)
    return files


def install_project(project, agent):
    root = project.resolve(strict=True)
    if root == Path.home().resolve() or root == Path(root.anchor):
        raise OSError("Choose a project directory, not your home or filesystem root")
    if not root.is_dir():
        raise OSError(f"Expected an existing project directory: {root}")
    target = root / PROJECT_ROOTS[agent] / "skills" / SKILL.name
    if SKILL in target.parents:
        raise OSError("Choose a project outside the skill source folder")
    for path in (target.parent.parent, target.parent, target, target / ".venv"):
        if path.is_symlink():
            raise OSError(f"Refusing a symbolic link in the install destination: {path}")
    if target == SKILL:
        raise OSError("Use a separate project and source checkout")
    marker = target / PROJECT_MARKER
    expected = skill_files(SKILL)
    if target.exists():
        if (not target.is_dir() or marker.is_symlink() or not marker.is_file()
                or marker.read_text(encoding="utf-8") != PROJECT_TAG):
            raise OSError(f"Existing skill left unchanged: {target}")
        if {path.name for path in target.iterdir()} - {"SKILL.md", "scripts", "references", ".venv", PROJECT_MARKER}:
            raise OSError(f"Installed skill contains extra files; left unchanged: {target}")
        if skill_files(target) != expected:
            raise OSError(f"Installed skill is a different revision or was edited; left unchanged: {target}")
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".scene-kit-install-", dir=target.parent) as temp:
        stage = Path(temp) / SKILL.name
        for relative, content in expected.items():
            dest = stage / relative
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(content)
        (stage / PROJECT_MARKER).write_text(PROJECT_TAG, encoding="utf-8")
        stage.rename(target)
    return target


def browser_cache(env):
    value = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if value == "0":
        return value  # Playwright's own hermetic cache mode.
    return str(Path(value).expanduser().resolve() if value else env / ".browsers")


def write_launcher(python, script, browser_args, cache):
    destination = python.with_name("scene-kit")
    if destination.exists() or destination.is_symlink():
        if destination.is_symlink() or not destination.is_file() or LAUNCHER_TAG not in destination.read_text(encoding="utf-8"):
            raise OSError(f"Refusing to overwrite an existing launcher: {destination}")
    text = f"#!/bin/sh\n# {LAUNCHER_TAG}\n"
    if not browser_args:
        text += "export PLAYWRIGHT_BROWSERS_PATH=" + shlex.quote(cache) + "\n"
    text += "exec " + shlex.join([str(python), str(script), *browser_args]) + ' "$@"\n'
    fd, temporary = tempfile.mkstemp(prefix=".scene-kit-", dir=destination.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as file:
            file.write(text)
        os.chmod(temporary, 0o755)
        os.replace(temporary, destination)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return destination


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--venv", type=Path)
    parser.add_argument("--browser", type=Path, help="Use an existing Chromium executable")
    parser.add_argument("--skills-dir", type=Path, help="Copy the skill to this discovery directory")
    parser.add_argument("--agent", choices=PROJECT_ROOTS, help="Install into this coding agent's project skills")
    parser.add_argument("--project", type=Path, help="Existing project directory for --agent")
    args = parser.parse_args()
    if sys.version_info < (3, 10):
        parser.error("Python 3.10+ is required")
    if args.browser and not args.browser.is_file():
        parser.error("--browser must be an existing executable")
    if bool(args.agent) != bool(args.project) or (args.agent and (args.venv or args.skills_dir)):
        parser.error("--agent requires --project and cannot be combined with --venv or --skills-dir")
    project_skill = install_project(args.project, args.agent) if args.agent else None
    env = ((project_skill or SKILL) / ".venv" if args.venv is None else args.venv).resolve()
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
    browser_env = {**os.environ}
    if project_skill:
        browser_env["PIP_NO_CACHE_DIR"] = "1"
    subprocess.run([python, "-m", "pip", "--disable-pip-version-check", "install",
                    "--only-binary=:all:", "-r", HERE / "requirements.txt"], check=True, env=browser_env)
    cache = str(env / ".browsers") if project_skill else browser_cache(env)
    browser_env["PLAYWRIGHT_BROWSERS_PATH"] = cache
    if not args.browser:
        subprocess.run([python, "-m", "playwright", "install", "chromium", "--only-shell"],
                       check=True, env=browser_env)
    scripts = project_skill / "scripts" if project_skill else HERE
    browser_args = ["--browser", str(args.browser.resolve())] if args.browser else []
    if target and target != SKILL:
        shutil.copytree(SKILL, target, ignore=shutil.ignore_patterns(
            ".venv", ".browsers", "__pycache__", env.name if env.is_relative_to(SKILL) else ".git"))
        scripts = target / "scripts"
    if os.name == "nt":
        # Quote the same cache and executable passed to the verified process.
        def ps_quote(value):
            return "'" + value.replace("'", "''") + "'"

        argv = [str(python), str(scripts / "kit.py"), *browser_args]
        command = "& " + " ".join(map(ps_quote, argv))
        if not browser_args:
            command = "$env:PLAYWRIGHT_BROWSERS_PATH = " + ps_quote(cache) + "; " + command
        subprocess.run([*argv, "doctor"], check=True, env=browser_env)
    else:
        launcher = write_launcher(python, scripts / "kit.py", browser_args, cache)
        command = shlex.quote(str(launcher))
        subprocess.run([launcher, "doctor"], check=True)
    if project_skill:
        print("Read skill:", project_skill / "SKILL.md")
        print("Runtime Python:", python)
    print("Scene kit command:", command)
    print("First check:", command + " doctor")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError:
        sys.exit("Install failed. Check network access and Chromium dependencies in README; "
                 "if the browser CDN is blocked, rerun with --browser.")
    except OSError as exc:
        sys.exit(f"Install failed: {exc}")
