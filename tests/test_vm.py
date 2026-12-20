import pytest

import vm
from conftest import FakeConfig, FakeEngine


def test_set_up_installs_the_packages_prepares_the_dataset_and_records_only_the_pool(engine):
    engine.failing.add(("vm", "installed_check"))
    config = FakeConfig()
    vm.setup(engine, config, "tank")
    installed = [kw["package_name"] for c, a, kw in engine.calls if a == "install"]
    assert installed == engine.section["packages"]
    assert ("vm", "dataset_ensure", {"dataset": "tank/vm"}) in engine.calls
    assert config.get_module_config("vm") == {"enabled": True, "pool": "tank"}


def test_set_up_refuses_a_pool_that_does_not_exist(engine):
    with pytest.raises(vm.VmError):
        vm.setup(engine, FakeConfig(), "other")
    assert "vm.dataset_ensure" not in engine.actions()


def test_a_pool_name_cannot_carry_a_command(engine):
    with pytest.raises(vm.VmError):
        vm.check_pool(engine, "tank; reboot")


def test_a_stopped_service_is_started_and_a_running_one_left_alone(engine):
    engine.section["services"] = ["example"]
    vm.prepare(engine, "tank")
    assert "services.start" not in engine.actions()
    engine.outputs[("services", "is_running")] = "no\n"
    vm.prepare(engine, "tank")
    assert "services.start" in engine.actions()


def test_init_packages_follow_the_init_system():
    engine = FakeEngine("artix")
    engine.section["init_packages"] = {"dinit": ["example-dinit"]}
    engine.init_system = "dinit"
    vm.install(engine)
    assert "example-dinit" in [kw["package_name"] for c, a, kw in engine.calls if a == "install"]


@pytest.mark.parametrize("edition", ["debian", "arch", "artix", "void", "gentoo"])
def test_linux_runs_qemu_with_kvm_and_no_libvirt(edition):
    section = FakeEngine(edition).section
    assert not any("libvirt" in p or "dnsmasq" in p for p in section["packages"]) and section["services"] == []
    assert section["access_group"] == "kvm" and "/dev/kvm" in section["accel_check"]
    for key in ("installed_check", "list", "define", "start", "stop", "poweroff", "undefine", "install", "vnc_address"):
        assert " sh /usr/lib/freedomnas/modules/vm/bin/freedomnas-qemu-vm " in section[key]
        assert "FNVM_QEMU=/usr/bin/qemu-system-x86_64" in section[key]


def test_machines_are_read_from_the_list(engine):
    engine.outputs[("vm", "list")] = "win\trunning\ndebian\tstopped\n"
    assert vm.machines(engine) == [{"name": "win", "state": "running"}, {"name": "debian", "state": "stopped"}]


def test_a_hypervisor_that_does_not_answer_is_not_an_empty_list():
    engine = FakeEngine(failing={("vm", "list")})
    assert vm.machines(engine) is None
    assert vm.status(engine, FakeConfig({"enabled": True}))["running"] is False


def test_reconcile_without_a_setup_does_nothing(engine):
    assert vm.reconcile(engine, {}) == []
    assert engine.calls == []


def test_reconcile_rebuilds_the_hypervisor_from_the_pool_alone():
    engine = FakeEngine("freebsd")
    assert vm.reconcile(engine, {"enabled": True, "pool": "tank"}) == []
    assert ("vm", "configure", {"dataset": "tank/vm"}) in engine.calls


def test_reconcile_reports_a_hypervisor_still_missing_after_its_installation():
    engine = FakeEngine(failing={("vm", "installed_check")})
    results = vm.reconcile(engine, {"enabled": True, "pool": "tank"})
    assert [r.action for r in results] == ["vm.install", "vm.installed"]
    assert results[1].target_state == "failed" and "vm.dataset_ensure" not in engine.actions()


def test_reconcile_reports_a_pool_that_is_gone(engine):
    [result] = vm.reconcile(engine, {"enabled": True, "pool": "other"})
    assert result.target_state == "failed" and "other" in result.error


def test_reconcile_waits_for_a_hypervisor_that_has_just_started(monkeypatch, engine):
    monkeypatch.setattr(vm.time, "sleep", lambda seconds: None)
    replies = iter([None, None, []])
    monkeypatch.setattr(vm, "machines", lambda engine: next(replies))
    assert vm.reconcile(engine, {"enabled": True, "pool": "tank"}) == []


def test_reconcile_reports_a_hypervisor_that_does_not_answer(monkeypatch):
    monkeypatch.setattr(vm.time, "sleep", lambda seconds: None)
    engine = FakeEngine(failing={("vm", "list")})
    [result] = vm.reconcile(engine, {"enabled": True, "pool": "tank"})
    assert (result.action, result.target_state) == ("vm.hypervisor", "failed")


UUID = "6f1c2e3a-0b1d-4c2e-8f3a-1234567890ab"
MACHINE = {"cpus": 2, "memory_mb": 2048, "state": "down", "uuid": UUID,
           "disks": [{"size_gb": 20}, {"size_gb": 100}], "nics": [{"bridge": "fnas_bridge1", "mac": "52:54:00:aa:bb:cc"}]}
ASKED = {"cpus": 2, "memory_mb": 2048, "disks": [{"size_gb": 20}], "nics": [{"bridge": "fnas_bridge1"}]}


def ready(records=None):
    return FakeConfig({"enabled": True, "pool": "tank", "machines": records or {}})


FULL = {**MACHINE, "firmware": "uefi", "chipset": "pc", "video": "vga", "boot": "disk", "cdroms": [],
        "disks": [{"id": 0, "size_gb": 20, "bus": "virtio"}, {"id": 1, "size_gb": 100, "bus": "virtio"}],
        "nics": [{"bridge": "fnas_bridge1", "mac": "52:54:00:aa:bb:cc", "model": "virtio"}]}


def test_the_record_keeps_only_its_neutral_fields_with_their_defaults():
    assert vm.check_machine("win", {**MACHINE, "zvol": "tank/other", "loader": "grub"}) == FULL
    assert vm.check_machine("win", FULL) == FULL


@pytest.mark.parametrize("name, change", [
    ("Win 10", {}), ("a;b", {}), ("x" * 32, {}), ("ok", {"cpus": 0}), ("ok", {"cpus": True}), ("ok", {"memory_mb": 1}),
    ("ok", {"state": "paused"}), ("ok", {"uuid": "nope"}), ("ok", {"disks": []}), ("ok", {"disks": [{"size_gb": 0}]}),
    ("ok", {"disks": ["x"]}), ("ok", {"nics": [{"bridge": "br0'/><evil", "mac": "52:54:00:aa:bb:cc"}]}), ("ok", {"nics": [{}]}),
    ("ok", {"nics": [{"bridge": "br0", "mac": "52:54:00:aa:bb:cc'/>"}]}),
    ("ok", {"firmware": "coreboot"}), ("ok", {"chipset": "isapc"}), ("ok", {"video": "cirrus"}),
    ("ok", {"boot": "net"}), ("ok", {"cdroms": ["a.iso", "b.iso", "c.iso"]}), ("ok", {"cdroms": ["../a.iso"]}),
    ("ok", {"disks": [{"size_gb": 1, "bus": "scsi"}]}), ("ok", {"disks": [{"size_gb": 1, "id": 0}, {"size_gb": 1, "id": 0}]}),
    ("ok", {"disks": [{"size_gb": 1, "bus": "sata"}] * 7}),
    ("ok", {"nics": [{"bridge": "br0", "mac": "52:54:00:aa:bb:cc", "model": "rtl8139"}]}),
    ("ok", {"nics": [{"bridge": "br0", "mac": "52:54:00:aa:bb:cc"}] * 2}),
])
def test_a_bad_record_is_refused(name, change):
    with pytest.raises(vm.VmError):
        vm.check_machine(name, {**MACHINE, **change})


@pytest.mark.parametrize("edition, code", [
    ("debian", "/usr/share/OVMF/OVMF_CODE_4M.fd"), ("arch", "/usr/share/edk2/x64/OVMF_CODE.4m.fd"),
    ("void", "/usr/share/edk2/x64/OVMF_CODE.4m.fd"), ("gentoo", "/usr/share/edk2/OvmfX64/OVMF_CODE.fd"),
])
def test_qemu_on_linux_gets_kvm_its_firmware_and_the_same_hardware(edition, code):
    freebsd = vm.definition(FakeEngine("freebsd"), "tank", "win", MACHINE).splitlines()
    lines = vm.definition(FakeEngine(edition), "tank", "win", MACHINE).splitlines()
    assert "pc,accel=kvm" in lines and any(line.endswith("file=" + code) for line in lines)
    assert "#vars " + code.replace("CODE", "VARS") in lines
    keep = [line for line in freebsd if "nvmm" not in line and not line.startswith(("#vars", "if=pflash,format=raw,unit=0"))]
    assert keep == [line for line in lines if "kvm" not in line and not line.startswith(("#vars", "if=pflash,format=raw,unit=0"))]


def test_qemu_on_freebsd_gets_the_same_identity_and_hardware():
    lines = vm.definition(FakeEngine("freebsd"), "tank", "win", MACHINE).splitlines()
    assert ["-uuid", UUID] == lines[lines.index("-uuid"):lines.index("-uuid") + 2]
    assert "pc,accel=nvmm" in lines and ["-smp", "2"] == lines[lines.index("-smp"):lines.index("-smp") + 2]
    assert ["-m", "2048"] == lines[lines.index("-m"):lines.index("-m") + 2]
    assert any(line.startswith("if=pflash") and "readonly=on" in line for line in lines)
    assert any(line.startswith("file=/dev/zvol/tank/vm/win/disk1,") for line in lines)
    assert "#tap 52:54:00:aa:bb:cc fnas_bridge1" in lines
    assert any("mac=52:54:00:aa:bb:cc" in line and "virtio-net-pci" in line for line in lines)


def test_a_new_machine_gets_an_identity_that_stays_in_its_record():
    engine, config = FakeEngine(), ready()
    created = vm.create_machine(engine, config, "win", {**ASKED, "uuid": "ignored", "state": "up"})
    record = config.get_module_config("vm")["machines"]["win"]
    assert record == created and record["state"] == "down" and record["uuid"] != "ignored"
    assert record["nics"][0]["mac"].startswith("52:54:00:")
    assert "vm.define" in engine.actions()


def test_a_machine_cannot_be_created_twice_or_before_the_set_up(engine):
    config = ready({"win": MACHINE})
    with pytest.raises(vm.VmError):
        vm.create_machine(engine, config, "win", ASKED)
    with pytest.raises(vm.VmError):
        vm.create_machine(engine, FakeConfig(), "other", ASKED)
    engine.outputs[("vm", "list")] = "other\tstopped\n"
    with pytest.raises(vm.VmError):
        vm.create_machine(engine, ready(), "other", ASKED)


@pytest.mark.parametrize("action, state", [("start", "up"), ("stop", "down"), ("poweroff", "down")])
def test_an_action_is_kept_as_the_state_to_restore(engine, action, state):
    config = ready({"win": {**MACHINE, "state": "up" if state == "down" else "down"}})
    vm.machine_action(engine, config, "win", action)
    assert ("vm", action, {"name": "win"}) in engine.calls
    assert config.get_module_config("vm")["machines"]["win"]["state"] == state


def test_a_stopped_machine_starts_from_a_fresh_definition(engine):
    vm.machine_action(engine, ready({"win": MACHINE}), "win", "start")
    writes = [i for i, c in enumerate(engine.calls) if c[:2] == ("vm", "definition_write")]
    assert writes and writes[-1] < engine.calls.index(("vm", "start", {"name": "win"}))
    engine.calls.clear()
    engine.outputs[("vm", "list")] = "win\trunning\n"
    vm.machine_action(engine, ready({"win": MACHINE}), "win", "start")
    assert not any(c[:2] == ("vm", "definition_write") for c in engine.calls)


def test_a_failed_action_does_not_change_the_state():
    engine, config = FakeEngine(failing={("vm", "start")}), ready({"win": MACHINE})
    with pytest.raises(Exception):
        vm.machine_action(engine, config, "win", "start")
    assert config.get_module_config("vm")["machines"]["win"]["state"] == "down"


def test_an_unknown_action_is_refused(engine):
    with pytest.raises(vm.VmError):
        vm.machine_action(engine, ready({"win": MACHINE}), "win", "reboot; rm")


def test_removing_a_machine_keeps_its_disks_unless_asked(engine):
    config = ready({"win": MACHINE})
    vm.remove_machine(engine, config, "win")
    assert "vm.undefine" in engine.actions() and "vm.dataset_destroy" not in engine.actions()
    assert config.get_module_config("vm")["machines"] == {}
    config = ready({"win": MACHINE})
    vm.remove_machine(engine, config, "win", destroy_disks=True)
    assert ("vm", "dataset_destroy", {"dataset": "tank/vm/win"}) in engine.calls


def test_a_running_machine_is_not_removed(engine):
    engine.outputs[("vm", "list")] = "win\trunning\n"
    config = ready({"win": MACHINE})
    with pytest.raises(vm.VmError):
        vm.remove_machine(engine, config, "win", destroy_disks=True)
    assert "vm.undefine" not in engine.actions() and "vm.dataset_destroy" not in engine.actions()


def test_reconcile_builds_the_machine_and_starts_it_only_when_up():
    engine = FakeEngine("freebsd")
    desired = {"enabled": True, "pool": "tank", "machines": {"win": MACHINE, "linux": {**MACHINE, "state": "up"}}}
    results = vm.reconcile(engine, desired)
    assert [(r.action, r.target_state) for r in results] == [("vm.machines.linux", "applied"), ("vm.machines.win", "applied")]
    assert ("vm", "disk_ensure", {"zvol": "tank/vm/win/disk1", "size_gb": 100}) in engine.calls
    assert [kw["name"] for c, a, kw in engine.calls if a == "start"] == ["linux"]


def test_reconcile_leaves_a_running_machine_alone():
    engine = FakeEngine()
    engine.outputs[("vm", "list")] = "win\trunning\n"
    vm.reconcile(engine, {"enabled": True, "pool": "tank", "machines": {"win": {**MACHINE, "state": "up"}}})
    assert "vm.start" not in engine.actions()


def test_one_bad_machine_does_not_stop_the_others():
    desired = {"enabled": True, "pool": "tank", "machines": {"bad": {"cpus": 0}, "good": MACHINE}}
    results = vm.reconcile(FakeEngine(), desired)
    assert [r.target_state for r in results] == ["failed", "applied"]


def test_status_shows_records_and_machines_it_did_not_make(engine):
    engine.outputs[("vm", "list")] = "win\trunning\nother\tstopped\n"
    shown = vm.status(engine, ready({"win": MACHINE}))["machines"]
    assert [(m["name"], m["state"], m.get("foreign", False)) for m in shown] == [("win", "running", False), ("other", "stopped", True)]


def test_set_up_puts_its_administrator_in_the_access_group_and_not_in_its_record(engine):
    engine.outputs[("users", "group_exists")] = "kvm:x:78:\n"
    config = FakeConfig(users=[{"username": "sarah", "groups": [], "admin": True},
                               {"username": "mario", "groups": []}])
    vm.setup(engine, config, "tank", "sarah")
    assert ("users", "add_to_group", {"username": "sarah", "group": "kvm"}) in engine.calls
    assert config.get_user("sarah")["groups"] == []
    shown = vm.status(engine, config)
    assert shown["access_group"] == "kvm" and shown["access_members"] == ["sarah"]


def test_an_account_that_does_not_administer_never_joins_the_access_group(engine):
    engine.outputs[("users", "group_exists")] = "kvm:x:78:\n"
    config = FakeConfig(users=[{"username": "mario", "groups": []}])
    vm.grant_access(engine, config, "mario")
    assert "users.add_to_group" not in engine.actions()


def test_an_account_already_in_the_group_is_left_alone(engine):
    engine.outputs[("users", "group_exists")] = "kvm:x:78:\n"
    engine.outputs[("users", "list_groups")] = "sarah wheel kvm"
    config = FakeConfig(users=[{"username": "sarah", "groups": [], "admin": True}])
    vm.grant_access(engine, config, "sarah")
    assert "users.add_to_group" not in engine.actions()


def test_a_missing_group_or_a_failure_does_not_stop_the_set_up_or_touch_the_record():
    config = FakeConfig(users=[{"username": "sarah", "groups": [], "admin": True}])
    engine = FakeEngine()
    vm.setup(engine, config, "tank", "sarah")
    assert "users.add_to_group" not in engine.actions() and config.get_user("sarah")["groups"] == []
    engine = FakeEngine(failing={("users", "add_to_group")})
    engine.outputs[("users", "group_exists")] = "kvm:x:78:\n"
    vm.setup(engine, config, "tank", "sarah")
    assert config.get_module_config("vm")["enabled"] and config.get_user("sarah")["groups"] == []


def test_freebsd_gives_its_administrator_the_nvmm_group():
    engine = FakeEngine("freebsd")
    engine.outputs[("users", "group_exists")] = "nvmm:*:402:\n"
    config = FakeConfig(users=[{"username": "sarah", "groups": [], "admin": True}])
    vm.setup(engine, config, "tank", "sarah")
    assert ("users", "add_to_group", {"username": "sarah", "group": "nvmm"}) in engine.calls
    assert vm.status(engine, config)["access_group"] == "nvmm"


def test_status_gives_the_page_what_it_shows(engine):
    engine.outputs[("vm", "list")] = "win\trunning\n"
    engine.outputs[("vm", "bridges_list")] = "fnas_bridge1\nbr0\n"
    status = vm.status(engine, ready({"win": MACHINE}))
    assert status["bridges"] == ["br0", "fnas_bridge1"]
    [win] = status["machines"]
    assert win["dataset"] == "tank/vm/win" and win["nics"] == FULL["nics"] and win["pending"] is False


def test_status_passes_the_console_note_of_the_profile(engine):
    status = vm.status(engine, ready({"win": MACHINE}))
    assert "console_note" in status and "console_note_code" in status


def test_a_machine_told_to_stop_that_still_runs_is_stopping(engine):
    engine.outputs[("vm", "list")] = "win\trunning\nother\trunning\n"
    records = {"win": MACHINE, "other": {**MACHINE, "state": "up"}}
    shown = {m["name"]: m for m in vm.status(engine, ready(records))["machines"]}
    assert shown["win"]["stopping"] is True and shown["win"]["state"] == "running"
    assert shown["other"]["stopping"] is False


@pytest.fixture
def store(tmp_path):
    (tmp_path / ".iso").mkdir()
    engine = FakeEngine()
    engine.outputs[("vm", "dataset_mountpoint")] = str(tmp_path) + "\n"
    return engine, tmp_path / ".iso"


@pytest.mark.parametrize("given, clean", [
    ("debian 13 (netinst).ISO", "debian-13-netinst-.ISO"), ("/x/y/alpine.iso", "alpine.iso"), ("../../etc/a.iso", "a.iso"),
])
def test_an_image_name_is_made_safe(given, clean):
    assert vm.clean_iso_name(given) == clean


@pytest.mark.parametrize("given", ["", "a.txt", "..iso", "a.iso.sh"])
def test_only_iso_files_are_images(given):
    with pytest.raises(vm.VmError):
        vm.clean_iso_name(given)


def test_images_are_listed_without_unfinished_ones(store):
    engine, folder = store
    (folder / "b.iso").write_bytes(b"12")
    (folder / "a.iso").write_bytes(b"1")
    (folder / "c.iso.part").write_bytes(b"123")
    assert vm.isos(engine, ready()) == [{"name": "a.iso", "size": 1, "windows": False, "drivers": False},
                                        {"name": "b.iso", "size": 2, "windows": False, "drivers": False}]


def test_an_image_is_not_overwritten_and_removal_stays_in_the_folder(store):
    engine, folder = store
    (folder / "a.iso").write_bytes(b"1")
    config = ready()
    with pytest.raises(vm.VmError):
        vm.iso_target(engine, config, "a.iso")
    with pytest.raises(vm.VmError):
        vm.remove_iso(engine, config, "../a.iso")
    vm.remove_iso(engine, config, "a.iso")
    assert not (folder / "a.iso").exists()


@pytest.mark.parametrize("url", ["ftp://x/a.iso", "file:///etc/a.iso", "a.iso", ""])
def test_an_image_comes_only_from_http(store, url):
    with pytest.raises(vm.VmError):
        vm.download_iso(store[0], ready(), url)


def test_starting_from_an_image_is_only_this_once(store):
    engine, folder = store
    (folder / "a.iso").write_bytes(b"1")
    config = ready({"win": MACHINE})
    vm.install_machine(engine, config, "win", "a.iso")
    writes = [c for c in engine.calls if c[1] == "definition_write"]
    assert len(writes) == 2 and "a.iso" not in engine.stdin
    assert ("vm", "install", {"name": "win", "iso": "a.iso"}) in engine.calls
    assert config.get_module_config("vm")["machines"]["win"]["state"] == "up"
    assert "iso" not in config.get_module_config("vm")["machines"]["win"]


def boots(text):
    return {line.split(",")[0] + ":" + line.split("drive=")[1].split(",")[0]: line.rsplit("bootindex=", 1)[1]
            for line in text.splitlines() if "bootindex=" in line}


def test_the_image_boots_first_and_the_disks_after():
    text = vm.definition(FakeEngine("debian"), "tank", "win", MACHINE, "/tank/vm/.iso/a.iso")
    assert boots(text) == {"ide-cd:cd0": "1", "virtio-blk-pci:disk0": "2", "virtio-blk-pci:disk1": "3"}


def test_cd_images_stay_in_their_drives_and_boot_after_the_disks_unless_asked():
    machine = vm.check_machine("win", {**MACHINE, "cdroms": ["w.iso", "virtio-win.iso"]})
    images = ["/tank/vm/.iso/w.iso", "/tank/vm/.iso/virtio-win.iso"]
    text = vm.definition(FakeEngine("debian"), "tank", "win", machine, images=images)
    assert boots(text) == {"virtio-blk-pci:disk0": "1", "virtio-blk-pci:disk1": "2", "ide-cd:cd0": "3", "ide-cd:cd1": "4"}
    text = vm.definition(FakeEngine("debian"), "tank", "win", {**machine, "boot": "cdrom"}, images=images)
    assert boots(text) == {"ide-cd:cd0": "1", "ide-cd:cd1": "2", "virtio-blk-pci:disk0": "3", "virtio-blk-pci:disk1": "4"}
    assert "file=/tank/vm/.iso/virtio-win.iso,media=cdrom,readonly=on,if=none,id=cd1" in text.splitlines()
    lines = text.splitlines()
    assert "ich9-ahci,id=cd,addr=0x1d" in lines and "ide-cd,drive=cd1,bus=cd.1,bootindex=2" in lines
    bare = vm.definition(FakeEngine("debian"), "tank", "win", {**machine, "cdroms": []})
    assert "id=cd," not in bare


@pytest.mark.parametrize("edition", ["freebsd", "debian"])
def test_the_hardware_choices_become_qemu_arguments(edition):
    machine = vm.check_machine("win", {**MACHINE, "firmware": "bios", "chipset": "q35", "video": "virtio",
                                       "disks": [{"id": 0, "size_gb": 20, "bus": "sata"}, {"id": 3, "size_gb": 9}],
                                       "nics": [{"bridge": "fnas_bridge1", "mac": "52:54:00:aa:bb:cc", "model": "e1000e"}]})
    lines = vm.definition(FakeEngine(edition), "tank", "win", machine).splitlines()
    assert not any("pflash" in line or line.startswith("#vars") for line in lines)
    assert any(line.startswith("q35,accel=") for line in lines) and ["-vga", "virtio"] == lines[lines.index("-vga"):lines.index("-vga") + 2]
    assert "ich9-ahci,id=sata,addr=0x1e" in lines and "ide-hd,drive=disk0,bus=sata.0,bootindex=1" in lines
    assert any(line.startswith("file=/dev/zvol/tank/vm/win/disk3,") for line in lines)
    assert any(line.startswith("e1000e,netdev=net0,mac=52:54:00:aa:bb:cc") for line in lines)


def test_a_record_without_the_new_words_keeps_the_hardware_it_had():
    text = vm.definition(FakeEngine("freebsd"), "tank", "win", MACHINE)
    assert "pc,accel=nvmm" in text.splitlines() and "ich9-ahci" not in text and "e1000e" not in text


def test_the_image_is_in_the_definition_only_when_asked():
    engine = FakeEngine("freebsd")
    assert "a.iso" not in vm.definition(engine, "tank", "win", MACHINE)
    lines = vm.definition(engine, "tank", "win", MACHINE, "/tank/vm/.iso/a.iso").splitlines()
    assert any(line.startswith("file=/tank/vm/.iso/a.iso,media=cdrom") for line in lines)
    assert "ide-cd,drive=cd0,bus=cd.0,bootindex=1" in lines


@pytest.mark.parametrize("change", [{"name": "ghost"}, {"iso": "none.iso"}, {"iso": "../a.iso"}, {"iso": None}])
def test_a_bad_start_from_an_image_is_refused(store, change):
    engine, folder = store
    (folder / "a.iso").write_bytes(b"1")
    asked = {"name": "win", "iso": "a.iso", **change}
    with pytest.raises(vm.VmError):
        vm.install_machine(engine, ready({"win": MACHINE}), asked["name"], asked["iso"])
    assert "vm.install" not in engine.actions()


def test_a_running_machine_is_not_started_from_an_image(store):
    engine, folder = store
    (folder / "a.iso").write_bytes(b"1")
    engine.outputs[("vm", "list")] = "win\trunning\n"
    with pytest.raises(vm.VmError):
        vm.install_machine(engine, ready({"win": MACHINE}), "win", "a.iso")


def test_the_console_only_reaches_loopback(engine):
    config = ready({"win": MACHINE})
    engine.outputs[("vm", "list")] = "win\trunning\n"
    engine.outputs[("vm", "vnc_address")] = "127.0.0.1:5901\n"
    assert vm.console_port(engine, config, "win") == 5901
    engine.outputs[("vm", "vnc_address")] = "192.168.1.9:5901\n"
    with pytest.raises(vm.VmError):
        vm.console_port(engine, config, "win")


def test_a_stopped_or_unknown_machine_has_no_console(engine):
    with pytest.raises(vm.VmError):
        vm.console_port(engine, ready({"win": MACHINE}), "win")
    with pytest.raises(vm.VmError):
        vm.console_port(engine, ready(), "other")


def disk_calls(engine, action):
    return [kw for c, a, kw in engine.calls if a == action]


def test_new_hardware_is_saved_and_written_and_disks_keep_their_id(store):
    engine, folder = store
    (folder / "w.iso").write_bytes(b"1")
    config = ready({"win": MACHINE})
    machine = vm.update_machine(engine, config, "win", {
        "cpus": 4, "memory_mb": 4096, "chipset": "q35", "cdroms": ["w.iso"], "boot": "cdrom",
        "disks": [{"id": 1, "size_gb": 150, "bus": "sata"}, {"size_gb": 10}],
        "nics": [{"mac": "52:54:00:aa:bb:cc", "bridge": "fnas_bridge1", "model": "e1000e"}, {"bridge": "fnas_bridge1"}],
    })
    assert [d["id"] for d in machine["disks"]] == [1, 2] and machine["disks"][0]["bus"] == "sata"
    assert machine["nics"][0]["mac"] == "52:54:00:aa:bb:cc" and machine["nics"][1]["mac"] != machine["nics"][0]["mac"]
    assert machine["uuid"] == UUID and config.get_module_config("vm")["machines"]["win"] == machine
    assert disk_calls(engine, "disk_grow") == [{"zvol": "tank/vm/win/disk1", "size_gb": 150}]
    assert {"zvol": "tank/vm/win/disk2", "size_gb": 10} in disk_calls(engine, "disk_ensure")
    assert disk_calls(engine, "disk_destroy") == [] and "file=" + str(folder / "w.iso") in engine.stdin


def test_a_removed_disk_is_destroyed_only_when_asked_and_only_when_stopped(store):
    engine, folder = store
    settings = {"disks": [{"id": 0, "size_gb": 20}], "nics": MACHINE["nics"]}
    vm.update_machine(engine, ready({"win": MACHINE}), "win", settings)
    assert disk_calls(engine, "disk_destroy") == []
    vm.update_machine(engine, ready({"win": MACHINE}), "win", {**settings, "destroy_removed_disks": True})
    assert disk_calls(engine, "disk_destroy") == [{"zvol": "tank/vm/win/disk1"}]
    engine.outputs[("vm", "list")] = "win\trunning\n"
    with pytest.raises(vm.VmError):
        vm.update_machine(engine, ready({"win": MACHINE}), "win", {**settings, "destroy_removed_disks": True})


@pytest.mark.parametrize("settings", [
    {"disks": [{"id": 0, "size_gb": 10}]}, {"disks": [{"id": 7, "size_gb": 10}]}, {"disks": []},
    {"disks": [{"id": 0, "size_gb": 20}], "nics": [{"mac": "52:54:00:00:00:01", "bridge": "br0"}]},
    {"disks": [{"id": 0, "size_gb": 20}], "cdroms": ["missing.iso"]},
])
def test_a_bad_change_is_refused_and_nothing_is_saved(store, settings):
    engine, folder = store
    config = ready({"win": MACHINE})
    with pytest.raises(vm.VmError):
        vm.update_machine(engine, config, "win", settings)
    assert config.get_module_config("vm")["machines"]["win"] == MACHINE and "vm.define" not in engine.actions()


def test_a_running_machine_with_a_new_definition_is_pending(engine):
    engine.outputs[("vm", "list")] = "win\trunning\n"
    engine.outputs[("vm", "changed")] = "yes\n"
    [win] = vm.status(engine, ready({"win": MACHINE}))["machines"]
    assert win["pending"] is True


def test_a_windows_image_is_known_by_its_label(tmp_path):
    def image(label):
        path = tmp_path / f"{label or 'none'}.iso"
        data = bytearray(16 * 2048 + 2048)
        data[16 * 2048 + 1:16 * 2048 + 6] = b"CD001"
        data[16 * 2048 + 40:16 * 2048 + 72] = label.ljust(32).encode()
        path.write_bytes(bytes(data))
        return path
    assert vm.is_windows(image("CCCOMA_X64FRE_EN-US_DV9")) and vm.is_windows(image("CPBA_X64FRE_IT-IT_DV9"))
    assert not vm.is_windows(image("Debian 13.2.0 amd64 n")) and not vm.is_windows(image("alpine-virt 3.24.4 x86_64"))
    assert vm.iso_label(tmp_path / "missing.iso") == ""


def test_an_image_in_a_cd_drive_is_not_removed(store):
    engine, folder = store
    (folder / "w.iso").write_bytes(b"1")
    with pytest.raises(vm.VmError):
        vm.remove_iso(engine, ready({"win": {**MACHINE, "cdroms": ["w.iso"]}}), "w.iso")
    assert (folder / "w.iso").exists()


def test_a_pool_mounted_nowhere_gives_the_dataset_a_mountpoint_of_its_own(engine):
    engine.outputs[("vm", "dataset_mountpoint")] = "none\n"
    with pytest.raises(vm.VmError):
        vm.prepare(engine, "tank")
    assert ("vm", "dataset_mountpoint_set",
            {"mountpoint": "/var/lib/freedomnas/data/tank/vm", "dataset": "tank/vm"}) in engine.calls
    assert "vm.dir_ensure" not in engine.actions()


def test_a_mounted_dataset_keeps_its_mountpoint(engine):
    vm.prepare(engine, "tank")
    assert "vm.dataset_mountpoint_set" not in engine.actions()
    assert ("vm", "dir_ensure", {"path": "/tank/vm/.iso"}) in engine.calls


def test_a_definition_is_never_written_to_a_relative_path(engine):
    engine.outputs[("vm", "dataset_mountpoint")] = "none\n"
    with pytest.raises(vm.VmError):
        vm._definition_file(engine, "tank", "win")
