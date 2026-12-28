"""Issue a bounded read capability inside the disposable guest only."""
import os
import re
import subprocess
import sys

sys.path.insert(0, "/opt/solo-lab/tests")
from lab_guest import check_guest, need

sys.path.insert(0, "/opt/solo-lab/soak-reader")
from scripts.coolify_nodes import DOCKER, ENV, panel_id
from scripts.existing_common import lock, read, save
from scripts.operator_nodes import canonical_state


SOURCE = r"""
require '/var/www/html/vendor/autoload.php';
$app=require '/var/www/html/bootstrap/app.php';
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();
if (!instanceSettings()->is_api_enabled || config('constants.coolify.version') !== '4.7.13') exit(42);
$u=App\Models\User::where('email','owner@solo.test')->sole();
$name='lab-read-19';
if ($argv[1]==='prepare') {
    if ($u->tokens()->where('name',$name)->where('expires_at','>',now())->exists()) exit(43);
    echo $u->createToken($name,['read'],now()->addHours(5),0)->plainTextToken;
} else {
    [$id,$proof]=explode('|',trim(stream_get_contents(STDIN)));
    $row=$u->tokens()->where('name',$name)->whereKey($id)->sole();
    if (!hash_equals($row->token,hash('sha256',$proof)) || $row->abilities!==['read'] || (string)$row->team_id!=='0') exit(44);
    if ($argv[1]==='revoke') {
        if (!$row->delete() || $u->tokens()->whereKey($id)->exists()) exit(45);
    } else {
        $seconds=strtotime($row->expires_at)-time();
        if ($seconds>18001 || $seconds<($argv[1]==='preflight' ? 16200 : 60)) exit(46);
    }
    echo 'OK';
}
"""


def main(marker, mode):
    check_guest(marker)
    need(mode in ("prepare", "preflight", "finish", "revoke"), "read-only test token")
    state = canonical_state()
    with lock(state):
        path = state / "api-token"
        before = read(path, 512)
        need(read(state / "registrations.json"), "registration required")
        result = subprocess.run([*DOCKER, "exec", "-i", panel_id(), "php", "-r", SOURCE, mode],
                                input=before if mode != "prepare" else b"", capture_output=True, timeout=25, env=ENV)
        need(not result.returncode, "test token check " + str(result.returncode))
        if mode == "prepare":
            need(re.fullmatch(rb"[0-9]+\|[a-zA-Z0-9_-]{20,480}", result.stdout), "malformed read token")
            save(path, result.stdout, previous=before)
        else:
            need(result.stdout == b"OK", "test token scope")
    print("PASS", mode, "private read fixture")


if __name__ == "__main__":
    os.umask(0o077)
    main(*sys.argv[1:])
