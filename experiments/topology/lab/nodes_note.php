<?php
// Test-only native Livewire form exercise. Requires the disposable fixture owner.
require '/var/www/html/vendor/autoload.php';
$app = require '/var/www/html/bootstrap/app.php';
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();

use Illuminate\Support\Facades\DB;
use App\Models\Server;
use App\Models\ServerSetting;

$owner = App\Models\User::where('email', 'owner@solo.test')->sole();
auth()->login($owner);
session(['currentTeam' => App\Models\Team::findOrFail(0)]);
if (config('constants.coolify.version') !== '4.7.13' || instanceSettings()->is_api_enabled) exit(20);

function sameFields($before, $after, $allowed) {
    if (array_diff_key($before, array_flip($allowed)) !== array_diff_key($after, array_flip($allowed))) {
        throw new Exception('unrelated fields changed');
    }
}

function descriptionOnly($original, $text, $commit) {
    DB::beginTransaction();
    try {
        DB::statement("SET LOCAL lock_timeout = '2s'");
        $s = Server::whereKey(0)->where('team_id', 0)->where('ip', 'host.docker.internal')
            ->lockForUpdate()->sole();
        $settings = ServerSetting::where('server_id', 0)->lockForUpdate()->sole();
        if ($s->description !== $original || !ServerSetting::isValidSentinelToken($settings->sentinel_token)) {
            throw new Exception('initial state mismatch');
        }
        $before = $s->getRawOriginal();
        $config = $settings->getRawOriginal();
        $form = app(App\Livewire\Server\Show::class);
        $form->mount($s->uuid);
        $form->validationLogs = $s->validation_logs;
        $form->description = $text;
        $form->submit();
        $updated = $s->fresh();
        sameFields($before, $updated->getRawOriginal(), ['updated_at', 'description']);
        sameFields($config, $settings->fresh()->getRawOriginal(), ['updated_at']);
        if ($updated->description !== $text) throw new Exception('description rejected');
        if ($commit) DB::commit(); else DB::rollBack();
    } catch (Throwable $error) {
        DB::rollBack();
        throw $error;
    }
}
$old = Server::findOrFail(0)->description;
$label = "Вход - только трафик. Узел - приложения и Coolify. ".($old ?? '');
foreach ([false, true] as $commit) {
    descriptionOnly($old, $label, $commit);
    if (Server::findOrFail(0)->description !== ($commit ? $label : $old)) exit(21);
}
descriptionOnly($label, $old, true);
if (Server::findOrFail(0)->description !== $old || instanceSettings()->is_api_enabled) exit(22);
echo "PASS description preview, change and restore\n";
