"""Transfer a dedicated PostgreSQL 16 database without server roles or credentials."""
import os
import re
import resource
import subprocess

from scripts.existing_common import digest, require
from scripts.portable_model import LIMIT

ENV = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C", "DOCKER_HOST": "unix:///var/run/docker.sock"}


def run(*argv, data=b"", limit=2 << 20, timeout=40, failure="DOCKER_FAILED"):
    """Bound both sides of a local guest command. Never put a dump in the filesystem."""
    def cap():
        resource.setrlimit(resource.RLIMIT_FSIZE, (limit + 1, limit + 1))

    with os.fdopen(os.memfd_create("portable", os.MFD_CLOEXEC), "w+b") as out:
        result = subprocess.run(argv, input=data, stdout=out, stderr=subprocess.DEVNULL,
                                timeout=timeout, env=ENV, preexec_fn=cap)
        require(out.tell() <= limit, "TRANSFER_LIMIT")
        require(result.returncode == 0, failure)
        out.seek(0)
        return out.read()


class Database:
    def __init__(self, container):
        self.cmd = ("docker", "exec", "-i", "-u", "postgres", container,
                    "/usr/bin/env", "-i", "PATH=/usr/local/bin:/usr/bin:/bin", "LANG=C")
        self.connection = ("-w", "-h", "/var/run/postgresql", "-p", "5432", "-U", "postgres", "-d", "portable")

    def sql(self, statement):
        return run(*self.cmd, "psql", "-XAtq", "-v", "ON_ERROR_STOP=1", *self.connection, "-c", statement,
                   failure="POSTGRES_UNAVAILABLE").strip()

    def identity(self):
        key = self.sql("""SELECT system_identifier FROM pg_control_system()
                    WHERE inet_server_addr() IS NULL AND current_user='postgres'
                    AND current_database()='portable' AND current_setting('port')='5432'
                    AND current_setting('data_directory')='/var/lib/postgresql/data'
                    AND NOT EXISTS (SELECT FROM pg_authid WHERE rolname='postgres' AND rolpassword IS NOT NULL)
                    AND NOT EXISTS (SELECT FROM pg_hba_file_rules WHERE error IS NOT NULL OR
                         (type <> 'local' AND auth_method <> 'scram-sha-256'
                          AND NOT (auth_method='trust' AND address IN ('127.0.0.1','::1')
                                   AND netmask IN ('255.255.255.255','ffff:ffff:ffff:ffff:ffff:ffff:ffff:ffff'))))""")
        require(re.fullmatch(rb"[0-9]{16,20}", key), "DATABASE_LOCATION")
        return digest(key)

    def check(self):
        # Reject additional login paths and schema features outside this profile.
        ok = self.sql("""SELECT current_setting('server_version_num')::int / 10000 = 16
        AND pg_database_size(current_database()) <= 100663296
        AND NOT pg_is_in_recovery()
        AND NOT EXISTS (SELECT FROM pg_prepared_xacts)
        AND NOT EXISTS (SELECT FROM pg_subscription)
        AND NOT EXISTS (SELECT FROM pg_replication_slots)
        AND NOT EXISTS (SELECT FROM pg_publication)
        AND NOT EXISTS (SELECT FROM pg_auth_members m JOIN pg_roles r ON r.oid IN (m.member, m.roleid)
                        WHERE r.rolname='solo_app')
        AND NOT EXISTS (SELECT FROM pg_roles WHERE rolname NOT IN ('postgres','solo_app') AND rolcanlogin)
        AND NOT EXISTS (SELECT FROM pg_namespace WHERE nspname NOT IN ('public','information_schema')
                        AND nspname !~ '^pg_')
        AND NOT EXISTS (SELECT FROM pg_proc WHERE pronamespace='public'::regnamespace)
        AND NOT EXISTS (SELECT FROM pg_type WHERE typnamespace='public'::regnamespace AND typtype <> 'c'
                        AND typelem=0)
        AND NOT EXISTS (SELECT FROM pg_extension WHERE extname <> 'plpgsql')
        AND NOT EXISTS (SELECT FROM pg_largeobject_metadata)
        AND NOT EXISTS (SELECT FROM pg_class WHERE relnamespace='public'::regnamespace
             AND (relowner <> 'solo_app'::regrole OR relkind NOT IN ('r','i','S')
                  OR relpersistence <> 'p' OR relrowsecurity OR relacl IS NOT NULL))""")
        require(ok == b"t", "DATABASE_PROFILE")
        login = self.sql("""SELECT rolcanlogin FROM pg_roles WHERE rolname='solo_app'
                          AND NOT (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls)""")
        require(login in (b"t", b"f"), "DATABASE_ROLE")
        return login == b"t"

    def empty(self):
        return self.sql("SELECT count(*) FROM pg_class WHERE relnamespace='public'::regnamespace") == b"0"

    def idle(self):
        require(self.sql("""SELECT count(*) FROM pg_stat_activity WHERE datname=current_database()
                         AND pid<>pg_backend_pid() AND backend_type='client backend'""") == b"0",
                "DATABASE_BUSY")

    def close(self):
        self.sql("ALTER ROLE solo_app NOLOGIN")
        self.sql("""SELECT pg_terminate_backend(pid, 5000) FROM pg_stat_activity
                 WHERE usename='solo_app' AND datname=current_database()""")
        require(not self.check(), "DATABASE_ROLE")
        self.idle()

    def open(self):
        self.idle()
        self.sql("ALTER ROLE solo_app LOGIN")
        require(self.check(), "DATABASE_ROLE")

    def dump(self, fmt):
        self.idle()
        content = run(*self.cmd, "pg_dump", *self.connection, "--format=" + fmt,
                      "--no-privileges", "--no-owner", "--lock-wait-timeout=5s",
                      limit=LIMIT, timeout=180, failure="DUMP_FAILED")
        require(content, "EMPTY_DUMP")
        self.idle()
        return content

    def signature(self):
        # Compare the rendered COPY rows, schema, constraints and sequence values.
        # Recent pg_dump versions add a random psql guard. Never execute this text.
        plain = self.dump("plain")
        guards = re.findall(rb"(?m)^\\(?:un)?restrict ([A-Za-z0-9]+)$", plain)
        require(len(guards) == 2 and guards[0] == guards[1], "PG_DUMP_FORMAT")
        return digest(re.sub(rb"(?m)^\\((?:un)?restrict) [A-Za-z0-9]+$", rb"\\\1", plain))

    def import_dump(self, raw, expected):
        require(raw.startswith(b"PGDMP") and len(raw) <= LIMIT, "DUMP_FORMAT")
        require(not self.check(), "DATABASE_NOT_FENCED")
        self.idle()
        if self.empty():
            run(*self.cmd, "pg_restore", *self.connection, "--no-owner", "--no-privileges",
                "--single-transaction", "--exit-on-error", "--role=solo_app", data=raw,
                timeout=240, failure="RESTORE_FAILED")
        require(not self.check() and not self.empty() and self.signature() == expected, "DATABASE_MISMATCH")
