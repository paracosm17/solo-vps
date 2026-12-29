"""Verify the built-in Coolify charts through the native model and a fresh export."""
from contextlib import closing
from datetime import datetime
import math
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import tempfile
import time

from scripts import chart_history as history
from scripts.existing_common import decode, require

DOCKER = ["/usr/bin/docker", "--host", "unix:///var/run/docker.sock"]
ENV = {"HOME": "/nonexistent", "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}

SAMPLE = rb"""<?php
chdir('/var/www/html');
require 'vendor/autoload.php';
$app=require 'bootstrap/app.php';
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();
try {
    if (!in_array(config('constants.coolify.version'), ['4.7.10','4.7.11','4.7.13'], true)) exit(2);
    $server=App\Models\Server::whereKey(0)->where('team_id',0)->where('ip','host.docker.internal')->sole();
    $settings=$server->settings;
    if (!$settings->is_metrics_enabled) { echo '{"enabled":false}'; exit(0); }
    if ($server->sentinelStatus()!=='in_sync'
        || !App\Models\ServerSetting::isValidSentinelToken($settings->sentinel_token)) exit(2);
    $server->prefetchMetrics(['cpu','memory','disk','load','network'],5);
    echo json_encode(['enabled'=>true,'cpu'=>$server->getCpuMetrics(5),
        'ram'=>$server->getMemoryMetrics(5),'seconds'=>(int)$settings->sentinel_metrics_refresh_rate_seconds,
        'days'=>(int)$settings->sentinel_metrics_history_days],JSON_THROW_ON_ERROR);
} catch (Throwable $failure) { exit(2); }
"""


def docker(*args, source=None):
    r = subprocess.run([*DOCKER, *args], input=source, capture_output=True, env=ENV, timeout=90)
    require(not r.returncode and len(r.stdout) <= 131072, "NATIVE_UNAVAILABLE")
    return r.stdout


def identities():
    rows = docker("inspect", "--type=container", "--format",
                  "{{.Id}} {{.State.StartedAt}} {{.RestartCount}} {{.State.Health.Status}}",
                  "coolify", "coolify-sentinel").decode("ascii").splitlines()
    require(len(rows) == 2 and all(re.fullmatch("[a-f0-9]{64} [0-9:T.Z-]+ [0-9]+ healthy", line)
                                   for line in rows), "CHECK_SENTINEL")
    return rows


def values(rows, started, stamp):
    require(type(rows) is list and len(rows) <= 512, "CHECK_NATIVE_VALUES")
    result = {}
    for pair in rows:
        require(type(pair) is list and len(pair) == 2, "CHECK_NATIVE_VALUES")
        ts, percent = pair
        require(type(ts) is int and type(percent) in (int, float) and 0 <= percent <= 100
                and ts <= stamp + history.MAX_SKEW and ts not in result, "CHECK_NATIVE_VALUES")
        result[ts] = percent
    return {k: v for k, v in result.items() if k >= started}


def read(expected):
    require(identities() == expected, "CONTAINER_CHANGED")
    data = decode(docker("exec", "-i", expected[0].split()[0], "php", "-d", "display_errors=0",
                         "-d", "log_errors=0", source=SAMPLE))
    require(data["enabled"] is True, "HISTORY_DISABLED")
    require(data["seconds"] == 10 and data["days"] == 7, "CHECK_CUSTOM_SETTINGS")
    started = int(datetime.fromisoformat(expected[1].split()[1]).timestamp() * 1000)
    stamp = time.time_ns() // 1_000_000
    cpu = values(data["cpu"], started, stamp)
    ram = values(data["ram"], started, stamp)
    pairs = {t: (cpu[t], ram[t]) for t in cpu.keys() & ram.keys()}
    require(len(pairs) >= 3 and stamp - max(pairs) <= history.MAX_AGE, "WAIT_FOR_SAMPLES")
    require(identities() == expected, "CONTAINER_CHANGED")
    return pairs


def local():
    require(os.geteuid() == 0, "ROOT_REQUIRED")
    initial = identities()
    first = read(initial)
    time.sleep(25)
    second = read(initial)
    common = first.keys() & second.keys()
    require(common and all(first[t] == second[t] for t in common) and max(second) > max(first),
            "CHECK_PROGRESS")
    with tempfile.TemporaryDirectory(dir="/run") as stage:
        archive = Path(stage) / "history.sqlite"
        proof = history.project(history.LIVE, archive)
        with closing(sqlite3.connect(archive.as_uri() + "?immutable=1&mode=ro", uri=True)) as db:
            for t, pair in second.items():
                row = db.execute("SELECT percent,used_percent FROM cpu_usage JOIN memory_usage USING(time) "
                                 "WHERE time=?", (t,)).fetchone()
                require(row and all(math.isclose(a, b, abs_tol=1e-5) for a, b in zip(pair, row, strict=True)),
                        "CHART_MISMATCH")
    require(identities() == initial, "CONTAINER_CHANGED")
    return dict(reason_code="LOCAL_CHARTS", changes=0, live_probe=True, first=len(first), second=len(second),
                matched=len(second), archive_pairs=proof.pairs, step_seconds=10, history_days=7, offsite="UNCHECKED")
