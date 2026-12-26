<?php
// Exercise the real connection helper with the real pin and an isolated alternate port.
require '/var/www/html/vendor/autoload.php';
$app = require '/var/www/html/bootstrap/app.php';
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();
use App\Helpers\SshMultiplexingHelper as Ssh;
use App\Models\Server;
use Illuminate\Support\Facades\DB;

auth()->login(App\Models\User::where('email', 'owner@solo.test')->sole());
session(['currentTeam' => App\Models\Team::findOrFail(0)]);
$s = Server::where('team_id', 0)->where('ip', '192.168.247.1')->where('name', 'apps')->sole();
if (Ssh::hostKeyCheckingMode($s) !== 'enforce' || !$s->settings->ssh_host_key || $s->port != 22) exit(2);
$pin = $s->settings->ssh_host_key;
$refused = false;
DB::beginTransaction();
try {
    $s->port = 2222; // Only this in-memory instance. The panel record remains on 22.
    instant_remote_process(['true'], $s, disableMultiplexing: true, maxAttempts: 1);
} catch (Throwable $error) {
    $refused = $error->getMessage() === Ssh::HOST_KEY_CHANGED_MESSAGE
        || Ssh::isHostKeyMismatch($error->getMessage());
} finally {
    DB::rollBack();
}
if (!$refused || $s->fresh()->port != 22 || $s->fresh()->settings->ssh_host_key !== $pin) exit(3);
echo "PASS native mismatch\n";
