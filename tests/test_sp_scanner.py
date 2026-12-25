def test_spp_thumbnail_does_not_reuse_sbs_preview_when_same_stem(tmp_path):
    from core.sp_scanner import scan_spp_files

    (tmp_path / "Rock.spp").write_bytes(b"SPP")
    (tmp_path / "Rock.sbs").write_text("SBS", encoding="utf-8")
    thumb_dir = tmp_path / "thumbnail"
    thumb_dir.mkdir()
    legacy_sbs_thumb = thumb_dir / "Rock_preview.png"
    legacy_sbs_thumb.write_bytes(b"PNG")

    infos = scan_spp_files(tmp_path)

    assert len(infos) == 1
    assert infos[0].thumbnail_path is None
    assert infos[0].hash_path == thumb_dir / "Rock.spp.sha256"


def test_spp_scanner_prefers_extension_specific_preview(tmp_path):
    from core.sp_scanner import scan_spp_files

    (tmp_path / "Rock.spp").write_bytes(b"SPP")
    (tmp_path / "Rock.sbs").write_text("SBS", encoding="utf-8")
    thumb_dir = tmp_path / "thumbnail"
    thumb_dir.mkdir()
    spp_thumb = thumb_dir / "Rock.spp_preview.png"
    spp_thumb.write_bytes(b"PNG")

    infos = scan_spp_files(tmp_path)

    assert len(infos) == 1
    assert infos[0].thumbnail_path == spp_thumb


def test_spp_scanner_migrates_legacy_preview_without_same_stem_sbs(tmp_path):
    from core.sp_scanner import scan_spp_files

    (tmp_path / "Rock.spp").write_bytes(b"SPP")
    thumb_dir = tmp_path / "thumbnail"
    thumb_dir.mkdir()
    legacy_thumb = thumb_dir / "Rock_preview.png"
    legacy_thumb.write_bytes(b"PNG")

    infos = scan_spp_files(tmp_path)

    assert len(infos) == 1
    assert infos[0].thumbnail_path == thumb_dir / "Rock.spp_preview.png"
    assert not legacy_thumb.exists()


def test_sp_batch_writes_extension_specific_preview(tmp_path):
    from core.sp_batch_runner import _thumb_path_for
    from core.sp_scanner import SPPFileInfo

    spp = tmp_path / "Rock.spp"
    info = SPPFileInfo(
        spp_path=spp,
        thumbnail_path=None,
        hash_path=tmp_path / "thumbnail" / "Rock.spp.sha256",
        textures_dir=None,
        file_size=0,
        modified_at=datetime.now(),
    )

    assert _thumb_path_for(info) == tmp_path / "thumbnail" / "Rock.spp_preview.png"
from datetime import datetime


def test_spp_scanner_does_not_attach_shared_textures_folder(tmp_path):
    from core.sp_scanner import scan_spp_files

    (tmp_path / "Shared.spp").write_bytes(b"SPP")
    textures = tmp_path / "Textures"
    textures.mkdir()
    (textures / "Muddy_BaseColor.png").write_bytes(b"PNG")

    infos = scan_spp_files(tmp_path)

    assert len(infos) == 1
    assert infos[0].textures_dir is None


def test_spp_scanner_uses_stem_specific_textures_folder(tmp_path):
    from core.sp_scanner import scan_spp_files

    (tmp_path / "Rock.spp").write_bytes(b"SPP")
    textures = tmp_path / "Rock_textures"
    textures.mkdir()
    (textures / "Rock_BaseColor.png").write_bytes(b"PNG")

    infos = scan_spp_files(tmp_path)

    assert len(infos) == 1
    assert infos[0].textures_dir == textures
