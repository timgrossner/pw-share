# pw-share

Stream a local PipeWire audio source to a virtual microphone on a remote Linux host over SSH. Raw PCM travels through the encrypted SSH connection; no network audio port is opened. The receiver needs a running PipeWire/PipeWire-Pulse session plus `pactl` and `pw-play`; the sender needs `pw-record` and SSH.

## Install

```sh
install -Dm755 bin/pw-share ~/.local/bin/pw-share
```

## Use

List local PipeWire nodes:

```sh
pw-share --list
```

Create `Network_Microphone` (sink) and `Network_Microphone_Input` (source) on the remote host, forwarding the local mic:

```sh
pw-share user@other-host --source alsa_input.pci-0000_00_1f.3-platform-sof_sdw.HiFi__Mic__source
```

On the receiving host, choose **Network_Microphone_Input** as the input device. Its raw sink monitor is also named `network_mic.monitor`.

Use a different virtual device name:

```sh
pw-share user@other-host --source alsa_input.example --device studio_feed
```

This publishes the capture source `studio_feed_input` and sink monitor `studio_feed.monitor`. Existing devices with these names are never removed or replaced; if a name collision is found, the receiver refuses to start.

Stop with Ctrl-C. The remote sink and source modules are unloaded in cleanup when the stream exits. If the SSH connection drops abruptly, the remote shell can be killed before its cleanup trap runs; stale devices can then be removed on that host using `pactl list short modules` to find IDs and `pactl unload-module ID`.

To retain the older behavior of playing directly into a remote sink instead of creating a virtual microphone:

```sh
pw-share user@other-host --source alsa_input.example --device none --sink alsa_output.example
```

Node names/serials can be listed locally with `pw-share --list`; use `wpctl status -n` on the receiver to list its nodes. SSH key authentication is recommended. The command streams one source, not a whole PipeWire graph; select a monitor source if you want to send an output mix. Defaults are 48 kHz stereo.

## Tests

```sh
python3 -m unittest discover -s tests -v
```
