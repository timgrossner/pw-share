#!/usr/bin/env python3
import importlib.machinery
import importlib.util
import os
import pathlib
import tempfile
import unittest
from unittest import mock

SCRIPT = pathlib.Path(__file__).parents[1] / "bin" / "pw-share"
loader = importlib.machinery.SourceFileLoader("pw_share", str(SCRIPT))
spec = importlib.util.spec_from_loader("pw_share", loader)
pw_share = importlib.util.module_from_spec(spec)
loader.exec_module(pw_share)


class RemoteCommandTests(unittest.TestCase):
    def test_remote_player_receives_raw_audio_on_selected_sink(self):
        command = pw_share.remote_player_command(rate=48000, channels=2, sink="alsa_output.sink name")
        self.assertIn("--raw", command)
        self.assertIn("--rate 48000", command)
        self.assertIn("--channels 2", command)
        self.assertIn("--target 'alsa_output.sink name'", command)
        self.assertTrue(command.endswith("-"))

    def test_remote_player_command_has_no_sink_when_default_requested(self):
        command = pw_share.remote_player_command(rate=44100, channels=1, sink=None)
        self.assertNotIn("--target", command)
        self.assertIn("--rate 44100", command)
        self.assertIn("--channels 1", command)

    def test_remote_command_creates_virtual_sink_and_source_with_cleanup(self):
        command = pw_share.remote_command(48000, 2, "s16", device_name="network_mic")
        self.assertIn("module-null-sink", command)
        self.assertIn("sink_name=$device", command)
        self.assertIn("module-remap-source", command)
        self.assertIn("master=$device.monitor", command)
        self.assertIn("source_name=${device}_input", command)
        self.assertIn("--target network_mic", command)
        self.assertLess(command.index('pactl unload-module "$source_module"'), command.index('pactl unload-module "$sink_module"'))
        self.assertIn("trap cleanup EXIT", command)

    def test_remote_command_rejects_an_existing_device_before_changes(self):
        command = pw_share.remote_command(48000, 2, "s16", device_name="network_mic")
        self.assertIn("refusing to remove or overwrite it", command)

    def test_virtual_device_stream_runs_and_unloads_modules(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            bindir = pathlib.Path(temp_dir)
            log = bindir / "calls.log"
            pactl = bindir / "pactl"
            pw_play = bindir / "pw-play"
            pactl.write_text('''#!/bin/sh
printf '%s\\n' "$*" >> "$CALL_LOG"
case "$1 $2" in
  'list short') exit 0 ;;
  'load-module module-null-sink') echo 101 ;;
  'load-module module-remap-source') echo 102 ;;
esac
''')
            pw_play.write_text('''#!/bin/sh
printf '%s\\n' "pw-play $*" >> "$CALL_LOG"
cat >/dev/null
''')
            pactl.chmod(0o755)
            pw_play.chmod(0o755)
            env = dict(os.environ, PATH=f"{bindir}:{os.environ['PATH']}", CALL_LOG=str(log))
            command = pw_share.remote_command(48000, 2, "s16", device_name="network_mic")
            result = pw_share.subprocess.run(["bash", "-c", command], input=b"pcm", capture_output=True, env=env)
            self.assertEqual(result.returncode, 0, result.stderr.decode())
            calls = log.read_text().splitlines()
            self.assertIn("load-module module-null-sink sink_name=network_mic sink_properties=device.description=Network_Microphone", calls)
            self.assertIn("load-module module-remap-source master=network_mic.monitor source_name=network_mic_input source_properties=device.description=Network_Microphone_Input", calls)
            self.assertIn("pw-play --raw --rate 48000 --channels 2 --format s16 --target network_mic -", calls)
            self.assertLess(calls.index("unload-module 102"), calls.index("unload-module 101"))

    def test_direct_remote_playback_can_still_select_a_sink(self):
        command = pw_share.remote_command(48000, 2, "s16", sink="alsa_output.speakers", device_name=None)
        self.assertIn("--target alsa_output.speakers", command)
        self.assertNotIn("module-null-sink", command)

    @mock.patch.object(pw_share.shutil, "which", return_value="/usr/bin/mock")
    @mock.patch.object(pw_share.subprocess, "Popen")
    def test_cli_wires_source_capture_to_ssh_and_cleans_up(self, popen, _which):
        recorder = mock.Mock()
        recorder.stdout = mock.Mock()
        recorder.poll.return_value = None
        recorder.wait.side_effect = lambda **_kwargs: setattr(recorder, "returncode", 0)
        recorder.poll.side_effect = lambda: recorder.returncode
        player = mock.Mock()
        player.wait.return_value = 0
        player.poll.return_value = 0
        popen.side_effect = [recorder, player]

        self.assertEqual(pw_share.main(["radio@other", "--source", "alsa_input.mic", "--sink", "alsa_output.sink", "--device", "none"]), 0)
        capture = popen.call_args_list[0].args[0]
        transmit = popen.call_args_list[1].args[0]
        self.assertEqual(capture[0], "pw-record")
        self.assertIn("alsa_input.mic", capture)
        self.assertEqual(transmit[:3], ["ssh", "-T", "radio@other"])
        self.assertIn("--target alsa_output.sink", transmit[3])
        self.assertIs(popen.call_args_list[1].kwargs["stdin"], recorder.stdout)
        recorder.stdout.close.assert_called_once()
        recorder.terminate.assert_called_once()

    def test_reverse_requires_an_ssh_host(self):
        with self.assertRaises(SystemExit) as exc:
            pw_share.main(["--reverse"])
        self.assertEqual(exc.exception.code, 2)

    @mock.patch.object(pw_share.shutil, "which", return_value="/usr/bin/mock")
    @mock.patch.object(pw_share.subprocess, "Popen")
    def test_reverse_cli_streams_remote_sink_monitor_to_local_playback(self, popen, _which):
        remote = mock.Mock()
        remote.stdout = mock.Mock()
        remote.wait.return_value = 0
        remote.poll.side_effect = [None, 0]
        local = mock.Mock()
        local.wait.return_value = 0
        local.poll.return_value = 0
        popen.side_effect = [remote, local]

        self.assertEqual(pw_share.main(["radio@remote", "--reverse", "--sink", "alsa_output.remote"]), 0)
        capture = popen.call_args_list[0].args[0]
        playback = popen.call_args_list[1].args[0]
        self.assertEqual(capture[:3], ["ssh", "-T", "radio@remote"])
        self.assertIn("pw-record", capture[3])
        self.assertIn('stream.capture.sink', capture[3])
        self.assertIn("--target alsa_output.remote", capture[3])
        self.assertIn("--latency 100ms", capture[3])
        self.assertEqual(playback[:2], ["pw-play", "--raw"])
        self.assertIs(popen.call_args_list[1].kwargs["stdin"], remote.stdout)
        remote.stdout.close.assert_called_once()
        remote.terminate.assert_called_once()

    def test_reverse_transport_carries_remote_pcm_into_local_player(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            bindir = pathlib.Path(temp_dir)
            received = bindir / "received.pcm"
            remote_call = bindir / "remote-args.txt"
            ssh = bindir / "ssh"
            recorder = bindir / "pw-record"
            player = bindir / "pw-play"
            ssh.write_text('''#!/bin/sh
[ "$1" = "-T" ] || exit 10
[ "$2" = "radio@remote" ] || exit 11
exec bash -c "$3"
''')
            recorder.write_text('''#!/bin/sh
printf '%s\\n' "$*" > "$REMOTE_ARGS"
printf '\\001\\002\\003\\004'
''')
            player.write_text('''#!/bin/sh
[ "$1" = "--raw" ] || exit 20
cat > "$RECEIVED_PCM"
''')
            for path in (ssh, recorder, player):
                path.chmod(0o755)
            env = dict(os.environ, PATH=f"{bindir}:{os.environ['PATH']}", RECEIVED_PCM=str(received), REMOTE_ARGS=str(remote_call))
            result = pw_share.subprocess.run([str(SCRIPT), "radio@remote", "--reverse", "--sink", "alsa_output.remote"], capture_output=True, env=env, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr.decode())
            self.assertEqual(received.read_bytes(), bytes([1, 2, 3, 4]))
            args = remote_call.read_text()
            self.assertIn("--target alsa_output.remote", args)
            self.assertIn('stream.capture.sink', args)

    def test_cli_requires_host_and_source(self):
        with self.assertRaises(SystemExit) as exc:
            pw_share.main([])
        self.assertEqual(exc.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
