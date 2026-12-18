import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from mergenasty import assets
from mergenasty.ba2 import archive as ba2


def main():
    with tempfile.TemporaryDirectory() as tmp:
        src = os.path.join(tmp, "A")
        os.makedirs(os.path.join(src, "Meshes"))
        with open(os.path.join(src, "Meshes", "a.nif"), "wb") as fh:
            fh.write(b"nif")
        seq = b"\x01\x08\x00\x01"
        main_ba2, loose, report = assets.merge_assets([src], "Merged", pack_loose=True,
                                                     extra_general={"seq\\Merged.seq": seq})
        assert main_ba2 is not None, "Main.ba2 must be written"
        names = {f.name.lower().replace("/", "\\"): f.data for f in ba2.read_archive(main_ba2)}
        assert names.get("seq\\merged.seq") == seq, f"seq must be inside Main.ba2, got {sorted(names)}"
        assert not any(k.lower().startswith("seq\\") for k in loose), "seq must not stay loose"

        main_ba2, loose, report = assets.merge_assets([], "Merged", extra_general={"seq\\Merged.seq": seq})
        names = {f.name.lower().replace("/", "\\") for f in ba2.read_archive(main_ba2)}
        assert "seq\\merged.seq" in names, "seq-only merge still packs Main.ba2"
    print("ALL SEQ-IN-MAIN-BA2 TESTS PASSED")


if __name__ == "__main__":
    main()
