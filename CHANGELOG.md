# Changelog

All notable changes to Orcastrator. The version lives in `orca/__init__.py` (`python3 orcastrator.py --version`
prints it, and the home page shows it). Versions follow [Semantic Versioning](https://semver.org): a new feature raises
the middle number, a fix raises the last one.

## 0.1.1: Housekeeping

- `.gitignore`, so Python caches, virtualenvs, Terraform state, `.terraform/`, `.pem` keys and `.env` files are never committed.
  The `__pycache__` folders that were committed before are no longer tracked.
- GitHub Actions workflow (`.github/workflows/tests.yml`) that runs both test suites on every push and pull request:
  `tests/` on Python 3.10 and 3.13 with no packages installed (so it also proves Orcastrator needs only the standard library),
  and `orca_panel/tests/` with the panel's packages.
- Version number: `--version` flag, shown on the home page and in the startup banner. This changelog.

## 0.1.0: First AWS release

Everything before the changelog existed, from the project's history:

- Draw AWS infrastructure and get real Terraform; edit the Terraform and the diagram follows. Templates, auto-layout,
  duplicate a VPC with its contents, snapshots and restore.
- Run Terraform (init, validate, plan, apply, destroy) with run history.
- Export as `main.tf`, diagram `.json`, zip, or an offline zip that carries the provider plugins. Import any of them.
- Servers: SSH into EC2 instances, install Docker, a command console, upload or generate `.pem` keys.
- Security group settings panel.
- Orca, the Docker control panel, built in (optional virtualenv), with a Servers shortcut and port links.
- Loom (Git & GitHub) built in, with a Docker project finder.
- Requirements page with install commands for each system, and a Help section with screenshots.
- Page addresses for every view.
