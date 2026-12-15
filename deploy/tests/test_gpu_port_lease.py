"""Offline unit tests for scripts/gpu-test/port_lease.py using synthetic /proc fixtures."""

import importlib.util
import stat
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "gpu-test" / "port_lease.py"
SPEC = importlib.util.spec_from_file_location("gpu_port_lease", SCRIPT)
mod = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = mod
SPEC.loader.exec_module(mod)


def _proc_line(port: int, *, addr_hex: str = "0100007F", state: str = "0A") -> str:
    return f"   0: {addr_hex}:{port:04X} 00000000:0000 {state} 00:00 0:0 0 0 0 0"


class PortLeaseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.state = self.root / "leases"
        self.tcp = self.root / "tcp"
        self.tcp6 = self.root / "tcp6"
        self.tcp.write_text("  sl local_address rem_address st\n", encoding="ascii")
        self.tcp6.write_text("  sl local_address rem_address st\n", encoding="ascii")
        self.proc = (self.tcp, self.tcp6)

    def test_rejects_production_port_2302_and_out_of_range(self) -> None:
        for bad in (2302, 2399, 2411, 22):
            with self.assertRaises(ValueError):
                mod.pick(
                    session="nai3", release_policy="release", port=bad,
                    state_dir=self.state, proc_paths=self.proc,
                )
        with self.assertRaises(ValueError):
            mod.release(port=2302, state_dir=self.state)

    def test_rejects_t4_unless_explicitly_approved(self) -> None:
        with self.assertRaises(ValueError):
            mod.pick(
                session="nai3", release_policy="release", gpu="t4",
                state_dir=self.state, proc_paths=self.proc,
            )
        entry = mod.pick(
            session="nai3", release_policy="release", gpu="T4", allow_t4=True,
            state_dir=self.state, proc_paths=self.proc,
        )
        self.assertEqual(entry["port"], 2400)
        self.assertEqual(stat.S_IMODE(self.state.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE((self.state / "leases.json").stat().st_mode), 0o600)

    def test_skips_passively_listening_and_leased_ports(self) -> None:
        self.tcp.write_text(
            "  sl local_address rem_address st\n"
            + _proc_line(2302) + "\n"
            + _proc_line(2400) + "\n"
            + _proc_line(2401, state="06") + "\n"  # TIME_WAIT, not LISTEN
            + _proc_line(2402, addr_hex="0A000001") + "\n",  # non-loopback
            encoding="ascii",
        )
        self.tcp6.write_text(
            "  sl local_address rem_address st\n"
            + _proc_line(2401, addr_hex="00000000000000000000000001000000") + "\n",
            encoding="ascii",
        )
        first = mod.pick(
            session="nai3", release_policy="keep", gpu="L4",
            state_dir=self.state, proc_paths=self.proc,
        )
        self.assertEqual(first["port"], 2402)
        second = mod.pick(
            session="nai4", release_policy="release", gpu="A100",
            state_dir=self.state, proc_paths=self.proc,
        )
        self.assertEqual(second["port"], 2403)
        st = mod.status(state_dir=self.state, proc_paths=self.proc)
        self.assertTrue(st["production_port_2302_listening"])
        self.assertEqual(st["unleased_listening"], [2400, 2401])
        self.assertNotIn(2402, st["free_ports"])

    def test_duplicate_session_release_and_exhaustion(self) -> None:
        mod.pick(session="s0", release_policy="release", state_dir=self.state, proc_paths=self.proc)
        with self.assertRaises(ValueError):
            mod.pick(
                session="s0", release_policy="release", state_dir=self.state, proc_paths=self.proc,
            )
        for i in range(1, 11):
            mod.pick(
                session=f"s{i}", release_policy="release",
                state_dir=self.state, proc_paths=self.proc,
            )
        with self.assertRaises(ValueError):
            mod.pick(
                session="overflow", release_policy="release",
                state_dir=self.state, proc_paths=self.proc,
            )
        removed = mod.release(session="s0", state_dir=self.state)
        self.assertEqual(removed["port"], 2400)
        reused = mod.pick(
            session="s11", release_policy="keep", state_dir=self.state, proc_paths=self.proc,
        )
        self.assertEqual(reused["port"], 2400)

    def test_rejects_symlink_state_dir(self) -> None:
        real = self.root / "real"
        real.mkdir()
        link = self.root / "link"
        link.symlink_to(real, target_is_directory=True)
        with self.assertRaises(ValueError):
            mod.status(state_dir=link, proc_paths=self.proc)


if __name__ == "__main__":
    unittest.main()
