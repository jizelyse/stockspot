# Upgrading a running StockSpot VM to v2 (forecasting)

An existing database volume is **not** re-initialised, so the new SQL and user must be applied once by hand.
Run on the VM (SSH in first). Do this only when you are happy to change the live demo.

```bash
cd ~/stockspot
git fetch origin && git reset --hard origin/main          # pull v2 (the server only pulls; push from your laptop)

# 1. add the two new secrets to .env (keep the file private)
printf "FORECAST_DB_PASS=%s\nFORECAST_TOKEN=%s\n" "$(openssl rand -hex 16)" "$(openssl rand -hex 24)" >> .env

# 2. recreate the stack (db is recreated to mount the new files; the data volume is kept)
docker compose -f docker-compose.prod.yml up -d --build

# 3. create the read-only user, and (optional) load the SYNTHETIC history for the demo
docker compose -f docker-compose.prod.yml exec db sh /docker-entrypoint-initdb.d/04-forecast-user.sh
docker compose -f docker-compose.prod.yml exec -T db sh -c 'mariadb -uroot -p"$MARIADB_ROOT_PASSWORD" stockspot < /docker-entrypoint-initdb.d/03-demo-history.sql'

# 4. check
docker compose -f docker-compose.prod.yml ps               # 4 services, all healthy
free -m                                                     # confirm memory headroom on the 1 GB VM
```
Take a backup first: `./docker/backup.sh`. Do not load the synthetic history into a database that holds the owner's real data.
