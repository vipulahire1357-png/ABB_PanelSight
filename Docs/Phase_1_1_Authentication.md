# Phase 1.1 Authentication and role-based access

## Existing architecture

PanelSight used Django users and sessions with per-project `ProjectAccess` grants for administrator, associate and reviewer roles. Superusers bypassed project checks. A development setting could bypass authentication entirely. The login page inherited the workspace sidebar. Protected user foreign keys linked drafts, references, batches, inspections and absence records to accounts.

The Workforce360 reference used a dedicated sign-in card, interactive provisioning, shared login cooldowns and session rotation. PanelSight retains Django authentication, password hashing and sessions.

## Permissions

| Capability | ADMIN | INSPECTOR |
| --- | --- | --- |
| Inspection Setup and project creation or archiving | Yes | No |
| Golden Reference creation, correction and submission | Yes | No |
| Image Preparation and Inspect | Yes | Yes |
| Read existing projects and Golden References | Yes | Yes |
| Inspection Results | Yes | Own results |
| Inspection History | Yes | No |
| Retry comparison | Yes | No |
| Web user or permission management | No | No |

A user must be active and belong to exactly one group named ADMIN or INSPECTOR. Groups are the application role source. Drafts and batches retain their user and session ownership checks. Login always redirects to Setup for ADMIN and Inspect for INSPECTOR. Supplied redirect targets are ignored.

## Files

### Modified

- `panelsight/settings.py` and `panelsight/production.py` require authentication in all environments and apply Django password validators. Development generates a temporary secret when none is configured.
- `panelsight/urls.py` connects the sign-in view and removes the Django admin route.
- `webapp/access.py` replaces project grants with application role policies and retains resource ownership checks.
- `webapp/models.py` removes project grants and adds throttle and attribution storage. The verified-by reference can be detached safely.
- `webapp/admin.py` removes application admin registrations.
- `webapp/services/projects.py` stops creating project grants. `webapp/services/phase4.py` and `webapp/services/phase5.py` enforce and describe application administrator approval.
- `webapp/views.py` updates authorization messages. `webapp/review_views.py` scopes inspector results to their own records.
- `webapp/templates/webapp/login.html` provides a standalone accessible sign-in form. `webapp/templates/webapp/base.html` filters navigation and shows the signed-in identity. `webapp/static/webapp/css/app.css` styles that identity.
- `pyproject.toml` includes the logo in package data. `README.md` documents current access and provisioning.
- `validation/browser_server.py` removes the obsolete bypass and offers explicit interactive provisioning in its temporary database. `validation/benchmark.py` authenticates its isolated benchmark client.

### Created

- `webapp/auth_views.py` uses Django login with role checks and role-specific redirects.
- `webapp/login_throttle.py` records shared, hashed username and source buckets with a five-minute cooldown.
- `webapp/management/commands/create_user.py` provisions one account with hidden password input, validation and a single role.
- `webapp/management/commands/reset_users.py` provides a dry run, private verified SQLite backup, activity checks, attribution preservation and transactional removal.
- `webapp/migrations/0014_application_roles.py` changes the authentication-related schema.
- `webapp/static/webapp/css/login.css` and `webapp/static/webapp/images/abb-logo.svg` supply the sign-in styling and ABB mark. No standalone logo was present in the target assets, so the mark came from [Wikimedia Commons](https://commons.wikimedia.org/wiki/File:ABB_logo.svg).
- `tests/auth_helpers.py` and `tests/test_authentication.py` provide isolated role fixtures and authentication coverage.

### Test fixture updates

The following existing tests now use authenticated accounts and application groups where their workflows require them.

- `tests/comparison/test_comparison_integration.py` assigns draft owners for submission tests.
- `tests/test_advanced_validation.py` checks preview access through roles.
- `tests/test_hierarchical_labels.py`, `tests/test_hierarchical_reference.py` and `tests/test_panel_photo_workflow.py` sign in workflow clients.
- `tests/test_inspection_history.py` and `tests/test_inspection_review.py` sign in review clients and retain ownership checks.
- `tests/test_inspections.py` and `tests/test_webapp.py` establish draft ownership for direct requests.
- `tests/test_local_wiring_workflow.py` verifies the authenticated approval identity.
- `tests/test_panel_workflow.py` assigns batch owners and verifies cross-user access.
- `tests/test_phase4_workflow.py`, `tests/test_phase5_workflow.py` and `tests/test_phase7_security.py` replace project grants with role checks and verify denied operations.

No source files were removed. No inspection or comparison engine was changed.

## Migration and local reset

Migration 0014 removes the obsolete project grant table, makes the protected absence attribution nullable and adds login-attempt and retired-user attribution tables. It creates no accounts and performs no account reset.

The local database contained zero users, zero project grants and four stale or undecodable sessions. The reset cleared all four sessions. The two existing projects remain. The local database contained no Golden References, inspections or comparison results before or after the reset.

Before migration and again before reset, SQLite backups passed integrity and foreign-key checks. Windows ACLs restricted the backup directories to the current user and SYSTEM.

- Pre-migration backup at `C:\Users\Admin\.codex\panelsight-private-backup-111a9eabbd9c4e678ea0b4e9c26d7478`.
- Pre-reset backup at `C:\Users\Admin\.codex\panelsight-reset-backup-f995b9617cd64719941571f89353b4f0`.

The reset refuses pending or processing work and unknown protected user references. It records usernames against affected records before detaching user foreign keys. It also clears sessions and login throttles. Stop all application writers before using it. Existing Django admin log entries cause a safe refusal because they cannot be detached by this command.

## Provision accounts

Run the command for each account and choose the indicated role when prompted.

```powershell
# Create an administrator and enter ADMIN at the role prompt.
python manage.py create_user

# Create an inspector and enter INSPECTOR at the role prompt.
python manage.py create_user
```

Choose ADMIN for an administrator and INSPECTOR for an inspector. Passwords require at least 14 characters and must pass Django's validators.

For a future reset, inspect the impact first with `python manage.py reset_users --dry-run`. Execution requires stopped writers, an unused private backup directory path and explicit confirmation.

```powershell
python manage.py reset_users --quiesced --confirm RESET-USERS --backup-dir C:\path\to\new-private-backup
```

## Verification and limitations

Django system checks and migration checks passed. Migration 0014 was applied to the local database. The full isolated regression run passed 840 tests and 8 subtests, with 3 skips. Two live ABBY tests require opt-in and one symlink test requires local privileges. The focused authentication and workflow run passed 90 tests.

Development sessions expire on server restart unless a stable unique `PANELSIGHT_DJANGO_SECRET` is configured. Production requires a strong configured secret and HTTPS. Inspector results remain limited to their own submissions.
