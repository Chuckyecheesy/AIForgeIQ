import json
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

REQUIRED_ENV_KEYS = [
    "OPENROUTER_API_KEY",
    "OPENROUTER_MODEL",
    "PUBLIC_BASE_URL",
    "DATABASE_PATH",
    "UPLOAD_DIR",
    "LLM_PROFILE",
    "JEV_API_URL",
    "JEV_API_KEY",
    "JEV_PROFILE",
    "RAG_CONTEXT_TOKEN_BUDGET",
]


def test_monorepo_directories_exist():
    for name in (
        "backend",
        "backend/app",
        "frontend",
        "seed",
        "scripts",
        "tests",
        "specs",
        "docs",
    ):
        assert (REPO_ROOT / name).is_dir(), name


def test_env_example_exists_and_lists_required_keys():
    env_path = REPO_ROOT / ".env.example"
    assert env_path.is_file()
    text = env_path.read_text(encoding="utf-8")
    for key in REQUIRED_ENV_KEYS:
        assert key in text, key


def test_env_example_never_defines_typesafe_var():
    text = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    assert "TYPESAFE_API_KEY" not in text


def test_backend_project_and_seed_entrypoint_exist():
    assert (REPO_ROOT / "backend" / "pyproject.toml").is_file()
    assert (REPO_ROOT / "backend" / "app" / "__init__.py").is_file()
    assert (REPO_ROOT / "backend" / "seed.py").is_file()


def test_dev_script_exists():
    assert (REPO_ROOT / "scripts" / "dev.sh").is_file()


def test_gitignore_guards_runtime_data_and_secrets():
    text = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "data/" in text
    assert ".env" in text


def test_frontend_skeleton_exists():
    pkg_path = REPO_ROOT / "frontend" / "package.json"
    assert pkg_path.is_file()
    pkg = json.loads(pkg_path.read_text(encoding="utf-8"))
    scripts = pkg.get("scripts", {})
    for name in ("dev", "build", "lint"):
        assert name in scripts, name
    deps = dict(pkg.get("dependencies", {}))
    deps.update(pkg.get("devDependencies", {}))
    for name in ("next", "react", "typescript", "tailwindcss"):
        assert name in deps, name
