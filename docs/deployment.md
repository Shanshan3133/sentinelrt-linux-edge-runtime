# Signed OTA and managed deployment

## Release layout and HTTPS

Publish one version directory on an HTTPS server you control:

```text
/releases/v2/manifest.json
/releases/v2/manifest.sig
/releases/v2/payload
```

Use the README manifest/signing commands; copy the runtime binary to `payload`.
The Ed25519 private release key never goes onto the edge device or web server.
Provision the public key through a trusted channel. Downloaded metadata must
verify before payload retrieval. Size limits apply to every response; redirects
must stay on the same origin. System TLS trust is used by default; `--ca-file`
accepts an explicitly provisioned private CA. There is no TLS verification bypass.
`--allow-local-http` is limited to loopback hosts for local tests.

```bash
python3 -m sentinelrt.cli ota --root device \
  --release-url https://updates.example.org/releases/v2/ \
  --public-key /etc/sentinelrt/release-public.pem \
  -- python3 scripts/health_check.py
```

Replace the example URL with a server containing your signed release. No default
server, account or private signing key is bundled.

## Install and switch the running service

On a dedicated systemd machine, first build the project and run:

```bash
sudo bash deploy/install.sh
sudo install -d -m 0755 /etc/sentinelrt
sudo install -m 0644 YOUR_RELEASE_PUBLIC_KEY.pem /etc/sentinelrt/release-public.pem
cd /opt/sentinelrt
sudo python3 -m sentinelrt.cli ota --root /var/lib/sentinelrt \
  --release-url https://updates.example.org/releases/v2/ \
  --public-key /etc/sentinelrt/release-public.pem --service-unit sentinelrt-slot \
  -- python3 scripts/health_check.py
systemctl status sentinelrt-slot@A.service sentinelrt-slot@B.service
cat /var/lib/sentinelrt/state.json
```

The installer creates an unprivileged `sentinelrt` account, installs code and
templates, and enables boot recovery. It does not provision a release or start
an unverified payload. A/B application state and health files live under
`/var/lib/sentinelrt`; state, slots, code and public keys remain administrator-
controlled. Only `/var/lib/sentinelrt/health` is writable by the service account.

Managed transaction sequence:

1. Recover any interrupted managed transaction using the same service prefix.
2. Verify/stage inactive payload, stopping any stale inactive service first.
3. Persist pending state and run the preflight health command.
4. Stop previous service, start candidate service, wait for successful runtime
   cycles and a five-second health observation window.
5. Require unit ActiveState, matching MainPID, matching payload digest and fresh
   workload success before committing state.
6. If activation or observation fails, stop candidate and restart previous.
   Failed rollback leaves pending state so a later recovery can retry visibly.

`sentinelrt.agent` repeatedly supervises finite runtime cycles and records their
health. systemd owns the agent's process tree and applies resource limits. On
reboot, the recovery unit restores interrupted trials or starts the committed
slot. Instance templates should not be separately enabled: recovery chooses the
correct slot from durable state. Explicit recovery:

```bash
cd /opt/sentinelrt
sudo python3 -m sentinelrt.cli recover --root /var/lib/sentinelrt \
  --service-unit sentinelrt-slot
```

This is an application-level OTA implementation. It does not replace the kernel,
root filesystem, firmware or bootloader. After the health observation window
commits a version, subsequent failures use systemd restart policy; they do not
silently lower the committed version high-water mark. Physical power-loss,
flash wear and the actual robot's safety behavior need hardware acceptance.

## CI and target acceptance

The normal CI builds Release/debug-sanitized variants and runs unprivileged
tests. The manual kernel workflow prepares a disposable hosted runner for cgroup
and vcan tests. To exercise all tests on a prepared dedicated systemd VM:

```bash
sudo env SENTINEL_CGROUP_PARENT=/sys/fs/cgroup/sentinelrt-lab \
  SENTINEL_CAN_INTERFACE=vcan0 SENTINEL_OBSERVABILITY=1 SENTINEL_SYSTEMD=1 \
  bash scripts/acceptance.sh
```

This requires a delegated cgroup parent, a configured vcan interface, perf/BPF
permissions, bpftrace, bash, and OpenSSL. Tests create a temporary systemd unit
under `/run/systemd/system` only when `SENTINEL_SYSTEMD=1` is explicitly set.
Review test skips rather than treating an exit-0 suite as complete coverage.
