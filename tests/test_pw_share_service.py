#!/usr/bin/env python3
import importlib.machinery
import importlib.util
import os
import pathlib
import signal
import subprocess
import tempfile
import time
import unittest

SCRIPT = pathlib.Path(__file__).parents[1] / "bin" / "pw-share-service"
loader = importlib.machinery.SourceFileLoader("pw_share_service", str(SCRIPT))
spec = importlib.util.spec_from_loader("pw_share_service", loader)
pw_service = importlib.util.module_from_spec(spec)
import sys
sys.modules[spec.name] = pw_service
loader.exec_module(pw_service)


class ServiceConfigTests(unittest.TestCase):
    def test_build_commands_runs_forward_and_reverse_with_shared_settings(self):
        config = pw_service.ServiceConfig(
            host="radio@remote",
            source="alsa_input.mic",
            device="network_mic",
            sink="alsa_output.speakers",
            rate=44100,
            channels=1,
            sample_format="f32",
            latency="250ms",
        )
        forward, reverse = pw_service.build_commands(config, executable="/usr/bin/pw-share")
        self.assertEqual(forward, [
            "/usr/bin/pw-share", "radio@remote", "--source", "alsa_input.mic",
            "--device", "network_mic", "--rate", "44100", "--channels", "1",
            "--format", "f32", "--latency", "250ms",
        ])
        self.assertEqual(reverse, [
            "/usr/bin/pw-share", "radio@remote", "--reverse",
            "--rate", "44100", "--channels", "1", "--format", "f32",
            "--latency", "250ms", "--sink", "alsa_output.speakers",
        ])

    def test_load_config_requires_host_and_source(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = pathlib.Path(temp_dir) / "service.ini"
            path.write_text("[share]\nhost=radio@remote\n")
            with self.assertRaisesRegex(ValueError, "source"):
                pw_service.load_config(path)

    def test_install_creates_user_unit_and_example_config_without_overwriting(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = pathlib.Path(temp_dir)
            unit, config = pw_service.install_files(root / "bin" / "pw-share-service", root / "config")
            self.assertTrue(unit.is_file())
            self.assertTrue(config.is_file())
            self.assertIn("ExecStart=", unit.read_text())
            self.assertIn("host = user@remote-host", config.read_text())
            config.write_text("[share]\nhost=preserve\n")
            pw_service.install_files(root / "bin" / "pw-share-service", root / "config")
            self.assertEqual(config.read_text(), "[share]\nhost=preserve\n")


class ServiceLifecycleTests(unittest.TestCase):
    def test_child_failure_stops_the_other_stream_and_returns_failure(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = pathlib.Path(temp_dir)
            fake_bin = root / "bin"
            fake_bin.mkdir()
            record = root / "failure.log"
            fake = fake_bin / "pw-share"
            fake.write_text('''#!/usr/bin/env python3
import os, signal, sys, time
args = sys.argv[1:]
with open(os.environ["CALL_LOG"], "a") as f:
    f.write("START " + " ".join(args) + "\\n")
def stop(signum, *_):
    with open(os.environ["CALL_LOG"], "a") as f:
        f.write("STOP " + signal.Signals(signum).name + " " + " ".join(args) + "\\n")
    raise SystemExit(0)
signal.signal(signal.SIGINT, stop)
if "--reverse" in args:
    raise SystemExit(7)
while True:
    time.sleep(0.1)
''')
            fake.chmod(0o755)
            config = root / "service.ini"
            config.write_text("[share]\nhost=radio@remote\nsource=alsa_input.mic\n")
            env = dict(os.environ, PATH=f"{fake_bin}:{os.environ['PATH']}", CALL_LOG=str(record))
            result = subprocess.run([str(SCRIPT), "run", "--config", str(config), "--executable", str(fake)], env=env, timeout=8)
            self.assertNotEqual(result.returncode, 0)
            lines = record.read_text().splitlines()
            self.assertEqual(len([line for line in lines if line.startswith("START ")]), 2)
            self.assertEqual(len([line for line in lines if line.startswith("STOP SIGINT ")]), 1)

    def test_run_starts_both_streams_and_stops_peer_when_stopped(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = pathlib.Path(temp_dir)
            fake_bin = root / "bin"
            fake_bin.mkdir()
            record = root / "calls.log"
            fake_pw_share = fake_bin / "pw-share"
            fake_pw_share.write_text('''#!/usr/bin/env python3
import os, signal, sys, time
with open(os.environ["CALL_LOG"], "a") as f:
    f.write("START " + " ".join(sys.argv[1:]) + "\\n")
def stop(signum, *_):
    with open(os.environ["CALL_LOG"], "a") as f:
        f.write("STOP " + signal.Signals(signum).name + " " + " ".join(sys.argv[1:]) + "\\n")
    raise SystemExit(0)
signal.signal(signal.SIGTERM, stop)
signal.signal(signal.SIGINT, stop)
while True:
    time.sleep(0.1)
''')
            fake_pw_share.chmod(0o755)
            config = root / "service.ini"
            config.write_text("""[share]
host = radio@remote
source = alsa_input.mic
device = network_mic
sink = alsa_output.speakers
""")
            env = dict(os.environ, PATH=f"{fake_bin}:{os.environ['PATH']}", CALL_LOG=str(record))
            process = subprocess.Popen([str(SCRIPT), "run", "--config", str(config), "--executable", str(fake_pw_share)], env=env)
            try:
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    if record.exists() and len(record.read_text().splitlines()) >= 2:
                        break
                    time.sleep(0.05)
                self.assertTrue(record.exists(), "service did not launch child processes")
                starts = [line for line in record.read_text().splitlines() if line.startswith("START ")]
                self.assertEqual(len(starts), 2)
                self.assertTrue(any("--source alsa_input.mic" in line for line in starts))
                self.assertTrue(any("--reverse" in line for line in starts))
                process.send_signal(signal.SIGTERM)
                self.assertEqual(process.wait(timeout=5), 0)
                stops = [line for line in record.read_text().splitlines() if line.startswith("STOP ")]
                self.assertEqual(len(stops), 2)
                self.assertTrue(all(line.startswith("STOP SIGINT ") for line in stops))
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()


if __name__ == "__main__":
    unittest.main()
