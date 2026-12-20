# FreedomNAS virtual machines module

Community module `vm`, package `freedomnas-module-vm`: virtual machines on the
NAS, with **QEMU on every edition**: KVM on Linux, NVMM on FreeBSD. The
backend comes from the edition's profile in `profiles/vm/`; the Python code
does not know which one it is talking to.

Published in the `dev` repositories of every edition, still in development.

## What it does today

The module so far:

- **Set up** installs the edition's hypervisor and prepares the `<pool>/vm`
  dataset on the chosen pool. A pool mounted nowhere (mountpoint `none` or `legacy`) gets
  the dataset mounted under the profile's `data_mount_base`
  (`/var/lib/freedomnas/data`, FreeBSD `/var/db/freedomnas/data`) as
  `<base>/<pool>/vm`; a definition or image is never written to a relative path.
- The page shows the hypervisor's state, whether the processor's virtualization
  works, and the machines the hypervisor knows about.
- The reconciler brings all of it back at boot, on any edition.
- The account that runs Set up joins the group that owns the accelerator:
  `kvm` (`/dev/kvm`) on Linux, `nvmm` (`/dev/nvmm`) on FreeBSD. It has to log
  out and back in first: a session keeps the groups it started with. The
  WebUI does not need this.

The page has the list of machines, and for the one selected a second menu.
Summary, Hardware and Console work: create, start, shut down, power off and remove
a machine, start it from an install image, edit its hardware (processors, memory,
firmware, chipset, video, boot order, CD drives, disks, networks), customize it
before installing, fetch the VirtIO drivers for a Windows image, and use its
screen in the browser.
Passthrough, Options and Snapshots are not there yet.

## What config.yaml holds

`modules.vm` holds what was asked for, never how a backend does it:

```yaml
vm:
  enabled: true
  pool: tank
  machines:
    win:
      cpus: 2
      memory_mb: 4096
      state: up
      uuid: 6f1c2e3a-0b1d-4c2e-8f3a-1234567890ab
      disks:
        - size_gb: 60
      nics:
        - bridge: fnas_bridge1
          mac: 52:54:00:aa:bb:cc
```

The reconciler turns each machine into the backend's own definition, using the
templates in the edition's profile: a file of QEMU arguments, run by
`bin/freedomnas-qemu-vm`, with the edition's accelerator and UEFI firmware. It creates a disk that is missing, never resizes or removes
one, and starts a machine whose state is `up`.

## Moving a machine between editions

Disks are raw sparse zvols named `<pool>/vm/<machine>/disk<N>`, so they travel
with the pool and need no conversion. Every machine has the same hardware on
every edition:

| Part | Standard |
|------|----------|
| Firmware | UEFI (default) or BIOS |
| Chipset | `pc` (default) or `q35` |
| Disks and networks | virtio (default) disks from PCI slot 4, then networks; SATA disks on an AHCI controller in slot 0x1e; e1000e networks |
| CD drives | up to two, on their own AHCI controller in slot 0x1d |
| Video and input | VGA (default) or virtio, USB tablet |
| Serial | one port |
| Identity | the uuid and MAC addresses in the record |

What a guest can still notice: the firmware's boot entries stay on the old
edition, so it must boot through the UEFI fallback path
(`\EFI\BOOT\BOOTX64.EFI`), and a few virtual chipset details differ.

## API

| Route | What it does |
|-------|--------------|
| `GET /api/vm/status` | The hypervisor, the pool, the bridges, the machines and the images |
| `POST /api/vm/setup` | Installs the hypervisor if needed and sets it up on `{pool}` (a job) |
| `POST /api/vm/machines` | Creates a machine from `{name, cpus, memory_mb, disks, nics}` |
| `POST /api/vm/machines/<name>/<action>` | `start`, `stop` (the guest shuts itself down) or `poweroff`, kept as what it does at boot |
| `POST /api/vm/machines/<name>/install` | Starts a stopped machine from `{iso}`, this once |
| `WS /api/vm/machines/<name>/console` | The machine's screen, after a first message with the credentials |
| `DELETE /api/vm/machines/<name>` | Removes a stopped machine; its disks stay unless `?destroy_disks=true` |
| `POST /api/vm/isos?name=<file>`, `POST /api/vm/isos/download`, `DELETE /api/vm/isos/<name>` | Upload, fetch or remove an install image |

Every route is described in freedomnas-docs, `docs/api/vm.md`.

## Still to build

1. Device passthrough through the IOMMU.

## Console and install images

Install images are in `<pool>/vm/.iso`: uploaded, or fetched from an address by
the NAS. A machine starts from one once: the record does not keep it. On FreeBSD
such a start waits for the console to connect, so an installer's first prompt is
not missed; the page connects by itself.

The console is noVNC in the browser, through a WebSocket of the WebUI that first
asks for the credentials and then bridges to the machine's VNC port. That port
listens on loopback only, so nothing is opened on the network. noVNC's core is
bundled in `modules/vm/frontend/static/novnc`, under the MPL-2.0, with its license.

## Network on FreeBSD

The module keeps a permanent tap, `vmhold<N>`, in each bridge machines use. Without
it, every machine's tap joining or leaving changes the capabilities the bridge
imposes on the network card, some cards reinitialise, and the NAS loses the network
for seconds, up to half a minute on the test box's Realtek. With it, starts and
stops lose no packets.

## Tests

```sh
python3 -m pytest tests
```

The tests expect `freedomnas-core` and `freedomnas-profiles` beside this repo.
