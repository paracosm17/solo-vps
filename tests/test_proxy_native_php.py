"""Focused tests for the per-process audited Coolify bridge."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import unittest


BRIDGE = Path(__file__).resolve().parents[1] / 'scripts' / 'solo_vps_proxy_native.php'
PHP = os.environ.get('SOLO_VPS_TEST_PHP') or shutil.which('php')
PINNED_COOLIFY = os.environ.get('SOLO_VPS_TEST_PINNED_COOLIFY')


@unittest.skipUnless(PHP, 'PHP CLI is required for the native bridge tests')
class NativeProxyBridgeTests(unittest.TestCase):
    def invoke(self, statements):
        result = subprocess.run(
            [PHP, '-n', '/dev/stdin', str(BRIDGE)],
            input='<?php\nrequire($argv[1]);\n' + statements,
            text=True,
            capture_output=True,
            timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        return json.loads(result.stdout)

    def test_payload_uses_fixed_launcher_and_requires_read_modes_to_be_nonmutating(self):
        result = self.invoke(r'''
            use function SoloVps\ProxyNative\validateRequest;
            $request = ['mode'=>'qualify', 'admin_user'=>'solo', 'nonce'=>str_repeat('a', 64),
                'launcher'=>'/var/lib/solo-vps/operation-guard/proxy-'.str_repeat('b', 64).'/native-launcher',
                'host_keys'=>['ssh-ed25519 AAAB']];
            $valid = validateRequest(json_encode($request));
            $invalid = [];
            foreach ([['launcher'=>$request['launcher'].';id'], ['launcher'=>'/tmp/native-launcher'],
                ['launcher'=>str_replace('/native-launcher','/../native-launcher',$request['launcher'])],
                ['nonce'=>'unbound'], ['mode'=>'check','restart'=>true], ['mode'=>'qualify','restart'=>true],
                ['admin_user'=>'root'], ['other'=>true]] as $changes) {
                try { validateRequest(json_encode(array_replace($request, $changes))); $invalid[] = false; }
                catch (Throwable) { $invalid[] = true; }
            }
            echo json_encode([$valid['mode'], $valid['restart'], $invalid]);
        ''')
        self.assertEqual(result, ['qualify', False, [True] * 8])

    def test_network_model_mode_cannot_request_a_restart_or_writer(self):
        result = self.invoke(r'''
            use function SoloVps\ProxyNative\validateRequest;
            $request = ['mode'=>'network-model', 'admin_user'=>'solo', 'nonce'=>str_repeat('a',64),
                'launcher'=>'/var/lib/solo-vps/operation-guard/proxy-'.str_repeat('b',64).'/native-launcher',
                'host_keys'=>['ssh-ed25519 AAAB']];
            $valid = validateRequest(json_encode($request));
            $invalid = [];
            foreach ([['restart'=>true], ['configuration'=>'raw'], ['networks'=>['unbound']]] as $change) {
                try { validateRequest(json_encode(array_replace($request,$change))); $invalid[] = false; }
                catch (Throwable) { $invalid[] = true; }
            }
            echo json_encode([$valid['mode'],$valid['restart'],$invalid]);
        ''')
        self.assertEqual(result, ['network-model', False, [True] * 3])

    def test_first_suppressed_scp_failure_is_sticky_and_later_transport_is_blocked(self):
        result = self.invoke(r'''
            use SoloVps\ProxyNative\AuditedSsh;
            $calls = 0;
            $first = AuditedSsh::once(function () use (&$calls) {
                $calls++;
                throw new RuntimeException('lost connection', 255);
            }, false);
            $blocked = false;
            try { AuditedSsh::once(function () use (&$calls) { $calls++; }, true); }
            catch (Throwable) { $blocked = true; }
            $reported = false;
            try { AuditedSsh::assertSucceeded(); } catch (Throwable) { $reported = true; }
            echo json_encode([$first, $calls, $blocked, $reported]);
        ''')
        self.assertEqual(result, [None, 1, True, True])

    def test_listener_evidence_is_typed_bound_to_server_and_rejects_exceptions(self):
        result = self.invoke(r'''
            use App\Events\ProxyStatusChanged;
            use App\Listeners\ProxyStatusChangedNotification;
            use Illuminate\Events\CallQueuedListener;
            use Illuminate\Queue\Events\JobProcessing;
            use Illuminate\Queue\Events\JobProcessed;
            use Illuminate\Queue\Jobs\SyncJob;
            use SoloVps\ProxyNative\JobCompletion;
            eval(<<<'STUBS'
                namespace App\Events;
                class ProxyStatusChanged { public function __construct(public $data) {} }
                namespace Illuminate\Events;
                class CallQueuedListener { public function __construct(public $class, public $method, public $data) {} }
                namespace Illuminate\Queue\Events;
                class JobProcessing { public function __construct(public $connectionName, public $job) {} }
                class JobProcessed { public function __construct(public $connectionName, public $job) {} }
                namespace Illuminate\Queue\Jobs;
                class SyncJob {
                    public function __construct(public $data) {}
                    public function getConnectionName() { return 'sync'; }
                    public function payload() { return $this->data; }
                    public function hasFailed() { return false; }
                    public function isReleased() { return false; }
                }
                STUBS);
            $rejected = function (callable $call): bool {
                try { $call(); return false; } catch (Throwable) { return true; }
            };
            $id = ['server_id'=>0, 'team_id'=>0];
            $job = fn ($class, $data) => ['job'=>'Illuminate\\Queue\\CallQueuedHandler@call',
                'displayName'=>$class, 'data'=>['commandName'=>CallQueuedListener::class,
                    'command'=>serialize(new CallQueuedListener($class, 'handle', [$data]))]];
            $listener = ProxyStatusChangedNotification::class;
            $observer = new JobCompletion($id, ['sync']);
            $unrelated = $observer->isExpectedListener($job('AnotherListener', new ProxyStatusChanged($id)));
            $wrongIdentity = $rejected(fn () => $observer->isExpectedListener(
                $job($listener, new ProxyStatusChanged(['server_id'=>3, 'team_id'=>0]))));
            $untyped = $rejected(fn () => $observer->isExpectedListener($job($listener, $id)));
            $sync = new SyncJob($job($listener, new ProxyStatusChanged($id)));
            $early = new JobCompletion($id, ['sync']);
            $beforeStart = $rejected(fn () => $early->processing(new JobProcessing('sync', $sync)));
            $observer->beginRestart();
            $observer->processing(new JobProcessing('sync', $sync));
            $missingCompletion = $rejected(fn () => $observer->assertIdle(true));
            $observer->processed(new JobProcessed('sync', $sync));
            $complete = $observer->assertIdle(true);
            $observer->fail();
            $failed = $rejected(fn () => $observer->assertIdle(true));
            echo json_encode([$unrelated, $wrongIdentity, $untyped, $beforeStart, $missingCompletion, $complete, $failed]);
        ''')
        self.assertEqual(result, [False] + [True] * 6)

    @unittest.skipUnless(PINNED_COOLIFY, 'A pinned Coolify source checkout is required for this test')
    def test_exact_helper_is_transformed_in_memory_and_changed_bytes_are_refused(self):
        result = self.invoke(r'''
            use App\Helpers\SshMultiplexingHelper;
            use App\Helpers\SshRetryHandler;
            use function SoloVps\ProxyNative\installTransport;
            $path = getenv('SOLO_VPS_TEST_PINNED_COOLIFY').'/app/Helpers/SshMultiplexingHelper.php';
            $source = file_get_contents($path);
            $launcher = '/var/lib/solo-vps/operation-guard/proxy-'.str_repeat('a', 64).'/native-launcher';
            $wrong = false;
            try { installTransport($source."\n", $launcher); } catch (Throwable) { $wrong = true; }
            installTransport($source, $launcher);
            $command = (new ReflectionMethod(SshMultiplexingHelper::class, 'remoteShellCommand'))->invoke(null);
            echo json_encode([$wrong, $command, SshRetryHandler::retry(fn () => true), file_get_contents($path) === $source]);
        ''')
        self.assertEqual(result, [True, f'sudo -n -- /var/lib/solo-vps/operation-guard/proxy-{"a" * 64}/native-launcher', True, True])

    def test_cli_rejects_untrusted_input_without_a_success_marker_or_echoed_details(self):
        result = subprocess.run([PHP, '-n', '-r', BRIDGE.read_text().removeprefix('<?php\n')],
                                input='private-input', text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 2)
        self.assertNotIn('SOLO_VPS_PROXY_JSON:', result.stdout + result.stderr)
        self.assertNotIn('private-input', result.stdout + result.stderr)
