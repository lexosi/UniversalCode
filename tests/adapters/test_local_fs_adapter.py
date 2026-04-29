from __future__ import annotations

import pytest

from universalcode.adapters.filesystem.local_fs_adapter import LocalFileSystemAdapter


@pytest.mark.asyncio
async def test_read_file_inside_cwd(tmp_path) -> None:
    proj = tmp_path / "project"
    proj.mkdir()
    (proj / "hello.txt").write_text("Hello World", encoding="utf-8")

    adapter = LocalFileSystemAdapter(str(proj))
    content = await adapter.read_file("hello.txt")
    assert content == "Hello World"


@pytest.mark.asyncio
async def test_read_file_outside_cwd_raises(tmp_path) -> None:
    proj = tmp_path / "project"
    proj.mkdir()
    outside = tmp_path / "secret.txt"
    outside.write_text("do not read", encoding="utf-8")

    adapter = LocalFileSystemAdapter(str(proj))
    with pytest.raises(PermissionError):
        await adapter.read_file("../secret.txt")


@pytest.mark.asyncio
async def test_apply_diff_modifies_file(tmp_path) -> None:
    proj = tmp_path / "project"
    proj.mkdir()
    code = proj / "code.py"
    code.write_text("line1\nline2\n", encoding="utf-8")

    adapter = LocalFileSystemAdapter(str(proj))

    diff = (
        "--- code.py\n"
        "+++ code.py\n"
        "@@ -1,2 +1,3 @@\n"
        " line1\n"
        " line2\n"
        "+line3\n"
    )
    await adapter.apply_diff("code.py", diff)

    updated = await adapter.read_file("code.py")
    assert updated == "line1\nline2\nline3\n"


@pytest.mark.asyncio
async def test_apply_diff_context_mismatch_raises(tmp_path) -> None:
    proj = tmp_path / "project"
    proj.mkdir()
    code = proj / "code.py"
    code.write_text("wrong\n", encoding="utf-8")

    adapter = LocalFileSystemAdapter(str(proj))
    diff = (
        "--- code.py\n"
        "+++ code.py\n"
        "@@ -1,1 +1,1 @@\n"
        " context_not_present\n"
        "+added\n"
    )
    with pytest.raises(ValueError, match="Context mismatch"):
        await adapter.apply_diff("code.py", diff)


@pytest.mark.asyncio
async def test_apply_diff_to_nonexistent_file_creates_it(tmp_path) -> None:
    proj = tmp_path / "project"
    proj.mkdir()

    adapter = LocalFileSystemAdapter(str(proj))
    diff = (
        "--- new.txt\n"
        "+++ new.txt\n"
        "@@ -0,0 +1 @@\n"
        "+fresh\n"
    )
    await adapter.apply_diff("new.txt", diff)

    content = await adapter.read_file("new.txt")
    assert content == "fresh\n"


@pytest.mark.asyncio
async def test_list_directory_returns_tree(tmp_path) -> None:
    proj = tmp_path / "project"
    proj.mkdir()
    (proj / "readme.md").touch()
    (proj / "src").mkdir()
    (proj / "src" / "main.py").touch()

    adapter = LocalFileSystemAdapter(str(proj))
    nodes = await adapter.list_directory(".")

    # order is alphabetically sorted: readme.md, src
    assert len(nodes) == 2
    root_names = {n.name for n in nodes}
    assert root_names == {"readme.md", "src"}

    src_node = next(n for n in nodes if n.name == "src")
    assert src_node.is_dir is True
    assert len(src_node.children) == 1
    assert src_node.children[0].name == "main.py"
    assert not src_node.children[0].is_dir


@pytest.mark.asyncio
async def test_list_outside_cwd_raises(tmp_path) -> None:
    proj = tmp_path / "project"
    proj.mkdir()
    adapter = LocalFileSystemAdapter(str(proj))
    with pytest.raises(PermissionError):
        await adapter.list_directory("..")


@pytest.mark.asyncio
async def test_symlink_outside_cwd_raises(tmp_path) -> None:
    """A symlink inside cwd whose target is outside the root must be rejected."""
    import os
    proj = tmp_path / "project"
    proj.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("secret\n")

    evil = proj / "evil"
    # Windows may require admin for symlinks; skip test if it fails with PermissionError
    try:
        os.symlink(str(outside), str(evil))
    except OSError:
        pytest.skip("Symlink creation requires elevated privileges on this system")

    adapter = LocalFileSystemAdapter(str(proj))
    with pytest.raises(PermissionError):
        await adapter.read_file("evil")
