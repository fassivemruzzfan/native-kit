import tempfile
import unittest
from pathlib import Path

from check_sonoma_sanitizers import LIBS, GateError, live_runtime, load_command


def command(cmd, name, i=0):
    return f"Load command {i}\n          cmd {cmd}\n      cmdsize 80\n         name {name} (offset 24)\n"


class RuntimeWitness(unittest.TestCase):
    def test_required_install_name_not_weak_id_or_other_runtime(self):
        path = "@rpath/" + LIBS["asan"]
        self.assertEqual(load_command(command("LC_LOAD_DYLIB", path), "asan"), path)
        for cmd in ("LC_LOAD_WEAK_DYLIB", "LC_ID_DYLIB", "LC_REEXPORT_DYLIB"):
            with self.assertRaises(GateError):
                load_command(command(cmd, path), "asan")
        with self.assertRaises(GateError):
            load_command(command("LC_LOAD_DYLIB", "@rpath/" + LIBS["tsan"]), "asan")
        with self.assertRaises(GateError):
            load_command(command("LC_LOAD_DYLIB", path) + command("LC_LOAD_DYLIB", path, 1), "asan")

    def test_dyld_must_load_same_real_file_not_just_matching_leaf_or_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"wrong").mkdir()
            right = root/LIBS["asan"]
            wrong = root/"wrong"/right.name
            right.write_text("one"); wrong.write_text("one")
            alias = root/"alias"; alias.symlink_to(right)
            live_runtime(f"NK_SAN_IMAGE\t{alias}\n", right)
            for output in ("", "NK_SAN_IMAGE\t"+right.name, "NK_SAN_IMAGE\t"+str(wrong),
                           f"NK_SAN_IMAGE\t{right}\nNK_SAN_IMAGE\t{right}\n"):
                with self.assertRaises(GateError):
                    live_runtime(output, right)


if __name__ == "__main__":
    unittest.main()
