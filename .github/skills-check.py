#!/usr/bin/env python3
"""Format check for Lonca's own SKILL.md files (vendored skills are skipped):
`name` equals the folder, `description` is one line, and every `##` stage ends on a "Done when" line.
Runs its own fixture tests first, then checks the repo."""
import re
import sys
import tempfile
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]
H2 = re.compile(r"^## +(.+?)\s*$")


def vendored_skills(root):
    """Skill names from the first table in skills/VENDOR.md."""
    text = (root / "skills/VENDOR.md").read_text(encoding="utf-8")
    names = set()
    for line in text.splitlines():
        if not line.startswith("|"):
            if names:
                break
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if not cells or cells[0] in ("skills", "") or set(cells[0]) <= set("-: "):
            continue
        for name in cells[0].split(","):
            if name.strip():
                names.add(name.strip())
    return names


def check_skill(path, folder):
    errors = []
    if not path.is_file():
        return [f"{folder}: no SKILL.md"]
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0].strip() != "---":
        return [f"{folder}: no frontmatter"]
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    except StopIteration:
        return [f"{folder}: frontmatter is not closed"]
    fm, body = lines[1:end], lines[end + 1:]

    names = [line.strip()[len("name:"):].strip() for line in fm if line.startswith("name:")]
    if len(names) != 1 or names[0] != folder:
        errors.append(f"{folder}: frontmatter name must be {folder!r}")
    descs = [line.strip()[len("description:"):].strip() for line in fm if line.startswith("description:")]
    if len(descs) != 1 or not descs[0]:
        errors.append(f"{folder}: description missing")
    elif descs[0].startswith(("|", ">")):
        errors.append(f"{folder}: description must be one line, not a block")
    else:
        di = next(i for i, line in enumerate(fm) if line.startswith("description:"))
        if di + 1 < len(fm) and fm[di + 1].startswith((" ", "\t")):
            errors.append(f"{folder}: description must be one line")

    stages = []
    in_fence = False
    current = None
    for line in body:
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
        if not in_fence and H2.match(line):
            current = [H2.match(line).group(1), []]
            stages.append(current)
        elif current is not None and line.strip():
            current[1].append(line.strip())
    if not stages:
        errors.append(f"{folder}: no ## stage")
    for title, content in stages:
        if not content or not content[-1].startswith("Done when"):
            errors.append(f"{folder}: stage {title!r} does not end on 'Done when'")
    return errors


def check_repo(root):
    root = Path(root)
    vendored = vendored_skills(root)
    own = sorted(d for d in (root / "skills").iterdir() if d.is_dir())
    errors = []
    for path in own:
        if path.name in vendored:
            continue
        errors += check_skill(path / "SKILL.md", path.name)
    return errors, len([d for d in own if d.name not in vendored]), len([d for d in own if d.name in vendored])


def self_test():
    good = ("---\nname: own\ndescription: Demo skill for one task.\n---\n\n# Demo\n\n"
            "## 1. Do it\nRun the task.\n\nDone when it works.\n")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "skills/own").mkdir(parents=True)
        (root / "skills/vendor").mkdir(parents=True)
        (root / "skills/VENDOR.md").write_text(
            "# Vendored\n\n| skills | source | version |\n|---|---|---|\n| vendor | somewhere | v1 |\n", encoding="utf-8")
        (root / "skills/own/SKILL.md").write_text(good, encoding="utf-8")
        (root / "skills/vendor/SKILL.md").write_text("freeform vendored skill, untouched\n", encoding="utf-8")
        errors, n_own, n_vendor = check_repo(root)
        assert not errors and (n_own, n_vendor) == (1, 1), errors
        bad_cases = {
            "name": good.replace("name: own", "name: other"),
            "desc-empty": good.replace("description: Demo skill for one task.", "description:"),
            "desc-block": good.replace("description: Demo skill for one task.", "description: |"),
            "desc-block-plus": good.replace("description: Demo skill for one task.", "description: |+"),
            "desc-fold-plus": good.replace("description: Demo skill for one task.", "description: >+"),
            "desc-two": good.replace("description: Demo skill for one task.\n", "description: Demo skill for one task.\n  continues here\n"),
            "no-done": good.replace("Done when it works.\n", "Then stop.\n"),
            "done-not-last": good.replace("Done when it works.\n", "Done when it works.\nThen more.\n"),
        }
        for name, text in bad_cases.items():
            (root / "skills/own/SKILL.md").write_text(text, encoding="utf-8")
            errors, _, _ = check_repo(root)
            assert errors, f"fixture {name} should fail"
        (root / "skills/own/SKILL.md").unlink()
        errors, _, _ = check_repo(root)
        assert errors, "missing SKILL.md should fail"
    print("skills-check fixtures: ok")


def main():
    self_test()
    errors, n_own, n_vendor = check_repo(SRC)
    if errors:
        for e in errors:
            print(f"FAIL  {e}")
        sys.exit(1)
    print(f"skills-check: ok ({n_own} own skills, {n_vendor} vendored skipped)")


if __name__ == "__main__":
    main()
