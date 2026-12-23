# Copyright (c) 2026 Otávio Miranda
"""ff: Apple-friendly copies of a folder's videos, originals untouched."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

FF = Path(__file__).resolve().parents[1] / "scripts" / "ff"
FFMPEG = shutil.which("ffmpeg") or ""
FFPROBE = shutil.which("ffprobe") or ""
MACOS = sys.platform == "darwin"


class FfTestCase(unittest.TestCase):
  def setUp(self) -> None:
    temporary = tempfile.TemporaryDirectory(prefix="ff fixture ")
    self.addCleanup(temporary.cleanup)
    self.root = Path(temporary.name).resolve()
    self.work = self.root / "my videos"
    self.work.mkdir()

  def ff(self, *args: str, path: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
      [str(FF), *args],
      cwd=self.work,
      env={**os.environ, "PATH": path or os.environ["PATH"]},
      stdin=subprocess.DEVNULL,
      capture_output=True,
      text=True,
      check=False,
    )

  def path_with(self, system: str, *tools: str) -> str:
    """A PATH with only bash, a uname that answers `system`, and `tools`."""
    bin_dir = self.root / "bin"
    bin_dir.mkdir()
    for tool in ("bash", *tools):
      (bin_dir / tool).symlink_to(shutil.which(tool) or tool)
    uname = bin_dir / "uname"
    uname.write_text(f"#!/bin/sh\necho {system}\n")
    uname.chmod(0o755)
    return str(bin_dir)

  def names(self) -> list[str]:
    return sorted(path.name for path in self.work.iterdir())


class FfRefusalTests(FfTestCase):
  """What stops it before any work, on every system."""

  def setUp(self) -> None:
    super().setUp()
    (self.work / "clip.mov").write_bytes(b"original")

  def test_help_explains_on_every_system(self) -> None:
    result = self.ff("--help")
    self.assertEqual(result.returncode, 0, result.stderr)
    for text in ("Usage: ff", "--quality", "--copy", "--loudnorm", "--subs"):
      self.assertIn(text, result.stdout)
    self.assertNotIn("set -euo", result.stdout)

  def test_a_mistake_is_named_and_nothing_runs(self) -> None:
    for args, named in (
      (("--tpyo",), "--tpyo"),
      (("--copy", "-x"), "-x"),
      (("--quality",), "--quality"),
      (("--quality", "0"), "'0'"),
      (("--quality", "101"), "'101'"),
      (("-q", "good"), "'good'"),
      (("missing folder",), "missing folder"),
      ((".", ".."), "one folder"),
    ):
      with self.subTest(args=args):
        result = self.ff(*args)
        self.assertEqual(result.returncode, 2)
        self.assertIn(named, result.stderr)
        self.assertEqual(self.names(), ["clip.mov"])

  def test_linux_is_told_it_needs_macos(self) -> None:
    result = self.ff(path=self.path_with("Linux"))
    self.assertEqual(result.returncode, 1)
    self.assertIn("needs macOS", result.stderr)
    self.assertEqual(self.names(), ["clip.mov"])

  def test_missing_ffmpeg_is_named(self) -> None:
    result = self.ff(path=self.path_with("Darwin"))
    self.assertEqual(result.returncode, 1)
    self.assertIn("ffmpeg isn't installed", result.stderr)
    self.assertEqual(self.names(), ["clip.mov"])


@unittest.skipUnless(MACOS and FFMPEG and FFPROBE, "needs macOS and ffmpeg")
class FfConversionTests(FfTestCase):
  def make(self, name: str, *options: str, subtitles: bool = False) -> bytes:
    """Write a one-second clip with a tone, H.264 unless `options` say other."""
    source = [
      *("-f", "lavfi", "-i", "testsrc=size=320x240:rate=25:duration=1"),
      *("-f", "lavfi", "-i", "sine=duration=1"),
    ]
    if subtitles:
      srt = self.root / "subtitles.srt"
      srt.write_text("1\n00:00:00,000 --> 00:00:01,000\nhello\n")
      source += ["-i", str(srt)]
    options = options or ("-c:v", "h264_videotoolbox", "-pix_fmt", "yuv420p")
    path = self.work / name
    subprocess.run(  # noqa: S603
      [FFMPEG, "-v", "error", *source, *options, str(path)], check=True
    )
    return path.read_bytes()

  def stream(self, name: str, kind: str, field: str) -> str:
    return subprocess.run(  # noqa: S603
      [
        *(FFPROBE, "-v", "error", "-select_streams", kind),
        *("-show_entries", f"stream={field}", "-of", "default=nw=1:nk=1"),
        str(self.work / name),
      ],
      check=True,
      capture_output=True,
      text=True,
    ).stdout.strip()

  def test_converts_the_folder_and_leaves_the_originals(self) -> None:
    clip = self.make("-my clip.MOV")
    other = self.make("other.mkv")
    (self.work / "notes.txt").write_text("not a video")
    result = self.ff()
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertEqual(
      self.names(),
      [
        *("-my clip.MOV", "-my clip.OM.mp4"),
        *("notes.txt", "other.OM.mp4", "other.mkv"),
      ],
    )
    self.assertEqual((self.work / "-my clip.MOV").read_bytes(), clip)
    self.assertEqual((self.work / "other.mkv").read_bytes(), other)
    for name in ("-my clip.OM.mp4", "other.OM.mp4"):
      self.assertEqual(self.stream(name, "v", "codec_name"), "hevc")
      self.assertEqual(self.stream(name, "v", "codec_tag_string"), "hvc1")
      self.assertEqual(self.stream(name, "v", "pix_fmt"), "yuv420p")
      self.assertEqual(self.stream(name, "a", "codec_name"), "aac")

  def test_hdr_stays_hdr(self) -> None:
    self.make(
      "hlg.mov",
      "-vf",
      "format=p010le,setparams=range=tv:colorspace=bt2020nc"
      ":color_primaries=bt2020:color_trc=arib-std-b67",
      *("-c:v", "hevc_videotoolbox", "-profile:v", "main10"),
    )
    source = self.stream("hlg.mov", "v", "color_transfer")
    self.assertEqual(source, "arib-std-b67", "the fixture isn't HLG")
    result = self.ff()
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertEqual(self.stream("hlg.OM.mp4", "v", "pix_fmt"), "yuv420p10le")
    for field, value in (
      ("color_transfer", "arib-std-b67"),
      ("color_primaries", "bt2020"),
      ("color_space", "bt2020nc"),
    ):
      self.assertEqual(self.stream("hlg.OM.mp4", "v", field), value)

  def test_a_folder_by_name_with_copied_video_and_subtitles(self) -> None:
    self.make("film.mkv", subtitles=True)
    result = subprocess.run(  # noqa: S603
      [str(FF), "--copy", "--subs", "--loudnorm", "my videos"],
      cwd=self.root,
      stdin=subprocess.DEVNULL,
      capture_output=True,
      text=True,
      check=False,
    )
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertEqual(self.stream("film.OM.mp4", "v", "codec_name"), "h264")
    self.assertEqual(self.stream("film.OM.mp4", "s", "codec_name"), "mov_text")

  def test_quality_changes_the_size(self) -> None:
    self.make("clip.mov")
    sizes: list[int] = []
    for quality in ("10", "90"):
      self.assertEqual(self.ff("--quality", quality).returncode, 0)
      output = self.work / "clip.OM.mp4"
      sizes.append(output.stat().st_size)
      output.unlink()
    self.assertLess(sizes[0], sizes[1])

  def test_an_existing_output_is_kept(self) -> None:
    self.make("clip.mov")
    (self.work / "clip.OM.mp4").write_text("keep me")
    result = self.ff()
    self.assertIn("already exists", result.stderr)
    self.assertEqual((self.work / "clip.OM.mp4").read_text(), "keep me")

  def test_a_broken_file_leaves_nothing_and_the_rest_goes_on(self) -> None:
    whole = self.make("a.mov")
    (self.work / "a.mov").write_bytes(whole[: len(whole) // 2])
    self.make("b.mov")
    result = self.ff()
    self.assertEqual(result.returncode, 1)
    self.assertIn("a.mov", result.stderr)
    self.assertEqual(self.names(), ["a.mov", "b.OM.mp4", "b.mov"])

  def test_a_failed_encode_leaves_nothing(self) -> None:
    # MP4 can't hold this codec, so ffmpeg fails after opening the output.
    self.make("a.mkv", "-c:v", "ffvhuff", "-pix_fmt", "yuv420p")
    result = self.ff("--copy")
    self.assertEqual(result.returncode, 1)
    self.assertIn("a.mkv: ffmpeg failed", result.stderr)
    self.assertEqual(self.names(), ["a.mkv"])

  def test_a_folder_without_videos_says_so(self) -> None:
    (self.work / "notes.txt").touch()
    (self.work / "done.OM.mp4").touch()
    result = self.ff()
    self.assertEqual(result.returncode, 1)
    self.assertIn("no video to convert", result.stderr)
    self.assertEqual(self.names(), ["done.OM.mp4", "notes.txt"])


if __name__ == "__main__":
  unittest.main()
