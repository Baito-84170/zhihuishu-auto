"""图片按钮识别和快速点击离线测试；所有硬件输入均被拦截。"""
from pathlib import Path
from types import SimpleNamespace
import threading
import time
import unittest
from unittest.mock import Mock, patch

from PIL import Image
import zhs_chapters as flow
import zhs_popup_vision as vision
import zhs_standalone as core


def fixture(scale=1, both=True):
    image = Image.new('RGB', (1048, 925), '#eeeeff')
    root = Path(__file__).resolve().parent / 'assets'
    image.paste(Image.open(root / 'result-return.png'), (206, 619))
    if both:
        image.paste(Image.open(root / 'result-practice.png'), (576, 619))
    return image.resize((round(image.width * scale), round(image.height * scale)))


class PopupVisionTests(unittest.TestCase):
    def test_native_name_query_reads_only_matching_elements(self):
        element = SimpleNamespace(CurrentIsOffscreen=False, CurrentIsEnabled=True,
                                  CurrentName='返回作业考试',
                                  CurrentBoundingRectangle=SimpleNamespace(left=200, top=600, right=380, bottom=630))
        collection = SimpleNamespace(Length=1, GetElement=lambda index: element)
        reader = core.ScreenReader()
        reader._named_ui = Mock()
        reader.win = SimpleNamespace(Element=Mock())
        reader.win.Element.FindAll.return_value = collection
        items = reader.find_named_controls(flow.FAST_RETURN_TEXT)
        self.assertEqual(items[0]['text'], '返回作业考试')
        self.assertEqual(items[0]['cx'], 290)
        self.assertEqual(reader.win.Element.FindAll.call_count, 1)
        conditions = reader._named_ui.CreatePropertyCondition.call_count
        reader.find_named_controls(flow.FAST_RETURN_TEXT)
        self.assertEqual(reader._named_ui.CreatePropertyCondition.call_count, conditions)

    def test_native_name_query_failure_falls_back(self):
        reader = core.ScreenReader()
        reader._named_ui = Mock()
        reader.win = SimpleNamespace(Element=Mock())
        reader.win.Element.FindAll.side_effect = RuntimeError('unsupported provider')
        self.assertEqual(reader.find_named_controls(flow.FAST_RETURN_TEXT), [])

    def test_two_buttons_match_at_different_display_scales(self):
        for scale in (0.75, 1, 1.25, 1.5, 2):
            with self.subTest(scale=scale):
                target = vision.find_result_return(fixture(scale))
                self.assertIsNotNone(target)
                self.assertLess(abs(target['cx'] - 293 * scale), 10)
                self.assertLess(abs(target['cy'] - 634 * scale), 10)

    def test_one_purple_button_is_not_enough(self):
        self.assertIsNone(vision.find_result_return(fixture(both=False)))

    def test_blank_screen_is_not_a_result(self):
        self.assertIsNone(vision.find_result_return(Image.new('RGB', (1048, 925), 'white')))

    def test_wrong_relative_button_positions_are_rejected(self):
        image = fixture(both=False)
        image.paste(vision._template('result-practice.png'), (576, 419))
        self.assertIsNone(vision.find_result_return(image))

    def test_swapped_button_labels_are_rejected(self):
        image = Image.new('RGB', (1048, 925), '#eeeeff')
        image.paste(vision._template('result-practice.png').resize((174, 31)), (206, 619))
        image.paste(vision._template('result-return.png').resize((153, 31)), (576, 619))
        self.assertIsNone(vision.find_result_return(image))

    def test_browser_binding_does_not_scan_documents(self):
        reader = core.ScreenReader()
        with patch.object(reader, '_find_window', return_value=object()), \
                patch.object(reader, '_find_content_doc') as scan:
            self.assertTrue(reader.connect_window())
        scan.assert_not_called()

    def test_bound_browser_does_not_repeat_window_discovery(self):
        reader = core.ScreenReader()
        reader.win = object()
        with patch.object(reader, '_find_content_doc', return_value=object()), \
                patch.object(reader, '_find_window') as discover, \
                patch.object(reader, '_dump', return_value=[{'text': '题目'}]):
            self.assertEqual(reader.read(), [{'text': '题目'}])
        discover.assert_not_called()

    def test_expected_chapter_document_beats_old_list_containing_same_title(self):
        reader = core.ScreenReader()
        reader.preferred_title = '第十七章单元测试'
        listing = SimpleNamespace(ControlTypeName='DocumentControl', IsOffscreen=False)
        exam = SimpleNamespace(ControlTypeName='DocumentControl', IsOffscreen=False)
        reader.win = SimpleNamespace(ControlTypeName='WindowControl', GetChildren=lambda: [listing, exam])
        def dump(doc, **kwargs):
            if doc is listing:
                return [{'text': '第十七章单元测试'}, {'text': '未提交'}] + [{'text': '开始答题'}] * 20
            return [{'text': '第十七章单元测试'}, {'text': '题目数'}]
        with patch.object(reader, '_dump', side_effect=dump):
            self.assertIs(reader._find_content_doc(), exam)

    def test_invalidate_document_clears_stale_selection_and_sets_expected_title(self):
        reader = core.ScreenReader()
        reader.doc = object()
        reader.invalidate_document('第十七章单元测试')
        self.assertIsNone(reader.doc)
        self.assertEqual(reader.preferred_title, '第十七章单元测试')
        reader.invalidate_document()
        self.assertEqual(reader.preferred_title, '')

    def test_named_return_bypasses_both_full_tree_scans(self):
        target = dict(text='返回作业考试', x=206, y=619, w=174, h=31,
                      cx=293, cy=634, enabled=True, cls='NamedControl')
        reader = SimpleNamespace(find_named_controls=Mock(return_value=[target]),
                                 read=Mock(side_effect=AssertionError('full document read')),
                                 read_window=Mock(side_effect=AssertionError('full window read')))
        self.assertEqual(flow._read(reader, lambda: False, True), [target])

    def test_visual_probe_does_not_capture_other_foreground_windows(self):
        reader = SimpleNamespace(foreground_is_ours=lambda: False)
        with patch.object(core, 'grab_screen') as grab:
            self.assertEqual(flow.probe_result_popup(reader), [])
        grab.assert_not_called()

    def test_visual_probe_adds_browser_screen_offset(self):
        image = Image.new('RGB', (1400, 1200), 'black')
        image.paste(fixture(), (100, 120))
        reader = SimpleNamespace(foreground_is_ours=lambda: True,
                                 win=SimpleNamespace(BoundingRectangle=SimpleNamespace(
                                     left=100, top=120, right=1148, bottom=1045)))
        with patch.object(core, 'grab_screen', return_value=image):
            targets = flow.probe_result_popup(reader)
        self.assertEqual(len(targets), 1)
        self.assertLess(abs(targets[0]['cx'] - 393), 4)
        self.assertLess(abs(targets[0]['cy'] - 754), 4)

    def test_fast_click_has_no_animation_or_fixed_pause(self):
        with patch.object(core.pyautogui, 'moveTo') as move, \
                patch.object(core.pyautogui, 'click') as click, \
                patch.object(core.time, 'sleep') as sleep:
            core.Clicker({'fast_click': True}).click(500, 300)
        move.assert_called_once_with(500, 300, _pause=False)
        click.assert_called_once_with(_pause=False)
        sleep.assert_not_called()
        # pyautogui 的瞬时 FAILSAFE 已关闭（换分辨率/高 DPI 机器上 SetCursorPos
        # 被夹到 (0,0) 会误触发急停）；急停改由 start_corner_guard 的"停留"判定。
        self.assertFalse(core.pyautogui.FAILSAFE)

    def test_corner_guard_is_the_emergency_stop_now(self):
        """新的急停：光标停左上角够久才停，工程上由 start_corner_guard 负责。"""
        self.assertTrue(hasattr(core, 'start_corner_guard'))
        self.assertTrue(core.CORNER_HOLD > 0)
        stop = threading.Event()
        with patch.object(core, 'cursor_pos', return_value=(0, 0)), \
                patch.object(core.time, 'sleep'), \
                patch.object(core, 'CORNER_HOLD', 0.0):
            core.start_corner_guard(stop, log=lambda _: None)
            for _ in range(200):
                if stop.is_set():
                    break
                time.sleep(0.01)
        self.assertTrue(stop.is_set())


if __name__ == '__main__':
    unittest.main(verbosity=2)
