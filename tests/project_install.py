"""Verify project locations, no scope escapes and safe repeated installs."""
from pathlib import Path
import runpy
import tempfile


INSTALLER = Path(__file__).resolve().parents[1] / "skills/scene-from-screenshots/scripts/install.py"
install_project = runpy.run_path(str(INSTALLER))["install_project"]


def refuses(project, agent, message):
    try:
        install_project(project, agent)
    except OSError as error:
        assert message in str(error), error
    else:
        raise AssertionError(f"Unexpected write for {project}")


with tempfile.TemporaryDirectory() as work:
    root = Path(work).resolve()
    project = root / "Project With Spaces"
    project.mkdir()

    for agent, directory in (("codex", ".agents"), ("cursor", ".cursor"), ("claude-code", ".claude")):
        skills = project / directory / "skills"
        unrelated = skills / "custom-skill"
        unrelated.mkdir(parents=True)
        other = unrelated / "SKILL.md"
        other.write_text("custom", encoding="utf-8")
        target = install_project(project, agent)
        assert target == skills / "scene-from-screenshots"
        skill = target / "SKILL.md"
        assert skill.read_bytes() == (INSTALLER.parents[1] / "SKILL.md").read_bytes()
        assert install_project(project, agent) == target  # Identical install.
        assert other.read_text(encoding="utf-8") == "custom"
        skill.write_text("homegrown", encoding="utf-8")
        refuses(project, agent, "left unchanged")
        assert skill.read_text(encoding="utf-8") == "homegrown"

    collision = root / "Collision"
    collision_target = collision / ".cursor/skills/scene-from-screenshots"
    collision_target.mkdir(parents=True)
    (collision_target / "SKILL.md").write_text("different owner", encoding="utf-8")
    refuses(collision, "cursor", "left unchanged")
    assert sorted(p.name for p in collision_target.iterdir()) == ["SKILL.md"]

    escape = root / "Escape"
    outside = root / "Outside"
    escape.mkdir()
    outside.mkdir()
    (escape / ".claude").symlink_to(outside, target_is_directory=True)
    refuses(escape, "claude-code", "symbolic link")
    assert not list(outside.iterdir())
    refuses(Path.home(), "codex", "not your home")

print("Project paths, idempotence, collision, and scope checks passed.")
