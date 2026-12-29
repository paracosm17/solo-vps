#!/usr/bin/env python3
"""Set the initial server name and seed local chart collection before onboarding."""
from __future__ import annotations

import argparse
import base64
import json
import re
import subprocess


def desired_name(server: dict, admin_user: str, hostname: str) -> str:
    if len(hostname) > 253 or any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in hostname.split('.')):
        raise ValueError("Invalid configured hostname")
    if (server.get('id'), server.get('team_id'), server.get('ip'), server.get('user')) != (0, 0, 'host.docker.internal', admin_user):
        raise ValueError("Unexpected built-in server identity")
    name = server.get('name')
    if not isinstance(name, str) or not name:
        raise ValueError("Missing server display name")
    return hostname if name == 'localhost' else name


def execute(docker: str, admin_user: str, hostname: str, *, initialize_history: bool = False) -> dict:
    # Validate before invoking the platform, including safe argument transport.
    desired_name(dict(id=0, team_id=0, ip='host.docker.internal', user=admin_user, name='localhost'), admin_user, hostname)
    payload = base64.b64encode(json.dumps(dict(admin_user=admin_user, hostname=hostname,
                                               initialize_history=initialize_history)).encode()).decode()
    php = r'''<?php
require '/var/www/html/vendor/autoload.php';
$app=require '/var/www/html/bootstrap/app.php';
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();
try {
    $input=json_decode(base64_decode('__PAYLOAD__'),true,512,JSON_THROW_ON_ERROR);
    $result=Illuminate\Support\Facades\DB::transaction(function () use ($input) {
        $servers=App\Models\Server::where('id',0)->lockForUpdate()->get();
        if ($servers->count()!==1) throw new RuntimeException('Missing built-in server');
        $server=$servers->first();
        if ($server->id!==0 || $server->team_id!==0 || $server->ip!=='host.docker.internal' || $server->user!==$input['admin_user']) throw new RuntimeException('Unexpected built-in server');
        $changed=$server->name==='localhost' && $server->name!==$input['hostname'];
        if ($changed) { $server->name=$input['hostname']; $server->save(); }
        // The initial seeder can start a provisional agent. The owner's later HTTPS
        // onboarding starts Sentinel with these defaults. Do not queue a second start.
        $seeded=false;
        $defaults=false;
        if ($input['initialize_history'] === true && !App\Models\User::exists()) {
            $settings=App\Models\ServerSetting::where('server_id',0)->lockForUpdate()->sole();
            if (!in_array($settings->is_metrics_enabled,[true,false,0,1],true)
                || (int)$settings->sentinel_metrics_refresh_rate_seconds!==10
                || (int)$settings->sentinel_metrics_history_days!==7) {
                throw new RuntimeException('Unexpected chart defaults');
            }
            if (!$settings->is_metrics_enabled) {
                $settings->is_metrics_enabled=true;
                if (!$settings->saveQuietly() || !$settings->refresh()->is_metrics_enabled) {
                    throw new RuntimeException('Chart initialization failed');
                }
                $seeded=true;
            }
            $defaults=true;
        }
        return ['changed'=>$changed || $seeded,'history_seeded'=>$seeded,'initial_history'=>$defaults];
    });
    echo 'SOLO_VPS_SERVER_NAME:'.json_encode($result);
} catch (Throwable $error) { fwrite(STDERR,"Server name initialization failed; details suppressed\n"); exit(2); }
'''.replace('__PAYLOAD__', payload)
    result = subprocess.run([docker, '--host', 'unix:///var/run/docker.sock', 'exec', '-i', 'coolify', 'php'],
                            env={'PATH': '/usr/bin:/bin', 'HOME': '/nonexistent', 'LANG': 'C.UTF-8'},
                            input=php, text=True, capture_output=True, timeout=120)
    marker = 'SOLO_VPS_SERVER_NAME:'
    if result.returncode or marker not in result.stdout:
        raise ValueError('Native server name initialization failed; inspect private platform logs')
    output = json.loads(result.stdout.split(marker, 1)[1])
    if (not isinstance(output, dict) or type(output.get('changed')) is not bool
            or type(output.get('history_seeded')) is not bool or type(output.get('initial_history')) is not bool
            or output['initial_history'] and not initialize_history
            or output['history_seeded'] and not (output['initial_history'] and output['changed'])):
        raise ValueError('Missing native name evidence')
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--docker', default='/usr/bin/docker')
    parser.add_argument('--admin-user', required=True)
    parser.add_argument('--hostname', required=True)
    parser.add_argument('--initialize-history', action='store_true')
    args = parser.parse_args()
    try:
        print(json.dumps(execute(args.docker, args.admin_user, args.hostname,
                                 initialize_history=args.initialize_history)))
    except (ValueError, subprocess.TimeoutExpired) as error:
        print(json.dumps({'error': str(error)}))
        return 2
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
