import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts import solo_vps_proxy_docker as proxy


PROXY_ID = "a" * 64
NETWORK_ID = "b" * 64
PREFIX = ["/usr/bin/docker", "--host", "unix:///var/run/docker.sock"]
PULL = ("compose", "-f", "/data/coolify/proxy/docker-compose.yml", "pull")


class FakeDocker:
    def __init__(self, *replies):
        self.replies = iter(replies)
        self.invocations = []

    def __call__(self, argv, **options):
        self.invocations.append((argv, options))
        reply = next(self.replies)
        if isinstance(reply, BaseException):
            raise reply
        status, stdout = reply
        return subprocess.CompletedProcess(argv, status, stdout, "private daemon detail")


def inspect_proxy(*, attached=False, running=True):
    return 0, json.dumps({
        "Id": PROXY_ID,
        "Name": "/coolify-proxy",
        "State": {"Running": running},
        "Config": {"Image": "traefik:v3.7", "Labels": {
            "coolify.proxy": "true", "com.docker.compose.service": "traefik",
        }},
        "NetworkSettings": {"Networks": {"coolify": {"NetworkID": NETWORK_ID}} if attached else {}},
    })


class DockerOutcomeTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)

    def guard(self, *replies):
        docker = FakeDocker(*replies)
        outcome = proxy.DockerOutcome(self.directory, runner=docker, owner_uid=os.getuid())
        outcome.initialize()
        return outcome, docker

    def test_nonzero_mutator_is_sticky_even_if_coolify_ignores_exit(self):
        outcome, docker = self.guard((8, "sensitive docker output"))
        self.assertEqual(outcome.execute(PULL, capture_output=True).returncode, 8)
        self.assertFalse(outcome.clean())
        self.assertNotEqual(outcome.execute(PULL).returncode, 0)
        self.assertEqual(len(docker.invocations), 1)
        self.assertNotIn("sensitive docker output", (self.directory / proxy.RECORD).read_text())
        self.assertNotIn("docker-compose.yml", (self.directory / proxy.RECORD).read_text())

    def test_positive_result_is_bound_to_the_fixed_local_client(self):
        outcome, docker = self.guard((0, "completed"))
        self.assertTrue(outcome.pristine())
        with patch.dict(os.environ, {
            "DOCKER_HOST": "tcp://foreign.invalid", "DOCKER_CONTEXT": "foreign",
            "DOCKER_CONFIG": "/attacker", "COMPOSE_PROJECT_NAME": "another",
        }):
            self.assertEqual(outcome.execute(PULL, capture_output=True).stdout, "completed")
        self.assertTrue(outcome.clean())
        self.assertFalse(outcome.pristine())
        argv, options = docker.invocations[0]
        self.assertEqual(argv[:len(PREFIX)], PREFIX)
        self.assertEqual(argv[-len(PULL):], list(PULL))
        self.assertTrue(all(variable not in options["env"] for variable in (
            "DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_CONFIG", "COMPOSE_PROJECT_NAME",
        )))

    def test_no_writer_is_submitted_when_intent_cannot_be_fsynced(self):
        outcome, docker = self.guard()
        with patch.object(proxy.os, "fsync", side_effect=OSError("disk unavailable")):
            self.assertNotEqual(outcome.execute(PULL).returncode, 0)
        self.assertEqual(docker.invocations, [])
        self.assertFalse(outcome.clean())
        self.assertFalse(outcome.pristine())

    def test_completion_sync_failure_cannot_be_masked(self):
        outcome, docker = self.guard((0, "completed"))
        actual_fsync = os.fsync
        sync_count = 0

        def fsync(fd):
            nonlocal sync_count
            sync_count += 1
            if sync_count == 2:
                raise OSError("disk unavailable while recording the result")
            actual_fsync(fd)

        with patch.object(proxy.os, "fsync", side_effect=fsync):
            self.assertNotEqual(outcome.execute(PULL).returncode, 0)
        self.assertEqual(len(docker.invocations), 1)
        self.assertFalse(outcome.clean())

    def test_interruption_leaves_a_visible_intent(self):
        outcome, docker = self.guard(KeyboardInterrupt())
        with self.assertRaises(KeyboardInterrupt):
            outcome.execute(PULL)
        self.assertEqual(len(docker.invocations), 1)
        self.assertFalse(outcome.clean())

    def test_already_attached_network_is_a_definite_skip(self):
        outcome, docker = self.guard((0, PROXY_ID), inspect_proxy(attached=True),
                                     (0, f"{NETWORK_ID} coolify\n"))
        self.assertEqual(outcome.execute(("network", "connect", "coolify", "coolify-proxy")).returncode, 0)
        self.assertTrue(outcome.clean())
        self.assertEqual(len(docker.invocations), 3)
        self.assertFalse(any("connect" in argv for argv, _ in docker.invocations))

    def test_network_connect_uses_the_observed_immutable_ids(self):
        outcome, docker = self.guard((0, PROXY_ID), inspect_proxy(),
                                     (0, f"{NETWORK_ID} coolify\n"), (0, ""))
        self.assertEqual(outcome.execute(("network", "connect", "coolify", "coolify-proxy")).returncode, 0)
        self.assertEqual(docker.invocations[-1][0][-4:], ["network", "connect", NETWORK_ID, PROXY_ID])
        self.assertTrue(outcome.clean())

    def test_network_inventory_is_read_only_bounded_and_projects_owner_labels(self):
        peer = 'c' * 64
        p_end, q_end = 'd' * 64, 'e' * 64
        proxy_details = json.loads(inspect_proxy(attached=True)[1])
        proxy_details['NetworkSettings']['Networks']['coolify']['EndpointID'] = p_end
        labels = {'coolify.type': 'service', 'coolify.serviceUuid': 'owner',
                  'coolify.service.subUuid': 'member', 'com.docker.compose.project': 'owner',
                  'com.docker.compose.service': 'web'}
        peer_details = {'id': peer, 'name': '/backend', 'running': True,
                        'managed': 'true', 'labels': labels,
                        'attachments': {'coolify': {'NetworkID': NETWORK_ID, 'EndpointID': q_end, 'IPAddress': 'private'}}}
        network_details = {'name': 'coolify', 'id': NETWORK_ID, 'driver': 'bridge',
                           'scope': 'local', 'internal': False, 'containers': {
                               PROXY_ID: {'EndpointID': p_end, 'IPv4Address': 'private'},
                               peer: {'EndpointID': q_end},
                           }}
        replies = [(0, PROXY_ID), (0, json.dumps(proxy_details)), (0, PROXY_ID + '\n' + peer + '\n'),
                   (0, json.dumps(peer_details)), (0, NETWORK_ID + ' coolify\n'), (0, json.dumps(network_details))]
        outcome, docker = self.guard(*replies)
        inventory = outcome.network_inventory(['coolify'])
        self.assertEqual(inventory['proxy']['attachments']['coolify'], {'id': NETWORK_ID, 'endpoint': p_end})
        self.assertEqual(inventory['peers'], [{'id': peer, 'running': True, 'labels': labels,
                                               'attachments': {'coolify': {'id': NETWORK_ID, 'endpoint': q_end}}}])
        self.assertEqual(inventory['networks'][0]['endpoints'], {PROXY_ID: p_end, peer: q_end})
        self.assertNotIn('private', json.dumps(inventory))
        self.assertTrue(outcome.pristine())
        self.assertEqual(len(docker.invocations), 6)
        self.assertFalse(any(x in argv for argv, _ in docker.invocations for x in ('connect', 'create', 'rm', 'up', 'pull')))

    def test_inventory_failure_is_read_only_and_does_not_poison_a_pristine_ledger(self):
        outcome, docker = self.guard((0, ''), (0, ''), (0, NETWORK_ID + ' coolify\n' + 'c' * 64 + ' coolify\n'))
        with self.assertRaises(proxy.GuardError):
            outcome.network_inventory(['coolify'])
        self.assertTrue(outcome.pristine())
        self.assertEqual(len(docker.invocations), 3)
        before = list(docker.invocations)
        with self.assertRaises(proxy.GuardError):
            outcome.network_inventory(['bridge'])
        self.assertEqual(docker.invocations, before)

    def test_preflight_reader_never_dispatches_mutating_docker_commands(self):
        outcome, docker = self.guard()
        for argv in (('pull', 'traefik:v3.7.16'), ('rm', '-f', 'coolify-proxy'),
                     ('network', 'create', '--attachable', 'coolify'),
                     ('exec', 'coolify-proxy', 'sh')):
            with self.subTest(argv=argv), self.assertRaises(proxy.GuardError):
                outcome.preflight_read(argv)
        self.assertEqual(docker.invocations, [])
        self.assertTrue(outcome.pristine())

    def test_qualified_network_commands_cannot_create_or_remove(self):
        for command in (('network', 'create', '--attachable', 'coolify'),
                        ('network', 'rm', 'coolify')):
            with self.subTest(command=command), tempfile.TemporaryDirectory() as directory:
                docker = FakeDocker()
                outcome = proxy.DockerOutcome(Path(directory), runner=docker,
                                              owner_uid=os.getuid(), network_ids={'coolify': NETWORK_ID})
                outcome.initialize()
                self.assertNotEqual(outcome.execute(command).returncode, 0)
                self.assertFalse(outcome.clean())
                self.assertEqual(docker.invocations, [])

    def test_qualified_connect_rejects_same_name_recreated_network(self):
        docker = FakeDocker((0, PROXY_ID), inspect_proxy(), (0, 'c' * 64 + ' coolify\n'))
        outcome = proxy.DockerOutcome(self.directory, runner=docker, owner_uid=os.getuid(),
                                      network_ids={'coolify': NETWORK_ID})
        outcome.initialize()
        self.assertNotEqual(outcome.execute(('network', 'connect', 'coolify', 'coolify-proxy')).returncode, 0)
        self.assertFalse(outcome.clean())
        self.assertEqual(len(docker.invocations), 3)

    def test_qualified_proxy_remove_rechecks_network_ids_before_writer(self):
        docker = FakeDocker((0, PROXY_ID), inspect_proxy(), (0, 'c' * 64 + ' coolify\n'))
        outcome = proxy.DockerOutcome(self.directory, runner=docker, owner_uid=os.getuid(),
                                      network_ids={'coolify': NETWORK_ID})
        outcome.initialize()
        self.assertNotEqual(outcome.execute(('rm', '-f', 'coolify-proxy')).returncode, 0)
        self.assertEqual(len(docker.invocations), 3)
        self.assertFalse(outcome.clean())
        self.assertFalse(any('rm' in argv for argv, _ in docker.invocations))

    def test_qualified_compose_up_requires_all_original_ids_before_writer(self):
        argv = ('compose', '-f', '/data/coolify/proxy/docker-compose.yml', 'up', '-d', '--wait', '--remove-orphans')
        for actual in (NETWORK_ID, 'c' * 64):
            with self.subTest(actual=actual), tempfile.TemporaryDirectory() as directory:
                docker = FakeDocker((0, actual + ' coolify\n'), (0, ''))
                outcome = proxy.DockerOutcome(Path(directory), runner=docker,
                                              owner_uid=os.getuid(), network_ids={'coolify': NETWORK_ID})
                outcome.initialize()
                result = outcome.execute(argv)
                self.assertEqual(result.returncode == 0, actual == NETWORK_ID)
                self.assertEqual(outcome.clean(), actual == NETWORK_ID)
                self.assertEqual(len(docker.invocations), 2 if actual == NETWORK_ID else 1)

    def test_expected_fallback_from_missing_error_page_sends_no_writer(self):
        outcome, docker = self.guard((0, ""), (0, ""))
        self.assertEqual(outcome.execute(("start", "coolify-proxy-error-pages")).returncode, 1)
        self.assertEqual(outcome.execute(("rm", "-f", "coolify-proxy-error-pages")).returncode, 0)
        self.assertTrue(outcome.clean())
        self.assertTrue(outcome.pristine())
        self.assertTrue(all("container" in argv and "ls" in argv for argv, _ in docker.invocations))

    def test_ipv6_fallback_removes_only_a_network_created_here(self):
        outcome, docker = self.guard((0, ""), (0, NETWORK_ID), (0, f"{NETWORK_ID} coolify\n"), (0, ""))
        self.assertEqual(outcome.execute(("network", "create", "--attachable", "--ipv6", "coolify")).returncode, 0)
        self.assertEqual(outcome.execute(("network", "rm", "coolify")).returncode, 0)
        self.assertEqual(docker.invocations[-1][0][-3:], ["network", "rm", NETWORK_ID])
        self.assertNotIn(NETWORK_ID, (self.directory / proxy.RECORD).read_text())
        self.assertTrue(outcome.clean())

    def test_network_removal_rejects_a_preexisting_network(self):
        outcome, docker = self.guard((0, f"{NETWORK_ID} coolify\n"))
        self.assertNotEqual(outcome.execute(("network", "rm", "coolify")).returncode, 0)
        self.assertEqual(len(docker.invocations), 1)
        self.assertFalse(outcome.clean())

    def test_non_root_bridge_reexecutes_only_the_mounted_docker_through_sudo(self):
        with (patch.object(proxy.os, "geteuid", return_value=1000),
              patch.object(proxy.os, "execve", side_effect=OSError) as execve):
            result = proxy.bridge_main(self.directory, self.directory / "docker-original", PULL)
        self.assertEqual(result, 125)
        execve.assert_called_once_with(
            "/usr/bin/sudo", ["/usr/bin/sudo", "-n", "--", "/usr/bin/docker", *PULL], proxy.CLIENT_ENV,
        )

    def test_unexpected_command_cannot_become_success_by_suppressing_the_error(self):
        outcome, docker = self.guard()
        self.assertNotEqual(outcome.execute(("--host", "tcp://foreign.invalid", *PULL)).returncode, 0)
        self.assertFalse(outcome.clean())
        self.assertEqual(docker.invocations, [])
