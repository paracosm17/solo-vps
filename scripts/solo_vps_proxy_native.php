<?php

declare(strict_types=1);

namespace SoloVps\ProxyNative;

use App\Actions\Proxy\GetProxyConfiguration;
use App\Actions\Proxy\SaveProxyConfiguration;
use App\Actions\Proxy\StartProxy;
use App\Enums\ProxyTypes;
use App\Events\ProxyStatusChanged;
use App\Helpers\SshMultiplexingHelper;
use App\Helpers\SshRetryHandler;
use App\Listeners\ProxyStatusChangedNotification;
use App\Models\Server;
use App\Models\ServerSetting;
use Illuminate\Contracts\Console\Kernel;
use Illuminate\Events\CallQueuedListener;
use Illuminate\Events\Dispatcher;
use Illuminate\Foundation\Application;
use Illuminate\Foundation\Bootstrap\LoadConfiguration;
use Illuminate\Queue\Events\JobExceptionOccurred;
use Illuminate\Queue\Events\JobFailed;
use Illuminate\Queue\Events\JobProcessed;
use Illuminate\Queue\Events\JobProcessing;
use Illuminate\Queue\Jobs\SyncJob;
use Illuminate\Queue\QueueManager;
use Illuminate\Queue\SyncQueue;
use RuntimeException;
use SplObjectStorage;
use Throwable;

const SOURCE_ROOT = '/var/www/html';
const MAX_CONFIGURATION_BYTES = 5 * 1024 * 1024;
const MAX_INPUT_BYTES = 16 * 1024 * 1024;
const SSH_HELPER = 'app/Helpers/SshMultiplexingHelper.php';
const SSH_RETRY = 'app/Helpers/SshRetryHandler.php';

// Coolify v4.7.10 (f55221789d0f3) and the framework revision in its composer.lock.
// The SSH helper body below is transformed only after its full byte digest matches.
const PINNED_SOURCES = [
    SSH_HELPER => 'e877fce0088e67ea9e5565cd7d31e4a3773055dce72fa81887a1b0414b49b630',
    SSH_RETRY => 'e045b560e01d1391b9ecbc76fd18a1a6e1f7f0016c3bf933c42d0fe1d90c73da',
    'app/Actions/Proxy/GetProxyConfiguration.php' => '4c1d680aaf9c081e9fa40d282996b9dc2aeb0684d859fa0767bea62513c8c9b8',
    'app/Actions/Proxy/SaveProxyConfiguration.php' => '88ab57bb63e313e4a80c7f23ac0240c564e4981037f0070a343f6cc6e1ea1900',
    'app/Actions/Proxy/StartProxy.php' => '6f1aa1029500ca65a373927f54223508b39c20ced88b6c30288078e9176119e5',
    'app/Events/ProxyStatusChanged.php' => 'fe89a3e087f8ffbf925c74cb15f642472e7c2da121de41d311e23a42d74c8de3',
    'app/Events/ProxyStatusChangedUI.php' => 'cc356fb10409613cf1469d27ac6b5eb8f6919858b5011ccc49a78897f8a3baf9',
    'app/Jobs/CheckTraefikVersionForServerJob.php' => 'e2566fe7f52aea6bc12fc02d60619e891f01efa361d840201f357c93f498e3d4',
    'app/Listeners/ProxyStatusChangedNotification.php' => '333798c1efe0dc4c21999ecc3dadca570ac0c3ed5bcc3b2a478ebc195fe7f145',
    'app/Models/Server.php' => '317a4de62455cd1cad1ab05f033a23010a91cc70a91d76baec04eea74eab432a',
    'app/Models/ServerSetting.php' => '09916cb3fc0c9e12b61148d3dce6c8239d85c5168e2595f0defb324020b39d73',
    'app/Models/Service.php' => '92d00ae0e3c3e71ded5297dab904c83f2e52ea9e8f58abb705bf314e458a5ec3',
    'app/Models/Application.php' => 'ad8be1f858fa8de1096a08b6815fb7f9d53673443c447d8d517ddc27c246f701',
    'app/Models/ApplicationPreview.php' => 'ba71665fb5abc160219e6c5abf743cc1349452b534b143ac96811192d53eb07b',
    'app/Models/StandaloneDocker.php' => 'e48e227233d5aaa82e22bf6e762e37393bcab0488ffe864440d589664cedb98b',
    'app/Models/ServiceApplication.php' => 'd418c65592957da8a779143a06df367a6c0e2286077b082eb41972821ce74437',
    'app/Models/ServiceDatabase.php' => '08eb27f42c0485920e165cfb9223118694d852074a2594a8a24f7a5fd0bbe82a',
    'app/Models/BaseModel.php' => 'b5dbbd5911a3b698c6b94c99ec9cc8bc9bb3eb97dc0bc3fb348db787108cd857',
    'app/Support/ValidationPatterns.php' => 'a883dfbe9980c65d751a5ab971b272e3c41a4981e2b0012ccfd05e576cdfa055',
    'app/Support/ResourceStartActivity.php' => 'fbf31cb6837387c12c4016a20a5b5c48b1ae8c8972e1193eab008a2b1d92e122',
    'app/Traits/CalculatesExcludedStatus.php' => 'a7861e3c8d1e02069acb9178c381318fc7775c5aec3f4eeb5b956567ab7b3986',
    'app/Traits/HasSafeStringAttribute.php' => '9faf008b2b1a38d3948a42d7a74fe93080beb4bc797fa19367f97179a88e8dd9',
    'bootstrap/helpers/parsers.php' => '0dbe76ca0ffaa37d8e4f6968d43d9c67d36ed2e91e195c54f70c583acc45974d',
    'app/Notifications/Server/TraefikVersionOutdated.php' => '7102894a7db103319402ed9f5e65d6595b1b0d1b1efca8d784f2da00a5c9a195',
    'app/Providers/AppServiceProvider.php' => 'bd8f5e11f637ce5e96d1a3a9602784e28b2f22fc08a41813d8f83676b947c900',
    'app/Providers/EventServiceProvider.php' => 'f92b709fd5c932a3c4c1b99981ead977718ddfd47975aab28f36dcb92fb1b86a',
    'bootstrap/app.php' => 'e346d041676171a900406bba87f0658b6d3aebef79bed7e7081213e7ac3c7951',
    'bootstrap/helpers/docker.php' => 'b4eedf6071399ec1b69aa07c70e174105a4fab5a47127bc90a6184f5c13986a3',
    'bootstrap/helpers/proxy.php' => 'f38ca235c634a78cc5583ec402ebbcf933fa45257766eeb3b17ea1ac53e1275a',
    'bootstrap/helpers/remoteProcess.php' => '8458ba0384c95b3504aa46231986f8dc7fa373621835fbeac2f2cef5e7e50e9d',
    'bootstrap/helpers/shared.php' => '6bd5b00a071319f789ce869587cde481b25bc4a23cda75b3a1c5e3b0eeeb3675',
    'bootstrap/helpers/sudo.php' => 'd187e666e270f787a421784ed09df2cdcb3f6879f25065232e74072063abd409',
    'composer.lock' => '08d7cfdedf7687106a1b53a73a32d665ceb44ff79a97641973cecd201b7987fe',
    'config/constants.php' => '7595f41ce7d986f448919fd05d67bcc6517008f45222aa258b706453d5e31edc',
    'config/queue.php' => '3fb5ab26705c815f7bb5b503acb540e57c9c1fbbea6d986d8ae16f7bd7295e63',
    'vendor/laravel/framework/src/Illuminate/Database/DatabaseTransactionsManager.php' => 'fa124514cd0ddbc88598205e376212a11f500955ea282d7998a73692d83c536d',
    'vendor/laravel/framework/src/Illuminate/Events/CallQueuedListener.php' => '8cb164c1413b12fdcbebbc3826507d7e9b93bece00c24080c11e5926c4c08139',
    'vendor/laravel/framework/src/Illuminate/Events/Dispatcher.php' => '311870c9967361e47ec7e183ef12177fb32b12cb8e807042ae5a32f5c4ecc2d7',
    'vendor/laravel/framework/src/Illuminate/Queue/CallQueuedHandler.php' => '4d8e78d594cddd68da62252fd1aa4f8570295c91954e0fb233c7817eff224753',
    'vendor/laravel/framework/src/Illuminate/Queue/Connectors/SyncConnector.php' => 'a8b753f0a7c32b97f9a931882d8602667acc03253ab1151280d46f799916db81',
    'vendor/laravel/framework/src/Illuminate/Queue/Jobs/SyncJob.php' => '267eca2575305cedf46d3f050ae2426add08bead310acd31cd7724597375c7c6',
    'vendor/laravel/framework/src/Illuminate/Queue/Queue.php' => '51d6e9301df87ddb521520557d0e505e9a14231e2bc32be1d753e4648b4e7138',
    'vendor/laravel/framework/src/Illuminate/Queue/QueueManager.php' => 'b18e0e7425bc2ff953f119b6f7a622a0e02b1e0a92a9109bd9e2b8a111d7a37c',
    'vendor/laravel/framework/src/Illuminate/Queue/SyncQueue.php' => '6ad6f0ac351265cf3f8249664beaf18e5fbf31981d29bb6f7a57ccdc6b1c0543',
];

function matches(string $pattern, mixed $value): bool
{
    return is_string($value) && preg_match($pattern, $value) === 1;
}

function isLauncher(mixed $path): bool
{
    return matches('~\A/var/lib/solo-vps/operation-guard/proxy-[0-9a-f]{64}/native-launcher\z~', $path);
}

function configuration(mixed $value): string
{
    if (! is_string($value) || strlen($value) > MAX_CONFIGURATION_BYTES || trim($value) === '') {
        throw new RuntimeException('Missing or oversized native configuration');
    }

    return $value;
}

function validateRequest(string $raw): array
{
    if ($raw === '' || strlen($raw) > MAX_INPUT_BYTES) {
        throw new RuntimeException('Invalid input size');
    }
    $input = json_decode($raw, true, 12, JSON_THROW_ON_ERROR);
    if (! is_array($input) || ! in_array($input['mode'] ?? null, ['qualify', 'get', 'check', 'save', 'network-model'], true)) {
        throw new RuntimeException('Invalid input mode');
    }
    $keys = ['mode', 'admin_user', 'nonce', 'launcher', 'host_keys', 'restart'];
    if ($input['mode'] === 'save') {
        $keys[] = 'original_sha256';
        $keys[] = 'configuration';
        if (! matches('/\A[0-9a-f]{64}\z/', $input['original_sha256'] ?? null)) {
            throw new RuntimeException('Invalid original configuration digest');
        }
        configuration($input['configuration'] ?? null);
    }
    $input += ['restart' => false];
    if (array_diff(array_keys($input), $keys)
        || ! matches('/\A[a-z_][a-z0-9_-]{0,31}\z/', $input['admin_user'] ?? null)
        || $input['admin_user'] === 'root'
        || ! matches('/\A[0-9a-f]{64}\z/', $input['nonce'] ?? null)
        || ! isLauncher($input['launcher'] ?? null)
        || ! is_bool($input['restart'])
        || ($input['restart'] && in_array($input['mode'], ['qualify', 'check', 'network-model'], true))) {
        throw new RuntimeException('Invalid operation binding');
    }
    $keys = $input['host_keys'] ?? null;
    if (! is_array($keys) || ! array_is_list($keys) || count($keys) < 1 || count($keys) > 8) {
        throw new RuntimeException('Invalid target host keys');
    }
    foreach ($keys as $key) {
        if (! matches('/\A[a-zA-Z0-9@._-]{1,60} [a-zA-Z0-9+\/=]{1,8192}\z/', $key)) {
            throw new RuntimeException('Invalid target host key');
        }
    }

    return $input;
}

function readPinnedSources(): string
{
    $helper = '';
    foreach (PINNED_SOURCES as $relative => $digest) {
        $path = SOURCE_ROOT.'/'.$relative;
        $source = $relative === SSH_HELPER ? @file_get_contents($path, false, null, 0, 65536) : null;
        $actual = $relative === SSH_HELPER
            ? (is_string($source) ? hash('sha256', $source) : false)
            : @hash_file('sha256', $path);
        if ($actual === false || ! hash_equals($digest, $actual)) {
            throw new RuntimeException('Unsupported Coolify source');
        }
        if ($relative === SSH_HELPER) {
            $helper = $source;
        }
    }

    return $helper;
}

/** These replacements live only inside the private PHP CLI process. */
function installTransport(string $helper, string $launcher): void
{
    if (class_exists(SshMultiplexingHelper::class, false) || class_exists(SshRetryHandler::class, false)
        || ! hash_equals(PINNED_SOURCES[SSH_HELPER], hash('sha256', $helper))) {
        throw new RuntimeException('Unsupported SSH helper');
    }
    $original = <<<'SOURCE'
        return 'sh -c "if command -v bash >/dev/null 2>&1; then exec bash -se; else exec sh -se; fi"';
SOURCE;
    $replacement = <<<'SOURCE'
        return \SoloVps\ProxyNative\AuditedSsh::batchCommand();
SOURCE;
    $bounded = str_replace($original, $replacement, $helper, $count);
    if ($count !== 1 || ! str_starts_with($bounded, "<?php\n")) {
        throw new RuntimeException('Unsupported SSH command shape');
    }
    AuditedSsh::bind($launcher);
    // The literal change above is applied to the exact, reviewed release bytes.
    eval(substr($bounded, strlen('<?php')));
    if (! class_alias(AuditedSsh::class, SshRetryHandler::class)
        || ! class_exists(SshMultiplexingHelper::class, false)) {
        throw new RuntimeException('Could not bind isolated SSH transport');
    }
}

final class AuditedSsh
{
    private static ?string $launcher = null;
    private static bool $failed = false;
    public static int $calls = 0;
    public static int $batches = 0;

    public static function bind(string $launcher): void
    {
        if (self::$launcher !== null || ! isLauncher($launcher)) {
            throw new RuntimeException('Invalid isolated launcher');
        }
        self::$launcher = $launcher;
    }

    public static function batchCommand(): string
    {
        self::assertSucceeded();
        if (self::$launcher === null) {
            throw new RuntimeException('Missing isolated launcher');
        }
        self::$batches++;

        // The only input placed in the shell command is a fixed-shape absolute path.
        return 'sudo -n -- '.self::$launcher;
    }

    // Native remote-process and SCP helpers call this signature. Retrying a
    // callback could replay Docker work already submitted before SSH failed.
    public static function retry(callable $callback, array $context = [], bool $throwError = true, ?int $maxAttempts = null): mixed
    {
        return self::once($callback, $throwError);
    }

    public static function once(callable $callback, bool $throwError): mixed
    {
        self::assertSucceeded();
        self::$calls++;
        try {
            return $callback();
        } catch (Throwable $error) {
            self::$failed = true;
            if ($throwError) {
                throw $error;
            }

            return null;
        }
    }

    public static function assertSucceeded(): void
    {
        if (self::$failed) {
            throw new RuntimeException('Nested SSH or SCP call failed');
        }
    }
}

/** Follow every job through the sync queue and identify the native completion listener. */
final class JobCompletion
{
    private SplObjectStorage $inFlight;
    private bool $listenerStarted = false;
    private int $listenerCompleted = 0;
    private bool $restarting = false;
    private bool $failed = false;

    public function __construct(private array $serverIdentity, private array $connections)
    {
        $this->inFlight = new SplObjectStorage();
    }

    public function isExpectedListener(array $payload): bool
    {
        $listener = ProxyStatusChangedNotification::class;
        if (($payload['displayName'] ?? null) !== $listener) {
            return false;
        }
        $command = $payload['data']['command'] ?? null;
        if (($payload['job'] ?? null) !== 'Illuminate\Queue\CallQueuedHandler@call'
            || ($payload['data']['commandName'] ?? null) !== CallQueuedListener::class
            || ! is_string($command) || strlen($command) > 8192) {
            throw new RuntimeException('Unsupported native listener payload');
        }
        $job = unserialize($command, [
            'allowed_classes' => [CallQueuedListener::class, ProxyStatusChanged::class],
            'max_depth' => 12,
        ]);
        $event = $job->data[0] ?? null;
        if (! $job instanceof CallQueuedListener || $job->class !== $listener || $job->method !== 'handle'
            || $job->data !== [$event] || ! $event instanceof ProxyStatusChanged
            || $event->data !== $this->serverIdentity) {
            throw new RuntimeException('Unbound native listener payload');
        }

        return true;
    }

    public function processing(JobProcessing $event): void
    {
        try {
            $job = $event->job;
            if (! $job instanceof SyncJob || ! in_array($event->connectionName, $this->connections, true)
                || $job->getConnectionName() !== $event->connectionName || isset($this->inFlight[$job])) {
                throw new RuntimeException('Unexpected queue runner');
            }
            $expected = $this->isExpectedListener($job->payload());
            if ($expected) {
                if (! $this->restarting || $this->listenerStarted) {
                    throw new RuntimeException('Native listener ran outside the expected restart');
                }
                $this->listenerStarted = true;
            }
            $this->inFlight[$job] = $expected;
        } catch (Throwable $error) {
            $this->fail();
            throw $error;
        }
    }

    public function processed(JobProcessed $event): void
    {
        $job = $event->job;
        if (! isset($this->inFlight[$job]) || $job->getConnectionName() !== $event->connectionName
            || $job->hasFailed() || $job->isReleased()) {
            $this->fail();
            throw new RuntimeException('Unmatched queue completion');
        }
        if ($this->inFlight[$job]) {
            $this->listenerCompleted++;
        }
        unset($this->inFlight[$job]);
    }

    public function fail(): void
    {
        $this->failed = true;
    }

    public function beginRestart(): void
    {
        $this->assertIdle(false);
        $this->restarting = true;
    }

    public function assertIdle(bool $restart): bool
    {
        if ($this->failed || $this->restarting !== $restart || count($this->inFlight) !== 0
            || $this->listenerCompleted !== (int) $restart) {
            throw new RuntimeException('Native queue completion unverified');
        }

        return $restart;
    }
}

function configureProcess(Application $app): void
{
    $config = $app['config'];
    $connections = $config->get('queue.connections');
    $default = $config->get('queue.default');
    if (! is_array($connections) || ! is_string($default)
        || ! isset($connections[$default], $connections['sync'])) {
        throw new RuntimeException('Unsupported queue configuration');
    }
    foreach ($connections as $name => $settings) {
        if (! matches('/\A[a-z0-9_-]{1,64}\z/', $name) || $name === 'null' || ! is_array($settings)) {
            throw new RuntimeException('Unsupported queue connection');
        }
        $connections[$name] = ['driver' => 'sync', 'after_commit' => false];
    }
    $config->set([
        'queue.connections' => $connections,
        'queue.default' => 'sync',
        'constants.ssh.mux_enabled' => false,
        'constants.ssh.host_key_checking' => 'enforce',
    ]);
}

function assertNoTransactions(Application $app): void
{
    foreach ($app['db']->getConnections() as $connection) {
        if ($connection->transactionLevel() !== 0 || $connection->getPdo()->inTransaction()) {
            throw new RuntimeException('Unexpected database transaction');
        }
    }
    if ($app->bound('db.transactions') && ! $app->make('db.transactions')->getPendingTransactions()->isEmpty()) {
        throw new RuntimeException('Unexpected deferred database callback');
    }
}

function observeSynchronousJobs(Application $app, Server $server): JobCompletion
{
    $queue = $app['queue'];
    $events = $app['events'];
    $names = array_keys($app['config']->get('queue.connections'));
    if (get_class($queue) !== QueueManager::class || $queue->getDefaultDriver() !== 'sync' || $queue->connected('null')
        || get_class($queue->connection()) !== SyncQueue::class
        || get_class($app->make('queue.connection')) !== SyncQueue::class
        || get_class($events) !== Dispatcher::class) {
        throw new RuntimeException('Unexpected queue or event dispatcher');
    }
    foreach ($names as $name) {
        if ($app['config']->get('queue.connections.'.$name.'.driver') !== 'sync'
            || get_class($queue->connection($name)) !== SyncQueue::class) {
            throw new RuntimeException('Asynchronous queue connection');
        }
    }
    // QueueManager otherwise special-cases the unconfigured name `null` and drops jobs.
    $queue->addConnector('null', static function (): never {
        throw new RuntimeException('Unsupported null queue connection');
    });
    $raw = $events->getRawListeners()[ProxyStatusChanged::class] ?? [];
    $listener = ProxyStatusChangedNotification::class;
    if (count(array_keys($raw, $listener.'@handle', true)) !== 1) {
        throw new RuntimeException('Unexpected native proxy status listener registration');
    }
    $completion = new JobCompletion(ProxyStatusChanged::dataFor($server), $names);
    $events->listen(JobProcessing::class, function (JobProcessing $event) use ($app, $completion) {
        try {
            assertNoTransactions($app);
            $completion->processing($event);
        } catch (Throwable $error) {
            $completion->fail();
            throw $error;
        }
    });
    $events->listen(JobProcessed::class, $completion->processed(...));
    $events->listen(JobExceptionOccurred::class, $completion->fail(...));
    $events->listen(JobFailed::class, $completion->fail(...));

    return $completion;
}

function managedServer(Application $app, array $input): Server
{
    $config = $app['config'];
    $servers = Server::query()->where('ip', 'host.docker.internal')->get();
    $server = $servers->first();
    if ($servers->count() !== 1 || (string) $server->id !== '0' || (string) $server->team_id !== '0'
        || (string) $server->ip !== 'host.docker.internal' || (string) $server->user !== $input['admin_user']
        || ! $server->isNonRoot() || $server->isSwarm() || $server->isBuildServer()
        || $server->proxyType() !== ProxyTypes::TRAEFIK->value || $server->proxyPath() !== '/data/coolify/proxy/'
        || $server->force_disabled || $server->settings->force_disabled || $server->settings->is_cloudflare_tunnel
        || ! matches('/\A[a-zA-Z0-9-]{1,64}\z/', $server->uuid)
        || filter_var($server->port, FILTER_VALIDATE_INT, ['options' => ['min_range' => 1, 'max_range' => 65535]]) === false
        || $config->get('constants.coolify.version') !== '4.7.10' || \isCloud() || \isDev()
        || $config->get('constants.ssh.mux_enabled') !== false
        || SshMultiplexingHelper::hostKeyCheckingMode($server) !== 'enforce') {
        throw new RuntimeException('Unexpected managed server identity or transport');
    }
    $pinned = $server->settings->ssh_host_key;
    $expected = implode("\n", array_unique($input['host_keys']));
    if (! is_string($pinned) || $pinned === '' || $pinned !== ServerSetting::normalizeSshHostKeys($pinned)
        || $expected !== ServerSetting::normalizeSshHostKeys($expected)
        || array_diff(explode("\n", $pinned), explode("\n", $expected))) {
        throw new RuntimeException('Unsupported target host key pin');
    }

    return $server;
}

function qualifyNamespace(Server $server, string $launcher): void
{
    AuditedSsh::once(function () use ($server, $launcher): void {
        $command = SshMultiplexingHelper::generateSshStdinCommand($server, 'sudo -n -- '.$launcher.' --check');
        $result = \runSshProcess($command, 30);
        SshMultiplexingHelper::noticeHostKeyMismatch($server, $result);
        if ($result->exitCode() !== 0 || $result->output() !== "SOLO_VPS_PROXY_NAMESPACE_OK\n") {
            throw new RuntimeException('Target namespace qualification failed');
        }
    }, true);
}

/** Only the network ownership projection, never Compose contents or resource secrets. */
function modelNetworkNames(iterable $values): array
{
    $names = [];
    foreach ($values as $value) {
        if (! matches('/\A[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\z/', $value)
            || in_array($value, ['bridge', 'host', 'none', 'default'], true)) {
            throw new RuntimeException('Invalid model network name');
        }
        $names[] = $value;
        if (count($names) > 256) {
            throw new RuntimeException('Model network bound exceeded');
        }
    }
    if (count(array_unique($names)) !== count($names)) {
        throw new RuntimeException('Duplicate model network name');
    }
    sort($names, SORT_STRING);

    return $names;
}

function networkModel(Server $server): array
{
    $native = \collectDockerNetworksByServer($server);
    $ensure = modelNetworkNames($native['allNetworks']);
    $running = modelNetworkNames($native['networks']);
    $services = [];
    $membersSeen = 0;
    $resources = $server->services()->limit(257)->get();
    if ($resources->count() > 256) {
        throw new RuntimeException('Model service bound exceeded');
    }
    foreach ($resources as $service) {
        if (! $service->isRunning()) {
            continue;
        }
        // Do not accept parser fallbacks or cross-server destinations as proof.
        $parsed = \parseDockerComposeYaml($service->docker_compose_raw);
        if (! is_array($parsed) || ! is_array($parsed['services'] ?? null)
            || ! matches('/\A[A-Za-z0-9-]{1,64}\z/', $service->uuid)) {
            throw new RuntimeException('Invalid service model');
        }
        if ($service->destination_type !== \App\Models\StandaloneDocker::class) {
            throw new RuntimeException('Unexpected service destination type');
        }
        $destination = $service->destination;
        if (! $destination instanceof \App\Models\StandaloneDocker
            || (string) $destination->server_id !== (string) $server->id) {
            throw new RuntimeException('Invalid service destination');
        }
        $network = modelNetworkNames([$destination->network])[0];
        $members = [];
        foreach ([$service->applications(), $service->databases()] as $relation) {
            foreach ($relation->limit(513)->get() as $member) {
                if (! matches('/\A[A-Za-z0-9-]{1,64}\z/', $member->uuid)
                    || ! matches('/\A[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\z/', $member->name)
                    || ! array_key_exists($member->name, $parsed['services'])
                    || ++$membersSeen > 512) {
                    throw new RuntimeException('Invalid service member projection');
                }
                $members[] = ['uuid' => $member->uuid, 'name' => $member->name];
            }
        }
        $services[] = [
            'uuid' => $service->uuid,
            'destination' => $network,
            'networks' => modelNetworkNames($service->proxyNetworks()),
            'members' => $members,
        ];
    }
    // The snapshot must not perform SSH, enqueue work or leave transactions.
    if (AuditedSsh::$calls !== 0 || AuditedSsh::$batches !== 0) {
        throw new RuntimeException('Unexpected model transport');
    }

    return ['ensure' => $ensure, 'running' => $running, 'services' => $services];
}

function execute(array $input, string &$stage): array
{
    $stage = 'source';
    installTransport(readPinnedSources(), $input['launcher']);
    $stage = 'bootstrap';
    require SOURCE_ROOT.'/vendor/autoload.php';
    $app = require SOURCE_ROOT.'/bootstrap/app.php';
    if ($app->basePath() !== SOURCE_ROOT) {
        throw new RuntimeException('Unexpected Coolify source directory');
    }
    $app->afterBootstrapping(LoadConfiguration::class, configureProcess(...));
    $app->make(Kernel::class)->bootstrap();
    $stage = 'identity';
    $server = managedServer($app, $input);
    $stage = 'queue';
    assertNoTransactions($app);
    $completion = observeSynchronousJobs($app, $server);
    $stage = $input['mode'];
    $configuration = null;
    $model = null;
    if ($input['mode'] === 'network-model') {
        $model = networkModel($server);
    } elseif ($input['mode'] === 'qualify') {
        qualifyNamespace($server, $input['launcher']);
    } elseif ($input['mode'] === 'check') {
        $configuration = configuration($server->proxy->get('last_saved_proxy_configuration'));
    } else {
        $configuration = configuration(GetProxyConfiguration::run($server));
        AuditedSsh::assertSucceeded();
        if ($input['mode'] === 'save') {
            if (! hash_equals($input['original_sha256'], hash('sha256', $configuration))) {
                throw new RuntimeException('Native configuration changed before save');
            }
            $configuration = $input['configuration'];
            $priorBatches = AuditedSsh::$batches;
            SaveProxyConfiguration::run($server, $configuration);
            AuditedSsh::assertSucceeded();
            if (AuditedSsh::$batches <= $priorBatches
                || $server->refresh()->proxy->get('last_saved_proxy_configuration') !== $configuration) {
                throw new RuntimeException('Native save completion unverified');
            }
        }
        if ($input['restart']) {
            $stage = 'restart';
            $completion->beginRestart();
            assertNoTransactions($app);
            $priorBatches = AuditedSsh::$batches;
            if (StartProxy::run($server, false) !== 'OK') {
                throw new RuntimeException('Unexpected native start result');
            }
            AuditedSsh::assertSucceeded();
            if (AuditedSsh::$batches <= $priorBatches) {
                throw new RuntimeException('Missing native restart batch');
            }
            $proxy = $server->refresh()->proxy;
            if ($proxy->get('status') !== 'running' || $proxy->get('force_stop') !== false
                || $proxy->get('last_saved_proxy_configuration') !== $configuration
                || $proxy->get('last_applied_settings') !== md5(base64_encode($configuration))) {
                throw new RuntimeException('Native restart state unverified');
            }
        }
    }
    $stage = 'completion';
    AuditedSsh::assertSucceeded();
    assertNoTransactions($app);

    return [
        'configuration' => $configuration,
        'nonce' => $input['nonce'],
        'mode' => $input['mode'],
        'listener_completed' => $completion->assertIdle($input['restart']),
        'ssh_calls' => AuditedSsh::$calls,
        'batch_calls' => AuditedSsh::$batches,
    ] + ($model !== null ? ['network_model' => $model] : []);
}

function main(): int
{
    $stage = 'request';
    ob_start(static fn (): string => '', 4096);
    try {
        $input = validateRequest(stream_get_contents(STDIN, MAX_INPUT_BYTES + 1));
        $evidence = json_encode(execute($input, $stage), JSON_THROW_ON_ERROR | JSON_UNESCAPED_UNICODE);
    } catch (Throwable) {
        ob_end_clean();
        fwrite(STDERR, "Native proxy bridge failed at {$stage}; details suppressed\n");

        return 2;
    }
    ob_end_clean();
    fwrite(STDOUT, 'SOLO_VPS_PROXY_JSON:'.$evidence."\n");

    return 0;
}

// `php -r` executes the fixed source with an empty script filename and a separate input stream.
if (PHP_SAPI === 'cli' && ($_SERVER['SCRIPT_FILENAME'] === '' || realpath($_SERVER['SCRIPT_FILENAME']) === __FILE__)) {
    exit(main());
}
