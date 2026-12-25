# Back up, restore and split-ids in Docker

For the quickstart stack. Run these with `docker compose` from the repository folder. They have been tested on Linux only.

## Back up

This stops Knotlore and **overwrites any earlier backup** in `$HOME/knotlore-backup`:

```bash
docker compose stop -t 60
mkdir -p "$HOME/knotlore-backup"
docker compose run --rm --no-deps --user root -v "$HOME/knotlore-backup:/backup" --entrypoint tar backend -czf /backup/knotlore-data.tar.gz -C /data .
docker compose run --rm --no-deps --user root -v "$HOME/knotlore-backup:/backup" --entrypoint tar neo4j -czf /backup/neo4j-data.tar.gz -C /data .
```

Run these one at a time. **If any of them prints an error, don't use this backup and don't go on to `split-ids`:** the two archives may not match.

The two archives belong together: keep and restore them as a pair. The backup holds your rule configs and any plugin credentials, so keep it private and out of the repository.

Then start Knotlore again with `docker compose up -d`, unless you are going on to `split-ids`.

## Split shared ids

Folders added by an earlier version that have files at the same relative paths share nodes in the graph. `split-ids` lists them, and gives one of them ids of its own.

Every folder must first have completed a run from the app. Then back up as above, and leave Knotlore stopped:

```bash
docker compose up -d --wait neo4j
docker compose run --rm --no-deps backend python cli.py split-ids --db /data/knotlore.sqlite3                                # list them
docker compose run --rm --no-deps backend python cli.py split-ids --db /data/knotlore.sqlite3 --instance <id>                # what would change
docker compose run --rm --no-deps backend python cli.py split-ids --db /data/knotlore.sqlite3 --instance <id> --apply
docker compose up -d
```

Then run each of the folders that shared ids again from the app.

## Restore

This **replaces everything** in both volumes with the backup:

```bash
docker compose stop -t 60
docker compose run --rm --no-deps --user root -v "$HOME/knotlore-backup:/backup" --entrypoint sh backend -c 'tar -tzf /backup/knotlore-data.tar.gz >/dev/null && find /data -mindepth 1 -delete && tar -xzpf /backup/knotlore-data.tar.gz -C /data'
docker compose run --rm --no-deps --user root -v "$HOME/knotlore-backup:/backup" --entrypoint sh neo4j -c 'tar -tzf /backup/neo4j-data.tar.gz >/dev/null && find /data -mindepth 1 -delete && tar -xzpf /backup/neo4j-data.tar.gz -C /data'
docker compose up -d
```

Run these one at a time. **If either restore command prints an error, stop and don't start Knotlore:** the database and the graph may be out of step.
