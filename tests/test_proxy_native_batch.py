import os
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from scripts import solo_vps_proxy_batch as batch


class ProxyNativeBatchTests(unittest.TestCase):
    scope = Path('/var/lib/solo-vps/operation-guard/proxy-' + 'a' * 64)

    def setUp(self):
        self.run = self.enterContext(patch.object(batch.subprocess, 'run'))
        self.run.return_value = subprocess.CompletedProcess([], 0)

    def test_never_mounts_in_same_namespace_as_parent(self):
        with patch.object(batch, '_namespace', return_value=53):
            with self.assertRaises(batch.BatchError):
                batch.run_isolated(self.scope, 'ops', check_only=False)
        self.run.assert_not_called()

    def test_isolated_batch_preserves_original_inode_before_replacing_alias(self):
        files = self.enterContext(patch.object(batch, '_verify_files'))
        names = self.enterContext(patch.object(batch, '_check_docker_path'))
        with patch.object(batch, '_namespace', side_effect=[53, 54]):
            self.assertEqual(batch.run_isolated(self.scope, 'ops', check_only=False), 0)
        original, wrapper = self.scope / 'docker-original', self.scope / 'docker-wrapper'
        self.assertEqual(self.run.call_args_list[0].args[0], ['/usr/bin/mount', '--bind', '/usr/bin/docker', str(original)])
        self.assertEqual(self.run.call_args_list[1].args[0], ['/usr/bin/mount', '--bind', str(wrapper), '/usr/bin/docker'])
        self.assertEqual(self.run.call_args_list[2].args[0], batch.user_shell('ops') + ['-se'])
        files.assert_called_once_with(self.scope)
        names.assert_called_once_with('ops')
        sent_environment = self.run.call_args_list[2].kwargs['env']
        self.assertFalse(set(sent_environment) & {'DOCKER_HOST', 'BASH_ENV', 'SHELLOPTS'})

    def test_mount_failure_does_not_run_shell(self):
        with patch.object(batch, '_namespace', side_effect=[53, 54]), patch.object(batch, '_verify_files'):
            self.run.side_effect = subprocess.CalledProcessError(32, ['mount'])
            with self.assertRaises(subprocess.CalledProcessError):
                batch.run_isolated(self.scope, 'ops', check_only=False)
        self.run.assert_called_once()

    def test_launcher_validates_sudo_identity_and_starts_only_private_unshare(self):
        with patch.object(batch, '_admin', return_value='ops') as admin, patch.object(batch.os, 'geteuid', return_value=0):
            self.assertEqual(batch.launch(self.scope / 'native-launcher', ['--check']), 0)
        admin.assert_called_once_with(self.scope)
        argv = self.run.call_args.args[0]
        self.assertEqual(argv[:5], ['/usr/bin/unshare', '--mount', '--propagation', 'private', '--'])
        self.assertEqual(argv[5:], ['/usr/bin/python3', '-I', '-B', str(self.scope / 'native-launcher'), '--inside', '--check'])
        self.assertEqual(self.run.call_args.kwargs['env']['SUDO_USER'], os.environ.get('SUDO_USER', ''))
