from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from meeting_minutes.chunking import plan_chunks
from meeting_minutes.text_utils import split_lines


class ChunkingTests(unittest.TestCase):
    def _long_text(self):
        lines = []
        names = ["张三", "李四", "王五"]
        for i in range(1, 31):
            lines.append(
                f"{names[i % 3]}：这是第 {i:02d} 项讨论，当前进展正常，"
                "但还有若干风险需要继续跟踪并及时汇报给项目组。"
            )
        return "\n".join(lines)

    def test_short_text_single_chunk(self):
        text = "张三：第一行。\n\n李四：第二行。"
        chunks = plan_chunks(text, threshold=4000)
        self.assertEqual(len(chunks), 1)
        self.assertEqual([s.line for s in chunks[0].segments], [1, 3])
        self.assertIn("[L0001] 张三：第一行。", chunks[0].render())
        self.assertIn("[L0003] 李四：第二行。", chunks[0].render())
        self.assertEqual(chunks[0].index, 0)

    def test_long_text_covers_all_nonempty_lines_and_has_overlap(self):
        text = self._long_text()
        chunks = plan_chunks(text, threshold=240)
        self.assertGreater(len(chunks), 2)
        covered: set[tuple[int, str]] = set()
        for index, chunk in enumerate(chunks):
            self.assertEqual(chunk.index, index)
            self.assertLessEqual(chunk.char_count, 240)
            self.assertTrue(chunk.segments)
            covered.update((s.line, s.text) for s in chunk.segments)
        expected = {(number, line) for number, line in enumerate(text.split("\n"), 1) if line.strip()}
        self.assertTrue(expected.issubset(covered))
        overlaps = [
            {s.line for s in chunks[i].segments} & {s.line for s in chunks[i + 1].segments}
            for i in range(len(chunks) - 1)
        ]
        self.assertTrue(any(overlaps), "consecutive chunks should share tail segments")

    def test_prefers_speaker_boundary_backtrack(self):
        # Each line is a turn; threshold cuts inside a turn only if backtracking is absent.
        text = "\n".join(f"张三：第{i}回合内容" + "啊" * 20 for i in range(1, 12))
        chunks = plan_chunks(text, threshold=110)
        for chunk in chunks[:-1]:
            # A chunk should end on a complete speaker line, not a sliced line.
            self.assertTrue(chunk.segments[-1].text.startswith("张三："))

    def test_single_huge_line_is_windowed_with_overlap_and_full_coverage(self):
        line = "甲乙丙丁戊己庚辛壬癸" * 100  # 1000 chars
        text = "开头：短\n" + line
        chunks = plan_chunks(text, threshold=200)
        self.assertGreater(len(chunks), 3)
        self.assertTrue(all(s.line in (1, 2) for c in chunks for s in c.segments))
        joined_starts = [c.segments[-1].text for c in chunks if len(c.segments) > 1]
        self.assertTrue(all(len(t) <= 200 for t in joined_starts))
        # Because windows overlap, the tail of one window occurs before the next window's end.
        positional = [seg for c in chunks for seg in c.segments if seg.line == 2]
        self.assertTrue(any(seg.text != "" for seg in positional))
        self.assertEqual(positional[-1].text[-10:], line[-10:])

    def test_empty_or_blank_returns_empty_plan(self):
        self.assertEqual(plan_chunks("", 100), [])
        self.assertEqual(plan_chunks("\n \n\t\n", 100), [])
        with self.assertRaises(ValueError):
            plan_chunks("abc", 0)

    def test_line_numbers_are_maintained(self):
        text = "\n".join(f"张三：第{i}行，内容内容内容。" for i in range(1, 25))
        chunks = plan_chunks(text, threshold=120)
        numbers = {s.line for c in chunks for s in c.segments}
        self.assertEqual(numbers, set(range(1, len(split_lines(text)) + 1)))


if __name__ == "__main__":
    unittest.main()
