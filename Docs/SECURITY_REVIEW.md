# Security review

## Findings and controls

The initial local application had no authentication boundary for project and evidence routes. Production now uses Django authentication, secure cookies, CSRF protection, HTTPS redirects and project-scoped roles. Draft access also checks session and owner. Development remains local-first and must not be exposed to a network.

Administrators manage assigned projects and references, inspect and review. Associates inspect assigned projects. Quality reviewers read results and history and can request a new comparison revision. Superusers manage accounts and grants through Django administration. Project creation requires the Django `webapp.add_project` permission. Historical actor names remain unchanged.

Evidence downloads resolve registered paths and verify hashes. The publication path refuses overwrites, including concurrent publication. JSON parsing rejects duplicate keys and non-finite values. Incomplete observations propagate uncertainty. Results validate report identity before presenting a PASS.

Production requires a unique secret, explicit hosts and absolute storage paths. The ABBY model and TLS verification are enforced. Unverified strict schema and reasoning controls are disabled. Logs use structured operational fields and redact the configured gateway credential. The application does not deliberately log evidence or model responses.

## Verification and limitations

Authorization, path binding, report tampering, concurrent publication, backup tampering and configuration checks were exercised by automated tests. The loopback production smoke test checked redirects, health and login. The public PyPI metadata check covered 18 explicitly listed installed public runtime packages and reported no advisories at the time of the check. This is a limited advisory check, with no claim of comprehensive security assurance.

The tracked-file scan found no high-confidence private-key or ABBY assignment matches in the bounded current text scan. One historical ZIP is already tracked and was preserved. Git history, arbitrary embedded secrets, corporate infrastructure and the live gateway were not security tested.

## Deployment requirements

- Obtain ABB IT and information-security review for the host, proxy, network boundary, TLS certificates, secret management, access controls and retention.
- Use a dedicated service account and restricted evidence, draft, backup and log directories. Protect database files and backups at rest.
- Provision and revoke individual accounts and project grants. Determine whether corporate SSO, MFA and audit export are required. These integrations are not implemented.
- Permit forwarded scheme headers only from the configured proxy. Block direct backend access. Enable HSTS after security approval. Django currently reports W004 for the deliberately unset HSTS duration.
- Run approved dependency and infrastructure scanning, penetration testing and recovery drills before production release. Review access logs and alerting with the operations owner.
