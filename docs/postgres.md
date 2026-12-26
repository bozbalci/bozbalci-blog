# PostgreSQL 18 operations

The database runs as its own Compose project. It has no published ports. Only containers on the chosen application network can reach the database over TCP. The data volume is external, mounted at `/var/lib/postgresql` for PostgreSQL 18. A missing volume fails startup. The application does not receive administrator credentials.

## Preparing a new database

Run from the project root. These steps do not switch the web application. The host needs Compose, Bash and OpenSSL. Verify the current database version, locale, extensions, roles, free disk and memory first. The supplied settings assume UTF-8 and en_US.UTF-8, an ordinary Django schema and no additional extensions.

1. Verify the Docker network used by the web service. Set `BLOG_APP_NETWORK` if it differs from `bozbalci-blog_default`. For a new installation, create the application network before starting the database. Keep the network and volume names consistent across commands. Use an isolated network and a distinct project and volume during rehearsals.
2. Run `compose/production/postgres/bootstrap` once. It creates an owner-only administrator file and a separate `.envs/.production/.postgres.next` for Django. It refuses existing files or a pre-existing volume. If interrupted, inspect the partial setup before proceeding. Do not overwrite existing credentials or delete a volume to retry.
3. Verify `docker compose -f docker-compose.database.yml ps`. The non-superuser application role owns the empty database. For a fresh install without existing data, connect the app using the new settings and run migrations. For existing data, follow the transfer below.

## Transferring an existing site

- Rehearse against an isolated target first. Fence deployments, CMS and all job writers for the final copy. Keep the original database, previous application image and protected configuration available for reversal.
- Take a fresh encrypted off-host backup and verify it. Use a compatible PostgreSQL client and the source's protected connection settings. For a direct transfer, pipe a custom-format `pg_dump -Fc --no-owner --no-privileges` into `compose/production/postgres/restore` with shell pipefail enabled. The restore only targets the separate project and refuses a populated target. It uses a single transaction and preserves the old server.
- Compare all table counts, revisions, drafts, images, sequence values and migration state. Test read and write access as the application role with an isolated or rolled-back write. Verify the new web image against this copy with external side effects disabled.
- Preserve the previous `.postgres` privately. Only after verification, atomically install the new connection settings at `.envs/.production/.postgres` with mode 0600. Recreate the web and scheduler containers and repoint backup jobs. Check `migrate --check`, the public site, CMS, background refresh and a new off-host restore before retiring anything.
- Before writes resume, rollback can restore the old connection and release. After any new writes, fence both sides and reconcile changes first. Never switch back to a stale database. Decommissioning the old cluster is a separate decision.

## Maintenance

Review PostgreSQL minor releases and base image updates regularly. Verify a usable encrypted off-host backup and test the proposed image on a restored copy before updating the pinned digest. Use the database Compose file for that maintenance window. Check server version, connections, storage, memory, logs, application health and backups afterwards. For major releases use a new volume and a tested logical migration or pg_upgrade. Never attach an existing data directory to a new major version.

The database dump contains private CMS data and application settings. Protect recovery keys independently. Back up original media, server configuration and deployment secrets separately.
