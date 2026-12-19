# pw-share

Share audio between PipeWire hosts over encrypted SSH, with no network audio port.

## Install

```sh
install -Dm755 bin/pw-share ~/.local/bin/pw-share
install -Dm755 bin/pw-share-service ~/.local/bin/pw-share-service
```

The sending/capturing host needs `pw-record` and SSH. The receiving/playback host needs `pw-play` and SSH. For the forward virtual-microphone mode, the receiver also needs `pactl` and a PipeWire-Pulse session.

## Forward: local source to remote virtual microphone

Create a virtual sink and capture source on the remote host, forwarding the local mic:

```sh
pw-share user@other-host --source alsa_input.example
```

Select **Network_Microphone_Input** as an input on the remote machine. Name the device with `--device studio_feed`; this creates `studio_feed_input` and its playback sink. Existing same-name devices are not replaced. Stop with Ctrl-C; normally both temporary modules are unloaded.

To play into a remote output sink directly rather than create a virtual microphone:

```sh
pw-share user@other-host --source alsa_input.example --device none --sink alsa_output.example
```

## Reverse: remote playback to local speakers/headphones

Capture the remote host's playback and play it through this host's default output:

```sh
pw-share user@other-host --reverse
```

Select a particular remote output sink when needed:

```sh
pw-share user@other-host --reverse --sink alsa_output.example
```

This mode asks remote `pw-record` to capture the sink's output monitor (`stream.capture.sink=true`) and streams raw PCM back over SSH to local `pw-play`. The remote PipeWire session is the one belonging to the SSH user; ensure that account can access its PipeWire session. The `--sink` option here selects the **remote output being captured**.

## Run both directions as a service

Install a user-level systemd unit and a private example config:

```sh
pw-share-service install
```

Edit `~/.config/pw-share/service.ini` and set `host` and your local `source`. Then control both streams together:

```sh
pw-share-service start
pw-share-service status
pw-share-service stop
```

`pw-share-service restart` restarts both directions after config edits. The service stops the paired stream if either direction exits and systemd restarts the pair on failure. Enable automatic start at login separately with:

```sh
systemctl --user enable --now pw-share.service
```

The service uses the current user's SSH keys and PipeWire session. The local `source` is used in the forward direction. `sink` (optional) names the remote playback sink captured by reverse mode; blank means remote default output. Service control never writes or replaces an existing service config.

## Common options

- `--rate 48000`, `--channels 2`, `--format s16|f32` set the PCM wire format; both ends use the same values.
- `--latency 100ms` sets the PipeWire stream latency.
- `--list` lists local PipeWire nodes; use `wpctl status -n` on the remote host to list remote sinks.

To stream an output mix forward, select a monitor source with `--source`; reverse mode captures an output sink directly. SSH key authentication is recommended.

## Tests

```sh
python3 -m unittest discover -s tests -v
```
