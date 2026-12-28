<?php
// The marked lab driver checks its guest, registry and pins before docker exec.
// Verify the team owner's actual server links. Never return rendered HTML.
use App\Models\Server;
use App\Models\Team;
use App\Models\User;
use Illuminate\Support\Facades\DB;
use Livewire\Livewire;

require '/var/www/html/vendor/autoload.php';
$app = require '/var/www/html/bootstrap/app.php';
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();

function checkCard(bool $ok, string $failure): void {
    if (!$ok) {
        throw new RuntimeException($failure);
    }
}

function linkedNames(string $component, $servers): void {
    $html = Livewire::mount($component);
    $document = new DOMDocument();
    checkCard($document->loadHTML($html, LIBXML_NONET | LIBXML_NOERROR | LIBXML_NOWARNING), 'html');
    $links = [];
    foreach ($document->getElementsByTagName('a') as $anchor) {
        $href = $anchor->getAttribute('href');
        $links[$href][] = trim(preg_replace('/\s+/', ' ', $anchor->textContent));
    }
    foreach ($servers as $server) {
        $href = route('server.show', ['server_uuid' => $server->uuid]);
        $name = preg_quote($server->name, '~');
        $matches = array_filter($links[$href] ?? [],
            fn ($text) => preg_match('~(?:^|\s)'.$name.'(?:$|\s)~u', $text) === 1);
        checkCard(count($matches) >= 1, 'missing named server link');
    }
}

ob_start();
$phase = 'owner';
$ok = false;
DB::beginTransaction();
try {
    DB::statement('SET TRANSACTION READ ONLY');
    DB::statement("SET LOCAL statement_timeout = '5s'");
    checkCard(config('constants.coolify.version') === '4.7.13', 'version');
    auth()->setUser(User::where('email', 'owner@solo.test')->sole());
    session(['currentTeam' => Team::findOrFail(0)]);
    $servers = Server::where('team_id', 0)->get();
    checkCard($servers->count() === 3 && $servers->pluck('uuid')->unique()->count() === 3, 'server set');
    checkCard($servers->where('id', 0)->sole()->ip === 'host.docker.internal', 'controller');
    foreach (['apps' => '192.168.247.1', 'future' => '192.168.246.1'] as $alias => $ip) {
        checkCard($servers->where('name', $alias)->sole()->ip === $ip, 'worker');
    }
    $phase = 'dashboard';
    linkedNames(App\Livewire\Dashboard::class, $servers);
    $phase = 'index';
    linkedNames(App\Livewire\Server\Index::class, $servers);
    $ok = true;
} catch (Throwable $error) {
    $type = get_class($error);
} finally {
    DB::rollBack();
    ob_end_clean();
}
if (!$ok) {
    file_put_contents('php://stderr', "Card check failed at $phase ($type)\n");
    exit(2);
}
echo "PASS Dashboard and Server Index 3/3\n";
