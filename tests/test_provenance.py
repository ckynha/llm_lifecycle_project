import hashlib
import json
import subprocess

import pytest

from pipeline import provenance


def _hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _inputs(root, variant):
    snapshots = {
        "prompt.txt": root / "prompts" / f"{variant}.txt",
        "golden.jsonl": root / "eval/golden.jsonl",
        "thresholds.json": root / "eval/gate.json",
        "model.lock.json": root / "model.lock.json",
    }
    return {
        "variant": variant,
        "source_hashes": provenance.source_hashes(root),
        "hashes": {name: _hash(path) for name, path in snapshots.items()},
        "model": json.loads((root / "model.lock.json").read_bytes()),
        "packages": {"fastapi": {"pinned": "0.116.1", "installed": "0.116.1"}},
    }


@pytest.fixture
def project(tmp_path):
    files = {
        "app/router.py": "pass\n",
        "pipeline/core.py": "pass\n",
        "requirements.txt": "fastapi==0.116.1\n",
        "prompts/v1.txt": "baseline prompt\n",
        "prompts/v2.txt": "stable prompt\n",
        "prompts/v3.txt": "candidate prompt\n",
        "eval/golden.jsonl": '{"id":"G01"}\n',
        "eval/gate.json": '{"min_correct":1}\n',
        "model.lock.json": '{"model":"test"}\n',
        "README.md": "Project\n",
    }
    for path, content in files.items():
        file = tmp_path / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(content)
    (tmp_path / "eval/golden.sha256").write_text(
        f"{_hash(tmp_path / 'eval/golden.jsonl')}  eval/golden.jsonl\n"
    )
    return tmp_path


def test_current_sources_ignore_documentation_and_git_head(project):
    inputs = _inputs(project, "v3")
    inputs["git_commit"] = "different commit"
    (project / "README.md").write_text("Edited instructions\n")
    provenance.verify_current_sources(inputs, project)


@pytest.mark.parametrize("path,operation", [
    ("app/router.py", "change"),
    ("pipeline/core.py", "remove"),
    ("app/nested/new.py", "add"),
    ("requirements-api.txt", "add"),
    ("requirements.txt", "change"),
    ("prompts/v3.txt", "change"),
    ("eval/golden.jsonl", "change"),
    ("eval/gate.json", "change"),
    ("model.lock.json", "change"),
    ("eval/golden.sha256", "change"),
])
def test_current_sources_reject_changed_or_missing_inputs(project, path, operation):
    inputs = _inputs(project, "v3")
    target = project / path
    if operation == "remove":
        target.unlink()
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("changed\n")
    with pytest.raises(ValueError, match="mismatch"):
        provenance.verify_current_sources(inputs, project)


def test_current_sources_reject_incomplete_hash_inventory(project):
    inputs = _inputs(project, "v3")
    inputs["source_hashes"].pop("app/router.py")
    with pytest.raises(ValueError, match="added: app/router.py"):
        provenance.verify_current_sources(inputs, project)


def test_current_sources_reject_mismatched_metadata(project):
    inputs = _inputs(project, "v3")
    inputs["model"] = {"model": "different"}
    with pytest.raises(ValueError, match="model metadata differs"):
        provenance.verify_current_sources(inputs, project)
    inputs = _inputs(project, "v3")
    inputs["packages"]["fastapi"]["installed"] = "0.0.1"
    with pytest.raises(ValueError, match="not installed at pinned versions"):
        provenance.verify_current_sources(inputs, project)


def test_historical_sources_include_snapshots_and_exclude_current_changes(project):
    def git(*args):
        return subprocess.check_output(["git", "-C", str(project), *args], text=True).strip()

    git("init", "-q")
    git("add", ".")
    git("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "Initial project")
    inputs = _inputs(project, "v3")
    inputs["git_commit"] = git("rev-parse", "HEAD")
    (project / "app/router.py").write_text("# working tree change\n")
    provenance.verify_historical_sources(inputs, project)
    with pytest.raises(ValueError, match="changed: app/router.py"):
        provenance.verify_current_sources(inputs, project)
    inputs["hashes"]["prompt.txt"] = "0" * 64
    with pytest.raises(ValueError, match="Historical evaluation snapshots mismatch"):
        provenance.verify_historical_sources(inputs, project)


def test_saved_evaluations_require_complete_current_comparison(project, monkeypatch):
    archived = {variant: _inputs(project, variant) for variant in provenance.VARIANTS}
    fresh = {}

    def verify_report(directory, variant, root):
        return archived[variant] if directory.parent.name == "evaluations" else fresh[variant]

    monkeypatch.setattr(provenance, "_verify_report", verify_report)
    provenance.verify_saved_evaluations(project)

    (project / "prompts/v2.txt").write_text("new stable prompt\n")
    with pytest.raises(ValueError, match="Missing current real evaluation: artifacts/revalidation/v1"):
        provenance.verify_saved_evaluations(project)

    for variant in provenance.VARIANTS:
        (project / "artifacts/revalidation" / variant).mkdir(parents=True)
        fresh[variant] = _inputs(project, variant)
    provenance.verify_saved_evaluations(project)

    # An existing evidence directory must never fall back to stale archives.
    (project / "prompts/v3.txt").write_text("new candidate prompt\n")
    with pytest.raises(ValueError, match="Current evaluation snapshots mismatch"):
        provenance.verify_saved_evaluations(project)
