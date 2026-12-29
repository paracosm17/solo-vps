<?php
// Executed in the pinned local panel with no user-controlled PHP, no API token
// and no secrets in the request. The owner has approved one new resource.
use App\Models\{ApplicationDeploymentQueue, InstanceSettings, Project, Server, Service, Team, User};
use App\Support\ValidationPatterns;
use Illuminate\Support\Facades\DB;

function ensureChart($ok): void {
    if (!$ok) throw new RuntimeException('CHECK_CHART_SERVICE');
}

function routeFree($url, $uuid = null): void {
    ensureChart(count(ValidationPatterns::validateApplicationDomains($url)) === 0);
    $check = checkIfDomainIsAlreadyUsedViaAPI(collect([$url]), '0', $uuid);
    ensureChart(!isset($check['error']) && $check['hasConflicts'] === false);
}

function chartService($spec, $server, $team, $user) {
    $id = $spec['node'];
    $name = "solo-charts-$id";
    $title = "$id (CPU RAM)";
    $url = 'https://'.$spec['site'].':8076';
    $mode = $spec['mode'];
    $destination = $server->destinations()->sole();
    $project = Project::where('team_id',0)->where('name',$name)->get();
    $token = hash('sha256', json_encode([
        $team->uuid, $user->uuid, $server->uuid, $destination->uuid, $destination->getMorphClass(),
        $spec['version'], $spec['compose'], $url
    ], JSON_THROW_ON_ERROR));
    ensureChart($server->settings->is_reachable && $server->settings->is_usable &&
        $server->user === $spec['admin'] && $server->ip === 'host.docker.internal');
    ensureChart(!ApplicationDeploymentQueue::whereIn('status',['in_progress','queued'])->exists());
    ensureChart(parse_url(InstanceSettings::get()->fqdn ?? '', PHP_URL_HOST) !== $spec['site']);
    validateDockerComposeForInjection($spec['compose']);
    if ($mode !== 'check') {
        ensureChart($project->isEmpty() && !Service::where('name',$title)->exists());
        routeFree($url);
        if ($mode === 'plan' || $mode === 'absence') return ['pin'=>$token];
        ensureChart($mode === 'create' && hash_equals($spec['pin'], $token));
        $project = new Project;
        $project->name = $name;
        $project->team_id = 0;
        ensureChart($project->save());
        $environment = $project->environments()->where('name','production')->sole();
        $service = new Service;
        $service->name = $title;
        $service->server_id = 0;
        $service->environment_id = $environment->id;
        $service->destination_id = $destination->id;
        $service->destination_type = $destination->getMorphClass();
        $service->connect_to_docker_network = false;
        $service->docker_compose_raw = $spec['compose'];
        ensureChart($service->save());
        $service->parse(isNew:true);
        $service->ensureDockerComposeAccepted();
        $app = $service->applications()->sole();
        ensureChart($app->name === $name);
        $app->fqdn = $url;
        ensureChart($app->save());
        $service->refresh()->parse();
        $service->ensureDockerComposeAccepted();
        $star = new App\Livewire\StarToggle;
        $star->mount($service);
        ensureChart(!$star->starred);
        $star->toggle();
    } else {
        $environment = $project->sole()->environments()->where('name','production')->sole();
        $service = Service::where('environment_id', $environment->id)->where('name',$title)->sole();
    }
    $service->refresh();
    $app = $service->applications()->sole();
    ensureChart($app->name === $name && $app->fqdn === 'https://'.$spec['site'] && $service->server_id === 0
        && $service->destination_id === $destination->id && $service->destination_type === $destination->getMorphClass()
        && !$service->connect_to_docker_network && $service->databases()->count() === 0
        && $service->environment_variables()->count() === 0 && (int)$service->compose_parsing_version === 5
        && trim($service->docker_compose_raw) === trim($spec['compose']));
    ensureChart($user->stars()->where('starrable_type',$service->getMorphClass())
        ->where('starrable_id',$service->id)->count() === 1);
    routeFree($url, $app->uuid);
    $actual = Symfony\Component\Yaml\Yaml::parse($service->docker_compose);
    $input = Symfony\Component\Yaml\Yaml::parse($spec['compose']);
    ensureChart(array_keys($actual['services']) === [$name] &&
        !array_diff(array_keys($actual), ['services','networks']) &&
        $actual['networks'] === [$service->uuid => ['name'=>$service->uuid, 'external'=>true]]);
    $live = $actual['services'][$name];
    foreach ($input['services'][$name] as $k => $v) {
        ensureChart($live[$k] === $v);
    }
    $extra = array_diff(array_keys($live), array_keys($input['services'][$name]));
    ensureChart(!array_diff($extra, ['container_name','labels','networks','environment','env_file']));
    ensureChart($live['networks'] === [$service->uuid=>null] && $live['env_file'] === ['.env']);
    $safe = ['COOLIFY_RESOURCE_UUID','COOLIFY_CONTAINER_NAME','COOLIFY_FQDN','COOLIFY_URL',
             'COOLIFY_APP_NAME','COOLIFY_PROJECT_NAME','COOLIFY_ENVIRONMENT_NAME','COOLIFY_SERVER_IP',
             'SERVICE_NAME_'.strtoupper(str_replace('-', '_', $name))];
    ensureChart(!array_diff(array_keys($live['environment']), $safe));
    $rules = $ports = 0;
    foreach ($live['labels'] as $label) {
        [$key, $value] = explode('=', $label, 2);
        if (str_ends_with($key, '.rule')) {
            ensureChart($value === 'Host(`'.$spec['site'].'`) && PathPrefix(`/`)');
            $rules++;
        }
        if (str_ends_with($key, '.loadbalancer.server.port')) {
            ensureChart($value === '8076');
            $ports++;
        }
    }
    ensureChart($rules === 2 && $ports === 2 && $live['container_name'] === $name.'-'.$service->uuid);
    return ['pin'=>$token,'uuid'=>$service->uuid,'effective'=>hash('sha256',$service->docker_compose)];
}

try {
    chdir('/var/www/html');
    require 'vendor/autoload.php';
    $app = require 'bootstrap/app.php';
    $app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();
    $spec = json_decode(stream_get_contents(STDIN), true, 16, JSON_THROW_ON_ERROR);
    $mode = $spec['mode'];
    $running = config('constants.coolify.version');
    // A verified Stable update can keep the existing service and its
    // original receipt. Writes must always use the actual panel version.
    ensureChart($running === $spec['version'] || (in_array($mode, ['check', 'absence'], true)
        && $spec['version'] === '4.7.10' && $running === '4.7.13'));
    $result = DB::transaction(function () use ($mode, $spec) {
        if ($mode !== 'create') DB::statement('SET TRANSACTION READ ONLY');
        $team = Team::whereKey(0)->sole();
        $user = User::sole();
        $member = $team->members()->sole();
        ensureChart($member->id === $user->id && $member->pivot->role === 'owner');
        auth()->setUser($user);
        session(['currentTeam'=>$team]);
        $query = Server::whereKey(0)->where('team_id',0);
        $server = ($mode === 'create' ? $query->lockForUpdate() : $query)->sole();
        return chartService($spec, $server, $team, $user);
    });
    if ($mode === 'create') {
        $service = Service::where('uuid',$result['uuid'])->where('server_id',0)->sole();
        ensureChart(hash_equals($result['effective'],hash('sha256',$service->docker_compose)));
        App\Actions\Service\StartService::run($service);
    }
    echo json_encode($result, JSON_THROW_ON_ERROR);
} catch (Throwable $failure) { exit(2); }
