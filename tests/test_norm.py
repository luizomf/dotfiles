# Copyright (c) 2026 Otávio Miranda
"""norm: the same loudness for every file, in a new file beside each."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

NORM = Path(__file__).resolve().parents[1] / "scripts" / "norm"
FFMPEG = shutil.which("ffmpeg") or ""
FFPROBE = shutil.which("ffprobe") or ""


class NormTestCase(unittest.TestCase):
  def setUp(self) -> None:
    temporary = tempfile.TemporaryDirectory(prefix="norm fixture ")
    self.addCleanup(temporary.cleanup)
    self.root = Path(temporary.name).resolve()
    # A dot in the folder's name: only the file's extension may go.
    self.work = self.root / "season 1.5"
    self.work.mkdir()

  def norm(self, *args: str, path: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
      [str(NORM), *args],
      cwd=self.work,
      env={**os.environ, "PATH": path or os.environ["PATH"]},
      stdin=subprocess.DEVNULL,
      capture_output=True,
      text=True,
      check=False,
    )

  def names(self) -> list[str]:
    return sorted(path.name for path in self.work.iterdir())


class NormRefusalTests(NormTestCase):
  """What stops it before any work."""

  def setUp(self) -> None:
    super().setUp()
    (self.work / "a.mkv").write_bytes(b"original")

  def test_help_explains(self) -> None:
    result = self.norm("--help")
    self.assertEqual(result.returncode, 0, result.stderr)
    for text in ("Usage: norm", "--target", "--peak", "--max-gain", "--no-leveler"):
      self.assertIn(text, result.stdout)
    self.assertNotIn("set -euo", result.stdout)

  def test_a_mistake_is_named_and_nothing_runs(self) -> None:
    (self.work / "done.NORM.mkv").touch()
    for args, named in (
      ((), "which files"),
      (("a.mkv", "--tpyo"), "--tpyo"),
      (("a.mkv", "--target"), "--target"),
      (("--target", "14", "a.mkv"), "'14'"),
      (("--peak", "loud", "a.mkv"), "'loud'"),
      (("--max-gain", "0", "a.mkv"), "'0'"),
      (("a.mkv", "*.mp4"), "*.mp4"),
      (("done.NORM.mkv",), "nothing to do"),
    ):
      with self.subTest(args=args):
        result = self.norm(*args)
        self.assertEqual(result.returncode, 2)
        self.assertIn(named, result.stderr)
        self.assertEqual(self.names(), ["a.mkv", "done.NORM.mkv"])

  def test_missing_ffmpeg_is_named(self) -> None:
    bin_dir = self.root / "bin"
    bin_dir.mkdir()
    (bin_dir / "bash").symlink_to(shutil.which("bash") or "bash")
    result = self.norm("a.mkv", path=str(bin_dir))
    self.assertEqual(result.returncode, 1)
    self.assertIn("ffmpeg isn't installed", result.stderr)
    self.assertEqual(self.names(), ["a.mkv"])


@unittest.skipUnless(FFMPEG and FFPROBE, "ffmpeg not installed")
class NormLoudnessTests(NormTestCase):
  def ffmpeg(self, *args: str) -> str:
    return subprocess.run(  # noqa: S603
      [FFMPEG, "-nostdin", "-hide_banner", *args],
      cwd=self.work,
      check=True,
      capture_output=True,
      text=True,
    ).stderr

  def tone(self, name: str, *options: str, db: int = -30) -> bytes:
    """Write two seconds of a tone, `db` above ffmpeg's own -18 dB."""
    source = f"sine=frequency=1000:duration=2,volume={db}dB"
    self.ffmpeg("-f", "lavfi", "-i", source, *options, f"./{name}")
    return (self.work / name).read_bytes()

  def loudness(self, name: str) -> float:
    report = self.ffmpeg("-i", name, "-af", "ebur128", "-f", "null", "-")
    found = re.findall(r"I:\s+(-?[\d.]+) LUFS", report)
    return float(found[-1])

  def probe(self, name: str, entries: str, streams: str = "") -> list[str]:
    select = ("-select_streams", streams) if streams else ()
    return subprocess.run(  # noqa: S603
      [
        *(FFPROBE, "-v", "error", *select, "-show_entries", entries),
        *("-of", "default=nw=1:nk=1", name),
      ],
      cwd=self.work,
      check=True,
      capture_output=True,
      text=True,
    ).stdout.split()

  def test_a_quiet_and_a_loud_file_end_up_alike(self) -> None:
    quiet = self.tone("-quiet: one.m4a", db=-30)
    loud = self.tone("loud.mp3", db=15)
    self.assertGreater(self.loudness("loud.mp3") + 14, 1, "the fixture isn't loud")
    result = self.norm("--", "-quiet: one.m4a", "loud.mp3")
    self.assertEqual(result.returncode, 0, result.stderr)
    for name in ("./-quiet: one.NORM.mka", "loud.NORM.mka"):
      self.assertAlmostEqual(self.loudness(name), -14, delta=1.5)
      self.assertEqual(self.probe(name, "stream=codec_name"), ["aac"])
    self.assertEqual((self.work / "-quiet: one.m4a").read_bytes(), quiet)
    self.assertEqual((self.work / "loud.mp3").read_bytes(), loud)
    self.assertEqual(len(self.names()), 4)

  def test_the_knobs_reach_the_audio(self) -> None:
    self.tone("a.flac")
    for options, expected in (
      (("--target", "-20"), -20),
      (("--target", "-20", "--no-leveler"), -20),
      (("--max-gain", "2", "--target", "-23"), -23),
    ):
      with self.subTest(options=options):
        result = self.norm(*options, "a.flac")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertAlmostEqual(self.loudness("a.NORM.flac"), expected, delta=1.5)
        (self.work / "a.NORM.flac").unlink()
    self.assertEqual(self.norm("--peak", "-20", "a.flac").returncode, 0)
    self.assertLess(self.loudness("a.NORM.flac"), -18)

  def test_video_subtitles_and_every_track_travel(self) -> None:
    (self.work / "text.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nhello\n")
    self.ffmpeg(
      *("-f", "lavfi", "-i", "testsrc=size=160x120:rate=25:duration=2"),
      *("-f", "lavfi", "-i", "sine=duration=2,volume=-20dB"),
      *("-f", "lavfi", "-i", "sine=duration=2,volume=-5dB", "-i", "text.srt"),
      *("-map", "0", "-map", "1", "-map", "2", "-map", "3"),
      *("-c:v", "mpeg4", "-c:a", "aac", "-c:s", "mov_text", "film.mp4"),
    )
    result = self.norm("film.mp4")
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertEqual(
      self.probe("film.NORM.mkv", "stream=codec_name"),
      ["mpeg4", "aac", "aac", "subrip"],
    )
    pictures = [
      self.probe(name, "packet=size", "v") for name in ("film.mp4", "film.NORM.mkv")
    ]
    self.assertEqual(pictures[0], pictures[1], "the video was encoded again")

  def test_lossless_stays_lossless_with_its_bits(self) -> None:
    self.tone("cd.wav", "-c:a", "pcm_s16le")
    self.tone("studio.wav", "-c:a", "pcm_s24le")
    result = self.norm("cd.wav", "studio.wav")
    self.assertEqual(result.returncode, 0, result.stderr)
    for name, bits in (("cd.NORM.flac", "16"), ("studio.NORM.flac", "24")):
      entries = "stream=codec_name,bits_per_raw_sample"
      self.assertEqual(self.probe(name, entries), ["flac", bits])

  def test_an_existing_output_is_kept(self) -> None:
    self.tone("a.flac")
    (self.work / "a.NORM.flac").write_text("keep me")
    result = self.norm("a.flac")
    self.assertIn("already exists", result.stderr)
    self.assertEqual((self.work / "a.NORM.flac").read_text(), "keep me")

  def test_what_cannot_be_measured_is_named_and_the_rest_goes_on(self) -> None:
    self.ffmpeg("-f", "lavfi", "-i", "anullsrc=duration=2", "-t", "2", "silent.flac")
    (self.work / "notes.txt").write_text("not audio")
    self.tone("a.flac")
    result = self.norm("silent.flac", "notes.txt", "a.flac")
    self.assertEqual(result.returncode, 0, result.stderr)
    self.assertIn("silent.flac: can't measure", result.stderr)
    self.assertIn("notes.txt: no audio", result.stderr)
    self.assertEqual(
      self.names(), ["a.NORM.flac", "a.flac", "notes.txt", "silent.flac"]
    )


if __name__ == "__main__":
  unittest.main()
