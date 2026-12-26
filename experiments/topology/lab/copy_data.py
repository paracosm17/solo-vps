"""Synthetic application and panel checkpoint. Restore into isolated disposable DBs."""
import hashlib
import io
import subprocess as sp
import tempfile
import tarfile

import pair
from scripts.solo_lab_platform import EXPORTS, check_export

require = pair.lab.require
PRIVATE = pair.HOME / "copy.agekey"
ARCHIVE = pair.HOME / "copy.age"
FOLDER = "/opt/solo-lab/export-4.7.10"


def prod(cmd, data=b""):
    return pair.invoke("prod", cmd, data).stdout


def inspect_copy():
    data = sp.run(["age", "-d", "-i", PRIVATE, ARCHIVE], check=True, capture_output=True).stdout
    digest = check_export(data, "4.7.10")
    require(prod("sudo -n sha256sum /opt/solo-lab/uploads/canary").decode().split()[0] == digest,
            "file drift")
    return data, digest


def backup():
    pair.fixture("probe")
    if not ARCHIVE.exists():
        if pair.invoke("prod", "sudo -n test -d " + FOLDER, check=False).returncode:
            pair.fixture("backup")
        data = prod("sudo -n tar -cf - -C " + FOLDER + " " + " ".join(EXPORTS))
        check_export(data, "4.7.10")
        if not PRIVATE.exists():
            sp.run(["age-keygen", "-o", PRIVATE], check=True, capture_output=True)
        public = pair.lab.output("age-keygen", "-y", PRIVATE)
        with tempfile.TemporaryDirectory(dir=pair.HOME) as staging:
            part = pair.Path(staging) / "copy"
            with part.open("xb") as stream:
                sp.run(["age", "-r", public], input=data, stdout=stream, check=True)
            part.replace(ARCHIVE)
        require(inspect_copy()[0] == data, "decryption mismatch")
    print("PASS verified encrypted external copy")
    restore()


def restore(*, recovery_set=None, witness=None):
    if recovery_set is None:
        require(witness is None, "unexpected recovery witness")
        data, digest = inspect_copy()
    else:
        data = recovery_set
        digest = check_export(data, "4.7.10")
        require(pair.re.fullmatch("[a-f0-9]{64}", witness), "expected recovery witness")
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as tar:
        def read(name):
            return tar.extractfile(name).read()
        out = prod("sudo -n sh -ec 'umask 077; dir=$(mktemp -d); cat > \"$dir/file\"; "
                   "sha256sum \"$dir/file\"; unlink \"$dir/file\"; rmdir \"$dir\"'", read("canary"))
        require(out.decode().split()[0] == digest, "restored file")
        image = prod("sudo -n docker inspect --format '{{.Image}}' coolify-db").decode().strip()
        require(pair.re.fullmatch("sha256:[a-f0-9]{64}", image), "unexpected database image")
        for filename in ("app.dump", "coolify-db.dump"):
            container = prod("sudo -n docker run -d --rm --network none "
                             "--tmpfs /var/lib/postgresql/data:rw,nosuid,nodev,size=512m "
                             "-v /opt/solo-lab/pg-secret:/run/pg:ro "
                             "-e POSTGRES_PASSWORD_FILE=/run/pg " + image).decode().strip()
            require(pair.re.fullmatch("[a-f0-9]{64}", container), "database id")
            try:
                db = "sudo -n docker exec -i " + container + " "
                prod("timeout 90 sh -c 'until " + db +
                     "pg_isready -U postgres -h 127.0.0.1; do sleep 1; done'")
                prod(db + "pg_restore --exit-on-error --no-owner --no-acl -U postgres -d postgres", read(filename))
                query = "SELECT n FROM lab_data ORDER BY n" if filename == "app.dump" else (
                    "SELECT (SELECT count(*) FROM users),(SELECT count(*) FROM teams),(SELECT count(*) FROM migrations)")
                rows = prod(db + 'psql -XAt -v ON_ERROR_STOP=1 -U postgres -c "' + query + '"').decode().strip()
                expected = ("\n".join(map(str, range(1, 43))) if filename == "app.dump"
                            else read("counts").decode().strip())
                require(rows == expected, "restored rows")
                if filename == "app.dump" and witness:
                    proof = prod(db + 'psql -XAt -v ON_ERROR_STOP=1 -U postgres '
                                 '-c "SELECT marker FROM p4_proof ORDER BY marker"')
                    require(hashlib.sha256(proof).hexdigest() == witness, "restored witness")
            finally:
                prod("sudo -n docker stop " + container)
    print("PASS restored 42 rows, panel counts and original file outside the live workload")


def tls(node, *, panel=False, denied=False):
    name = "panel.solo.test" if panel else "app.solo.test"
    path = "/api/health" if panel else "/canary"
    ca = pair.HOME / "certificate.crt"
    cert = prod("sudo -n cat /opt/solo-lab/ca.crt")
    if not ca.exists():
        ca.write_bytes(cert)
    require(ca.read_bytes() == cert, "CA drift")
    result = sp.run(["curl", "-qfsS", "--noproxy", "*", "--max-time", "5", "--cacert", ca,
                     "--connect-to", name + ":443:127.0.0.1:" + str(pair.port(node, True)),
                     "https://" + name + path], capture_output=True)
    if denied:
        require(result.returncode in (7, 28, 35, 52, 56) and not result.stdout, "expected transport denial")
    else:
        require(result.returncode == 0 and result.stdout, "TLS health")
        if not panel:
            require(hashlib.sha256(result.stdout).hexdigest() == inspect_copy()[1], "wrong canary")
    print("PASS", node, "denied" if denied else "verified TLS", "panel" if panel else "app")


if __name__ == "__main__":
    backup()
    tls("prod")
    tls("prod", panel=True)
