# Migration runbook

## Authorities

| Schema | Owner | Applied by |
| --- | --- | --- |
| `core` | Alembic (`backend/alembic/versions`, head `0028_project_archive`) | `deploy.sh` step 1 (`alembic upgrade head`) |
| `auth` | Prisma (`frontend/prisma/migrations`) | `deploy.sh` step 2 (`prisma migrate deploy`) |

Alembic alone does not create `auth."user"`; Prisma alone does not create `core`.
Both must run, in that order, before the application starts.

## Decision tree after a failed deploy

1. **Migration succeeded, application failed** → roll back the *image* to the
   previous digest. The schema is compatible because the previous release already
   ran against it.
2. **Migration failed midway** → do **not** roll back the image and do not reverse
   migrations blindly. Read the first error, repair forward with a new migration,
   and only then redeploy.
3. **Destructive migration already applied** (column/table dropped) → application
   rollback is invalid; restore the pre-migration backup into a *disposable*
   database, verify it, and treat promotion as a planned operation with approval.
4. **Data corruption** → restore from the encrypted backup into a disposable
   database, verify through the application, then plan the swap. Never restore
   over the deployed database.

## Commands

```bash
# verify head before deploying
docker compose -f infra/docker/compose.production.yml --env-file infra/docker/runtime.env \
  run --rm api python -m alembic current

# restore into a disposable database only
TARGET_DB=vividgen_restore_check \
I_UNDERSTAND_THIS_IS_A_DISPOSABLE_DATABASE=1 \
BACKUP_FILE=var/backups/postgres/vividgen-<stamp>.sql.gz.gpg \
bash infra/scripts/restore/restore.sh
```
