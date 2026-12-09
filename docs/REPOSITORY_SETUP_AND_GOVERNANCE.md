# Repository Setup and Governance — Building Heights Pipeline

**Repository:** https://github.com/Shoaib-1302/building_heights_pipeline  
**Default branch:** `main`  
**Project:** India building-height estimation  
**Document status:** Governance and setup proposal submitted through a pull request

## 1. Purpose

This repository is the version-controlled home for the building-height pipeline. It keeps implementation, configuration templates, tests and technical documentation together so that processing can be repeated, reviewed and maintained.

The pipeline uses Google Open Buildings data and Google Earth Engine for building-height estimation. Estimated heights are model-derived values and must not be represented as surveyed or legally approved building heights.

## 2. Current repository layout

The existing repository already has an established package layout. Preserve it unless a reviewed pull request approves a migration.

| Existing or logical area | Purpose |
|---|---|
| `obh/` | Python pipeline package and processing code |
| `ee_code_editor/` | Earth Engine scripts and supporting material |
| `tests/` | Automated tests and regression checks |
| `config.example.yaml` | Safe configuration template |
| `environment.yml`, `requirements.txt` | Environment and dependency specifications |
| `SHOAIB_RUNBOOK.md` | Operational setup and run instructions |
| `docs/` | Additional methodology and project documentation |
| `notebooks/` | Exploratory analysis and validation notebooks, when needed |
| `outputs/` | Local generated outputs; do not commit |

The current code uses `obh/` rather than a conventional `src/` directory. Do not duplicate or move the package solely to match a template folder name.

## 3. Clone and set up

Prerequisites:

- Git
- Miniconda or Anaconda
- Python dependencies specified by the repository
- An authorised Google Earth Engine account and project
- Access to the required source datasets and boundary inputs

Windows PowerShell / Anaconda Prompt:

```powershell
git clone https://github.com/Shoaib-1302/building_heights_pipeline.git
cd building_heights_pipeline

conda env create -f environment.yml
conda activate obh

Copy-Item config.example.yaml config.yaml
earthengine authenticate

python -m pytest -q tests
```

Edit the local `config.yaml` for machine-specific paths and the authorised Earth Engine project. Keep credentials outside the repository. For the supported pipeline commands and stage order, follow [SHOAIB_RUNBOOK.md](SHOAIB_RUNBOOK.md) and the root [README.md](README.md).

## 4. Configuration and calibration management

- Commit safe, reusable configuration templates, city/boundary lists and approved calibration files.
- Keep machine-specific configuration and private paths local.
- Store every calibration number in a version-controlled configuration or calibration file.
- Record the calibration version, date, source/reference data, sample size, parameter values and validation metrics.
- Never silently replace a calibration value. Make changes in a focused pull request and retain the previous value in Git history.
- Document changes to Earth Engine dataset, bands, year, confidence threshold, export scale, processing mode and task limits.

## 5. Security rules

**Never put API keys, passwords, service-account JSON files, OAuth tokens, private credentials or access tokens in source code, notebooks, configuration examples, pull requests or chat messages.**

- Use the approved local authentication flow or environment variables.
- Do not commit raw datasets, generated rasters, temporary files, logs or local outputs.
- Review `git status` and the staged diff before every commit.
- If a credential is exposed, revoke or rotate it immediately and notify the project owner.
- Do not force-add a file excluded by `.gitignore` until its contents and sharing permission have been checked.

## 6. Branch and pull-request workflow

1. Keep `main` stable; do not develop directly on it.
2. Create a short-lived branch for each focused change, for example `feature/ward-summary` or `docs/runbook-update`.
3. Use clear commit messages.
4. Open a short pull request describing the purpose, files changed, tests run, configuration/calibration impact and known limitations.
5. Shreyas reviews technical changes before merge.
6. Prem makes decisions about scope and priorities.
7. Address review comments and ensure relevant tests pass before merging.

### Pull-request checklist

- [ ] Change is limited to the stated purpose.
- [ ] No credentials, secrets, private data or generated outputs are included.
- [ ] Configuration and calibration changes are versioned and explained.
- [ ] Relevant tests were run and results recorded.
- [ ] Documentation and run instructions are updated where necessary.
- [ ] Shreyas has reviewed technical changes.

## 7. Team access and repository visibility

The task specification calls for a private repository and access for Shoaib and Prem. The existing repository URL was supplied for this work.

**Live repository state checked during preparation:** the existing `Shoaib-1302/building_heights_pipeline` repository is currently **public**. This does not meet the private-repository requirement. This pull request does not change repository visibility or grant collaborator access.

To complete access setup:

1. Confirm the intended repository name and whether the existing repository should be made private or a separate private repository named `building-height` should be created.
2. Add Prem using Prem's confirmed GitHub username under **Settings → Collaborators** with the agreed least-privilege access.
3. Confirm Shoaib can clone the repository.
4. Confirm Prem accepts the invitation and can clone it.
5. Confirm Shreyas has the access needed to review pull requests.

Do not guess GitHub usernames or grant permissions based only on display names.

| Person | Required outcome | Verification |
|---|---|---|
| Shoaib | Can clone and push through branches / pull requests | Confirm with a clean clone |
| Prem | Invitation accepted; can clone | Pending repository-owner verification |
| Shreyas | Can review technical pull requests | Confirm access / request review |

## 8. Completion checklist

- [x] Existing repository and default branch identified.
- [x] Existing project layout and setup files documented.
- [x] Setup and test commands documented.
- [x] Security, credential-handling and generated-output rules documented.
- [x] Pull-request and technical-review workflow documented.
- [x] Calibration versioning rules documented.
- [ ] Repository made private, as required by the task.
- [ ] Prem added with confirmed GitHub username and agreed access.
- [ ] Shoaib and Prem independently confirm they can clone.
- [ ] Shreyas review access confirmed.
- [ ] Technical review completed and pull request approved.

## 9. End-of-day update

Prepared repository setup and governance documentation, reviewed the existing repository structure and added explicit setup, security, calibration-versioning and pull-request rules. A pull request is being used so Shreyas can review the changes before merge.

**Outstanding blockers:** the live repository is public rather than private; Prem's GitHub username/access and the clone checks need confirmation. No credentials were requested or added.

## 10. References

- [Repository](https://github.com/Shoaib-1302/building_heights_pipeline)
- [README](https://github.com/Shoaib-1302/building_heights_pipeline/blob/main/README.md)
- [Operational runbook](https://github.com/Shoaib-1302/building_heights_pipeline/blob/main/SHOAIB_RUNBOOK.md)

**Review routing:** Shreyas — technical review; Prem — scope, priority and access decision.
