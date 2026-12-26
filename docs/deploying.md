# Deploying to production

This project provides a `docker-compose.production.yml` for easy deployment to production environments.

The database runs independently of web deployments. Keep the current database connection until a restore and cutover have been verified. The application supports an external PostgreSQL connection or the [separate PostgreSQL 18 project](postgres.md).

Docker Compose 2.23.1 or newer is required for the inline schedule. The web service and one Supercronic scheduler share an image. Redis remains the application cache. The scheduler runs `python /app/manage.py refresh_lastfm` every minute. A failed run writes a sanitized error to the container log. A lock prevents concurrent polls. Check the widget and API freshness in addition to container status.


## First deployment

1. Provision a Linux server and complete initial setup.
   - I followed this guide: [Initial Server Setup with Ubuntu](https://www.digitalocean.com/community/tutorials/initial-server-setup-with-ubuntu)
2. Install [Docker Engine](https://docs.docker.com/engine/install/ubuntu/)
3. Clone the repository:
   ```shell
   $ git clone git@github.com:bozbalci/bozbalci-blog.git
   ```
4. Place production secrets into `.envs/.production/`
   - If you set up `fab` locally, and if you have the `.production` directory locally, then you can run `fab push-prod-envfiles`.
5. Build the application stack:
   ```shell
   $ docker compose -f docker-compose.production.yml build
   ```
6. Run it:
   ```shell
   $ docker compose -f docker-compose.production.yml up -d
   ```

If you need to run database migrations, you can either run them on the server using the following command:

```shell
$ docker compose -f docker-compose.production.yml run --rm django python manage.py migrate
```

or from your machine using `fab migrate`.

### Surviving reboots

See: [https://cookiecutter-django.readthedocs.io/en/latest/3-deployment/deployment-with-docker.html#example-supervisor](https://cookiecutter-django.readthedocs.io/en/latest/3-deployment/deployment-with-docker.html#example-supervisor)

This project is provided with a Supervisor config.

```shell
$ sudo apt install supervisor
$ sudo cp compose/production/supervisord.conf /etc/supervisor/conf.d/notcms.conf
$ sudo supervisorctl reread
$ sudo supervisorctl update
$ sudo supervisorctl start notcms
# For status check:
$ sudo supervisorctl status
```

## Transition from Celery

Before the first deployment, pause beat, drain active jobs, then stop the old worker and Flower. Confirm no other producer needs Celery. Remove the retired dashboard route and coordinate its DNS and monitoring separately. Run a single scheduler. Do not run both polling systems concurrently. Keep the old database tables for rollback. This release does not remove them or require a schema migration.

The production workflow removes orphaned containers. Never put PostgreSQL under the app Compose project name or use the app deploy command to upgrade PostgreSQL. Keep the current app image and an independent restore point. Coordinate the first rollout before merging because pushes to master trigger deployment.

## Subsequent deployments

This project is configured to automatically deploy from GitHub actions, assuming you've added the following secrets:

- SSH_HOST
- SSH_USER
- SSH_KEY

### Dependency upgrades

Every push to `master` starts the deployment workflow. It replaces the running
containers without running database migrations. Before merging a Django or
Wagtail upgrade, verify a recent database backup and rehearse the migration
on a staging copy using the new image.

```sh
docker compose -f docker-compose.production.yml run --rm django python manage.py migrate --plan
```

Schedule a maintenance window if the old and new versions require different
schemas. Run the migration command above under "First deployment" with the
new image before reopening traffic. Confirm that `migrate --check` succeeds,
then check `/api/v2/health`, the homepage, and the CMS.
