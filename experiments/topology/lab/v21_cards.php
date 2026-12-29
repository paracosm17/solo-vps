<?php
// Synthetic guests only. Never export HTML, application IDs or model attributes.
use App\Models\Service;
use App\Models\Team;
use App\Models\User;
use Illuminate\Support\Facades\DB;
use Livewire\Livewire;

require '/var/www/html/vendor/autoload.php';
$app = require '/var/www/html/bootstrap/app.php';
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();

function must(bool $ok): void {
    if (!$ok) {
        throw new RuntimeException();
    }
}

function anchors(string $html): iterable {
    $doc = new DOMDocument();
    must($doc->loadHTML($html, LIBXML_NONET | LIBXML_NOERROR | LIBXML_NOWARNING));
    return $doc->getElementsByTagName('a');
}

ob_start();
$phase = 'profile';
$ok = false;
DB::beginTransaction();
try {
    DB::statement('SET TRANSACTION READ ONLY');
    DB::statement("SET LOCAL statement_timeout = '5s'");
    must(in_array(config('constants.coolify.version'), ['4.7.10', '4.7.13'], true));
    auth()->setUser(User::where('email', 'owner@solo.test')->sole());
    session(['currentTeam' => Team::findOrFail(0)]);
    $service = Service::where('name', 'edge (CPU RAM)')->sole();
    $phase = 'star';
    $star = new App\Livewire\StarToggle();
    $star->mount($service);
    must($star->starred);
    $phase = 'dashboard';
    $cards = 0;
    foreach (anchors(Livewire::mount(App\Livewire\Dashboard::class)) as $a) {
        $card = $a->parentNode;
        if ($card instanceof DOMElement && $card->tagName === 'article' && $card->hasAttribute('data-star-id')
            && str_contains($a->getAttribute('href'), '/service/'.$service->uuid)
            && str_contains(preg_replace('/\s+/', ' ', $card->textContent), $service->name)) {
            $cards++;
        }
    }
    must($cards === 1);
    $phase = 'component';
    $links = new App\View\Components\Services\Links($service);
    must($links->links->all() === ['https://edge.solo.test']);
    $phase = 'href';
    $found = 0;
    foreach (anchors($links->render()->with($links->data())->render()) as $a) {
        if ($a->getAttribute('href') === 'https://edge.solo.test') {
            $found++;
        }
    }
    must($found === 1);
    $ok = true;
} catch (Throwable $e) {
    $type = get_class($e);
} finally {
    DB::rollBack();
    ob_end_clean();
}
if (!$ok) {
    file_put_contents('php://stderr', "Card check failed at $phase ($type)\n");
    exit(2);
}
echo "PASS Dashboard, star and Links\n";
