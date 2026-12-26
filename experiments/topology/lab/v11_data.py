"""Round trip synthetic data through a controller-local restic repo with no delivery clients."""
import json
import os
from pathlib import Path
import re
import subprocess as sp
import tempfile

from v11_routes import P, run, need, p
from scripts.existing_common import save, digest


def round_trip():
    run(P, """if test -d datasets; then
  test -d isolated
  previous=$(mktemp -d -p . old-round.XXXXXXXX)
  mv datasets isolated "$previous/"
else
  docker exec solo-lab-db psql -X -U postgres -v ON_ERROR_STOP=1 -c \
    'CREATE ROLE lab_reader NOLOGIN; GRANT SELECT ON lab_data TO lab_reader;'
fi
mkdir -m700 datasets
cd datasets
cp ../tls/renewed.crt ../tls/renewed.key .
cp /opt/solo-lab/uploads/canary .
sqlite3 state.sqlite "CREATE TABLE state(k TEXT PRIMARY KEY,v INTEGER);
 INSERT INTO state VALUES ('revoked',1);"
sqlite3 state.sqlite '.backup audit.db'
unlink state.sqlite
docker exec solo-lab-db pg_dumpall -U postgres --roles-only --no-role-passwords |
  grep -E '^(CREATE|ALTER) ROLE lab_reader[ ;]' >roles.sql
grep -Eq '^CREATE ROLE lab_reader;' roles.sql
docker exec solo-lab-db pg_dump -Fc -U postgres postgres >app.dump
image=$(docker inspect -f '{{.Image}}' coolify-redis)
docker run --name lab11-db -d --rm --network none "$image"
trap 'docker stop lab11-db >/dev/null' EXIT
sleep 2
docker exec lab11-db redis-cli set generation 42
docker exec lab11-db redis-cli save
docker cp lab11-db:/data/dump.rdb dump.rdb
sha256sum app.dump roles.sql audit.db dump.rdb canary renewed.key renewed.crt > manifest""")
    raw = run(P, "tar -C datasets -cf - .")
    root = Path(tempfile.mkdtemp(dir=p.HOME))
    key = root/"key"
    save(key, os.urandom(32).hex().encode())
    repo = ["restic", "--no-cache", "-p", key, "-r", root/"repo"]
    p.lab.run(*repo, "init", capture_output=True)
    p.lab.run(*repo, "backup", "--stdin", "--stdin-filename", "data.tar", input=raw, capture_output=True)
    row, = json.loads(sp.check_output([*repo, "snapshots", "--json"]))
    need(re.fullmatch("[a-f0-9]{64}", row["id"]), "snapshot")
    restored = sp.check_output([*repo, "dump", row["id"], "/data.tar"])
    need(digest(restored) == digest(raw), "bytes")
    run(P, """mkdir -m700 isolated
cd isolated
tar xf -
sha256sum -c --strict manifest
cmp -s <(openssl x509 -in renewed.crt -pubkey -noout) <(openssl pkey -in renewed.key -pubout)
openssl verify -CAfile ../ca.crt -verify_hostname hub.solo.test renewed.crt
cmp canary /opt/solo-lab/uploads/canary
test "$(sqlite3 audit.db 'PRAGMA integrity_check;')" = ok
test "$(sqlite3 audit.db 'SELECT v FROM state;')" = 1
mkdir redis
cp dump.rdb redis/
docker run -d --rm --network none --name lab11-redis -v "$PWD/redis:/data" "$(docker inspect -f '{{.Image}}' coolify-redis)"
trap 'docker stop lab11-redis >/dev/null; docker stop lab11-postgres >/dev/null || :' EXIT
docker run -d --rm --network none --name lab11-postgres --tmpfs /var/lib/postgresql/data:rw,nosuid,nodev,size=256m \
 -v /opt/solo-lab/pg-secret:/run/pg:ro -e POSTGRES_PASSWORD_FILE=/run/pg "$(docker inspect -f '{{.Image}}' solo-lab-db)"
timeout 60 sh -c 'until docker exec lab11-postgres pg_isready -h 127.0.0.1 -U postgres; do sleep 1; done'
test "$(docker exec lab11-redis redis-cli get generation)" = 42
read_lab_database() { docker exec -i lab11-postgres psql -XAt -v ON_ERROR_STOP=1 -U postgres; }
read_lab_database < roles.sql
docker exec -i lab11-postgres pg_restore --exit-on-error -U postgres -d postgres <app.dump
test "$(echo 'SET ROLE lab_reader; SELECT count(*) FROM lab_data;'|read_lab_database|tail -1)" = 42
test "$(echo 'SET ROLE lab_reader; SELECT n FROM lab_data ORDER BY n;'|read_lab_database|tail -n +2)" = "$(seq 1 42)"
test "$(echo "SELECT NOT (rolcanlogin OR rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls OR has_table_privilege('lab_reader','lab_data','INSERT,UPDATE,DELETE,TRUNCATE')) FROM pg_roles WHERE rolname='lab_reader'"|read_lab_database)" = t
echo 'BEGIN; INSERT INTO lab_data VALUES (43); COMMIT;'|read_lab_database
test "$(echo 'SELECT count(*) FROM lab_data WHERE n=43;'|read_lab_database)" = 1
test "$(docker exec solo-lab-db psql -XAt -U postgres -c 'SELECT count(*) FROM lab_data')" = 42
for instance in lab11-redis lab11-postgres; do
  test "$(docker inspect -f '{{.HostConfig.NetworkMode}}' "$instance")" = none
done""", restored)
    print("PASS roles, PG dump, transaction and reconnect, separate Redis RDB, SQLite, file, TLS, exact restic snapshot")


if __name__ == "__main__":
    round_trip()
