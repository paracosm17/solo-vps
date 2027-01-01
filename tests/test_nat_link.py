from pathlib import Path
import json
import subprocess
import tempfile
import unittest

from scripts import nat_link as link


class PrivateLink(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        for name in ("identity", "host"):
            subprocess.run(["ssh-keygen","-q","-N","","-t","ed25519","-f",self.root/name], check=True)
        (self.root/"identity.pub").rename(self.root/"client.pub")
        key = link.pub((self.root/"host.pub").read_bytes())
        (self.root/"known_hosts").write_text("solo-entry "+key+"\n")
        subprocess.run(["openssl", "req", "-x509", "-nodes", "-newkey", "ec",
                        "-pkeyopt", "ec_paramgen_curve:prime256v1", "-keyout", self.root/"key",
                        "-out", self.root/"service.pem", "-days", "1", "-subj", "/CN=service.example.test",
                        "-addext", "subjectAltName=DNS:service.example.test"], capture_output=True, check=True)
        self.data = dict(gateway="entry.example.test", login="solo-link-demo", ssh_port=22, listen=12003,
                         target=12004, tls_name="service.example.test")
        self.config = self.root/"link.json"
        self.config.write_text(json.dumps(self.data))
        for path in self.root.iterdir():
            path.chmod(0o600)

    def test_exact_key_and_listener(self):
        p, pin, client, _, _ = link.profile(self.root)
        options, key = link.policy(p, client)
        for setting in ("MaxSessions 0", "PermitListen 127.0.0.1:12003", "PermitOpen none",
                        "AuthorizedKeysCommand none", "TrustedUserCAKeys none", "PubkeyAcceptedAlgorithms ssh-ed25519",
                        "AllowTcpForwarding remote", "GatewayPorts no", "AllowStreamLocalForwarding no"):
            self.assertIn(setting, options)
        self.assertIn('permitlisten="127.0.0.1:12003"', key)
        cmd = link.command(self.root,p)
        self.assertEqual(cmd.count("-R"),1)
        self.assertIn("127.0.0.1:12003:127.0.0.1:12004",cmd)
        self.assertIn("-oStrictHostKeyChecking=yes",cmd)
        self.config.write_text(json.dumps(dict(self.data,target=14000)))
        with self.assertRaises(ValueError):
            link.run(self.root,pin)

    def test_bad_input_and_ambiguity(self):
        for k,v in (("gateway","-oProxyCommand=x"), ("target",True), ("listen",22), ("target",65536),
                    ("login","root"), ("login","solo-link-x\nMatch all"), ("unknown","extra")):
            self.config.write_text(json.dumps(dict(self.data,**{k:v})))
            with self.assertRaises(ValueError):
                link.profile(self.root)
        self.config.write_text(json.dumps(self.data)[:-1]+',"target":12004}')
        with self.assertRaises(ValueError):
            link.profile(self.root)

    def test_symlinks_and_key_substitution(self):
        key = self.root/"known_hosts"
        key.write_text("solo-entry "+link.pub((self.root/"client.pub").read_bytes()))
        with self.assertRaises(ValueError):
            link.profile(self.root)
        key.unlink()
        key.symlink_to(self.root/"host.pub")
        with self.assertRaises(ValueError):
            link.profile(self.root)
