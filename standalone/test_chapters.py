"""章节流程离线测试，不连接课程、不移动鼠标、不调用 AI。"""
import copy
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import zhs_standalone as core
import zhs_chapters as flow


def item(text, x=400, y=100, w=160, h=24, **extra):
    return dict(text=text, x=x, y=y, w=w, h=h, cx=x + w // 2,
                cy=y + h // 2, cls='ButtonControl', enabled=True, **extra)


def question(number=1):
    return {'key': f'question-{number}', 'stem': f'完整题干 {number}', 'type': 'single',
            'options': [{'letter': 'A', 'label': '选项甲', 'cx': 500, 'cy': 300},
                        {'letter': 'B', 'label': '选项乙', 'cx': 500, 'cy': 350}]}


class Course:
    def __init__(self, in_list=False):
        self.pending = ['第三章单元测试', '第四章单元测试']
        self.name = self.pending[0]
        self.page = 1
        self.state = 'list' if in_list else 'exam'
        self.last_page = 2
        self.clicks = []
        self.stop = False
        self.next_stuck = self.submit_stuck = self.incomplete = self.captcha = False
        self.direct_list = False
        self.score_popup = False
        self.confirm_outside_document = False
        self.result_outside_document = False
        self.reader = SimpleNamespace(read=self.read, connect=lambda: True,
                                      read_window=self.read_window,
                                      activate=lambda: True, doc=object(),
                                      win=SimpleNamespace(BoundingRectangle=SimpleNamespace(
                                          left=0, top=0, width=lambda: 1920, height=lambda: 1080)))

    def read(self):
        if self.state == 'list':
            data = [item('未提交'), item('已提交', x=600)]
            if not self.pending:
                data.append(item('暂无数据', y=400))
            for index, name in enumerate(self.pending):
                y = 180 + index * 220
                data.extend([item(name, x=350, y=y), item('开始答题', x=1500, y=y)])
            return data
        if self.state == 'result' and not self.score_popup:
            return [item('提交成功'), item('返回作业列表', y=500)]
        data = [item(self.name, x=200, y=100), item('提交作业', x=1500, y=60),
                item('测试题干', y=220, q=question(self.page))]
        if self.page < self.last_page:
            data.append(item('下一题', x=900, y=800))
        else:
            data.append(item('保存', x=900, y=800))
        if self.state == 'confirm' and not self.confirm_outside_document:
            data += [item('是否确认提交作业？', y=400), item('确定', x=1000, y=500)]
        if self.state == 'result' and not self.result_outside_document:
            data += self.score_items()
        if self.incomplete:
            data.append(item('还有 1 道题未答，请检查', y=440))
        if self.captcha:
            data.append(item('请完成安全验证', y=440))
        return data

    def score_items(self):
        return [item('本章测试你的得分为', y=130), item('12', y=160),
                item('返回作业考试', x=200, y=620), item('练一练', x=600, y=620)]

    def read_window(self, **kwargs):
        if self.state == 'confirm' and self.confirm_outside_document:
            return [item('是否确认提交?提交后,批阅过的试卷不能再修改!', y=400),
                    item('取消', x=800, y=500), item('确定', x=1000, y=500)]
        if self.state == 'result' and self.result_outside_document:
            return self.score_items()
        return []

    def click(self, reader, clicker, target, log):
        text = target['text']
        self.clicks.append((text, self.name))
        if text == '开始答题':
            index = (target['y'] - 180) // 220
            self.name, self.page, self.state = self.pending[index], 1, 'exam'
        elif text == '下一题' and not self.next_stuck:
            self.page += 1
        elif text == '提交作业' and not self.submit_stuck:
            self.state = 'confirm'
            if self.direct_list:
                self.pending.remove(self.name)
                self.state = 'list'
        elif text == '确定':
            self.state = 'result'
            self.pending.remove(self.name)
        elif text in ('返回作业列表', '返回作业考试'):
            self.state = 'list'
        return True


def grouped(items):
    return [it['q'] for it in items if 'q' in it]


class ChapterFlowTests(unittest.TestCase):
    def setUp(self):
        self.cfg = copy.deepcopy(core.DEFAULT_CONFIG)
        self.cfg.update(mode='chapters', dry_run=False)
        self.cfg['chapters'].update(page_timeout=0.005, chapter_open_timeout=0.01, poll_interval=0.05,
                                    max_chapters=10, max_pages=5)
        self.course = Course()
        self.logs = []
        self.answer = Mock(side_effect=lambda r, c, s, cfg, qs, stop, log: (len(qs), False))
        patches = [
            patch.object(core, 'ScreenReader', return_value=self.course.reader),
            patch.object(core, 'Solver', return_value=Mock()),
            patch.object(core, 'Clicker', return_value=Mock()),
            patch.object(core, 'preflight_quota', return_value=True),
            patch.object(core, 'group_questions', side_effect=grouped),
            patch.object(core, 'click_item', side_effect=self.course.click),
            patch.object(core, 'answer_page', self.answer),
            patch.object(core, 'sleep_interruptible', side_effect=lambda s, stop: not stop()),
            patch.object(core, 'wheel', return_value=True),
            patch.object(core, 'on_screen', return_value=True),
            patch.object(core, 'in_dead_zone', return_value=False),
        ]
        for mock in patches:
            mock.start()
            self.addCleanup(mock.stop)

    def run_course(self):
        return flow.run_chapters(self.cfg, should_stop=lambda: self.course.stop, log=self.logs.append)

    def test_last_question_saves_submits_and_continues_to_next_chapter(self):
        self.course.page = 2
        result = self.run_course()
        self.assertTrue(result['complete'], self.logs)
        self.assertEqual(result['chapters'], 2)
        self.assertEqual(result['questions'], 3)
        events = [event[0] for event in self.course.clicks]
        self.assertEqual(events[:3], ['保存', '提交作业', '确定'])
        self.assertEqual(events.count('提交作业'), 2)
        self.assertEqual(events.count('开始答题'), 1)

    def test_can_start_from_pending_assignment_list(self):
        self.course.state = 'list'
        result = self.run_course()
        self.assertEqual(result['chapters'], 2, self.logs)
        self.assertEqual(result['questions'], 4)

    def test_score_popup_returns_to_assignments_without_practice(self):
        self.course.page = 2
        self.course.score_popup = True
        result = self.run_course()
        self.assertEqual(result['chapters'], 2, self.logs)
        self.assertTrue(result['complete'])
        clicks = [text for text, _ in self.course.clicks]
        self.assertEqual(clicks.count('返回作业考试'), 2)
        self.assertNotIn('练一练', clicks)

    def test_confirmation_and_score_outside_document_are_handled(self):
        self.course.page = 2
        self.course.score_popup = True
        self.course.confirm_outside_document = True
        self.course.result_outside_document = True
        result = self.run_course()
        self.assertEqual(result['chapters'], 2, self.logs)
        clicks = [text for text, _ in self.course.clicks]
        self.assertEqual(clicks.count('确定'), 2)
        self.assertEqual(clicks.count('返回作业考试'), 2)

    def test_image_only_result_popup_returns_then_opens_next_chapter(self):
        self.course.state = 'result'
        self.course.pending.remove(self.course.name)
        self.course.score_popup = True
        from zhs_popup_vision import find_result_return
        from test_popup_vision import fixture
        visual = find_result_return(fixture())
        self.assertIsNotNone(visual)
        def probe(reader):
            return [visual] if self.course.state == 'result' else []
        with patch.object(flow, 'probe_result_popup', side_effect=probe):
            result = self.run_course()
        self.assertTrue(result['complete'], self.logs)
        self.assertEqual(result['resumed'], 1)
        self.assertEqual(result['chapters'], 1)
        events = [text for text, _ in self.course.clicks]
        self.assertEqual(events[0], '返回作业考试')
        self.assertIn('开始答题', events)
        self.assertNotIn('练一练', events)

    def test_resume_from_score_popup_does_not_answer_or_submit_old_chapter(self):
        self.course.state = 'result'
        self.course.score_popup = self.course.result_outside_document = True
        self.course.pending.remove(self.course.name)
        result = self.run_course()
        self.assertEqual(result['resumed'], 1, self.logs)
        self.assertEqual(result['chapters'], 1)
        self.assertTrue(result['complete'])
        old_clicks = [text for text, chapter in self.course.clicks if chapter == '第三章单元测试']
        self.assertEqual(old_clicks[0], '返回作业考试')
        self.assertNotIn('提交作业', old_clicks)
        self.assertNotIn('保存', old_clicks)

    def test_resume_from_confirmation_clicks_confirm_once_without_resubmitting(self):
        self.course.state = 'confirm'
        self.course.confirm_outside_document = True
        self.course.score_popup = True
        result = self.run_course()
        self.assertEqual(result['chapters'], 2, self.logs)
        old_clicks = [text for text, chapter in self.course.clicks if chapter == '第三章单元测试']
        self.assertEqual(old_clicks[0], '确定')
        self.assertEqual(old_clicks.count('确定'), 1)
        self.assertNotIn('提交作业', old_clicks)

    def test_score_popup_dry_run_does_not_return_or_submit(self):
        self.course.state = 'result'
        self.course.score_popup = True
        self.cfg['dry_run'] = True
        self.run_course()
        self.assertEqual(self.course.clicks, [])
        self.answer.assert_not_called()

    def test_score_popup_takes_precedence_over_list_behind_it(self):
        self.course.state = 'result'
        self.course.score_popup = True
        original = self.course.read_window
        def window_data(**kwargs):
            return original(**kwargs) + [item('未提交'), item('已提交')]
        self.course.reader.read_window = window_data
        self.course.pending.remove(self.course.name)
        result = self.run_course()
        self.assertTrue(result['complete'], self.logs)
        self.assertEqual(self.course.clicks[0][0], '返回作业考试')

    def test_stuck_next_button_never_submits(self):
        self.course.next_stuck = True
        result = self.run_course()
        self.assertIn('题目未变化', result['error'])
        self.assertNotIn('提交作业', [text for text, _ in self.course.clicks])

    def test_failed_submission_does_not_open_next_chapter(self):
        self.course.page, self.course.submit_stuck = 2, True
        result = self.run_course()
        self.assertEqual(result['chapters'], 0)
        self.assertNotIn('开始答题', [text for text, _ in self.course.clicks])
        self.assertEqual([text for text, _ in self.course.clicks].count('提交作业'), 1)

    def test_missing_answer_stops_before_navigation(self):
        self.answer.side_effect = None
        self.answer.return_value = (0, False)
        result = self.run_course()
        self.assertIn('未成功作答', result['error'])
        self.assertEqual(self.course.clicks, [])

    def test_incomplete_warning_is_not_confirmed(self):
        self.course.page, self.course.incomplete = 2, True
        result = self.run_course()
        self.assertEqual(result['chapters'], 0)
        self.assertNotIn('确定', [text for text, _ in self.course.clicks])

    def test_captcha_stops_before_clicking(self):
        self.course.captcha = True
        result = self.run_course()
        self.assertIn('验证码', result['error'])
        self.assertEqual(self.course.clicks, [])

    def test_stop_prevents_all_clicks(self):
        self.course.stop = True
        result = self.run_course()
        self.assertTrue(result['stopped'])
        self.assertEqual(self.course.clicks, [])

    def test_dry_run_does_not_move_or_submit(self):
        self.cfg['dry_run'] = True
        self.course.state = 'list'
        result = self.run_course()
        self.assertEqual(result['chapters'], 0)
        self.answer.assert_not_called()
        self.assertEqual(self.course.clicks, [])

    def test_direct_return_to_list_counts_as_submission(self):
        self.course.direct_list = True
        result = self.run_course()
        self.assertEqual(result['chapters'], 2, self.logs)

    def test_unrecognized_chapter_stops(self):
        self.course.name = '未知标题'
        result = self.run_course()
        self.assertIn('章节标题未识别', result['error'])
        self.assertEqual(self.course.clicks, [])

    def test_wrong_chapter_after_open_stops(self):
        self.course.state = 'list'
        original = self.course.click
        def wrong(*args):
            result = original(*args)
            if args[2]['text'] == '开始答题':
                self.course.name = '第九章单元测试'
            return result
        with patch.object(core, 'click_item', side_effect=wrong):
            result = self.run_course()
        self.assertIn('标题不一致', result['error'])
        self.answer.assert_not_called()

    def test_stop_after_submit_does_not_confirm(self):
        self.course.page = 2
        original = self.course.click
        def stopping(*args):
            result = original(*args)
            if args[2]['text'] == '提交作业':
                self.course.stop = True
            return result
        with patch.object(core, 'click_item', side_effect=stopping):
            result = self.run_course()
        self.assertTrue(result['stopped'])
        self.assertNotIn('确定', [text for text, _ in self.course.clicks])

    def test_max_pages_stops_without_submission(self):
        self.cfg['chapters']['max_pages'] = 1
        result = self.run_course()
        self.assertIn('页数达到上限', result['error'])
        self.assertNotIn('提交作业', [text for text, _ in self.course.clicks])


class ReadinessTests(unittest.TestCase):
    def setUp(self):
        self.cfg = copy.deepcopy(core.DEFAULT_CONFIG)
        self.cfg['chapters'].update(page_timeout=0.1, chapter_open_timeout=3, poll_interval=0.08)
        self.name = '第十七章单元测试'
        self.metadata = [item(self.name), item('题目数', y=200), item('5', y=230)]
        self.ready = self.metadata + [item('真实题目', y=400, q=question())]
        self.elapsed = 0
        def pause(seconds, stop):
            if stop():
                return False
            self.elapsed += seconds
            return True
        patches = [patch.object(flow.time, 'monotonic', side_effect=lambda: self.elapsed),
                   patch.object(core, 'sleep_interruptible', side_effect=pause),
                   patch.object(core, 'group_questions', side_effect=grouped),
                   patch.object(core, 'wheel', return_value=True),
                   patch.object(core, 'on_screen', return_value=True)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.reader = SimpleNamespace(doc=object(), read=Mock(return_value=self.ready),
                                     activate=lambda: True, win=SimpleNamespace(BoundingRectangle=SimpleNamespace(
                                         left=0, top=0, width=lambda: 1920, height=lambda: 1080)))

    def test_header_can_load_before_questions_without_false_failure(self):
        self.reader.read.side_effect = [self.metadata] * 20 + [self.ready]
        logs = []
        result = flow.wait_exam_ready(self.reader, self.name, self.cfg, lambda: False, logs.append)
        self.assertEqual(result, self.ready)
        self.assertGreater(self.elapsed, self.cfg['chapters']['page_timeout'])
        self.assertTrue(any('已打开' in line for line in logs))

    def test_open_assignment_waits_for_initial_navigation_before_first_read(self):
        read_times = []
        def read():
            read_times.append(self.elapsed)
            self.assertGreaterEqual(self.elapsed, 1.2)
            return self.ready
        self.reader.read.side_effect = read
        row = {'name': self.name, 'button': item('开始答题')}
        with patch.object(core, 'click_item', return_value=True) as click:
            result = flow.open_assignment(self.reader, Mock(), row, self.cfg, lambda: False, lambda _: None)
        self.assertEqual(result, self.ready)
        self.assertEqual(read_times, [1.2])
        click.assert_called_once()

    def test_open_assignment_keeps_waiting_if_loading_exceeds_one_second(self):
        self.reader.read.side_effect = lambda: self.ready if self.elapsed >= 2.0 else self.metadata
        row = {'name': self.name, 'button': item('开始答题')}
        with patch.object(core, 'click_item', return_value=True):
            result = flow.open_assignment(self.reader, Mock(), row, self.cfg, lambda: False, lambda _: None)
        self.assertEqual(result, self.ready)
        self.assertGreaterEqual(self.elapsed, 2.0)

    def test_open_assignment_stop_during_buffer_prevents_page_read(self):
        row = {'name': self.name, 'button': item('开始答题')}
        with patch.object(core, 'click_item', return_value=True), \
                patch.object(core, 'sleep_interruptible', return_value=False):
            with self.assertRaises(flow.FlowStopped):
                flow.open_assignment(self.reader, Mock(), row, self.cfg, lambda: False, lambda _: None)
        self.reader.read.assert_not_called()

    def test_ready_question_navigation_does_not_get_chapter_open_delay(self):
        result = flow.wait_exam_ready(self.reader, self.name, self.cfg,
                                     lambda: False, lambda _: None, previous_signature=('old',))
        self.assertEqual(result, self.ready)
        self.assertEqual(self.elapsed, 0)

    def test_stale_document_is_rebound_until_new_document_becomes_available(self):
        invalidations = []
        def invalidate(title):
            invalidations.append(title)
            if len(invalidations) >= 2:
                self.reader.read.return_value = self.ready
        self.reader.invalidate_document = invalidate
        self.reader.read.return_value = [item('未提交'), item('已提交')]
        result = flow.wait_exam_ready(self.reader, self.name, self.cfg, lambda: False, lambda _: None)
        self.assertEqual(result, self.ready)
        self.assertGreaterEqual(len(invalidations), 2)
        self.assertTrue(all(title == self.name for title in invalidations))

    def test_first_question_below_header_is_scrolled_into_view_once(self):
        self.reader.read.return_value = self.metadata
        def scroll(*args):
            self.reader.read.return_value = self.ready
            return True
        with patch.object(core, 'wheel', side_effect=scroll) as wheel:
            result = flow.wait_exam_ready(self.reader, self.name, self.cfg, lambda: False, lambda _: None)
        self.assertEqual(result, self.ready)
        wheel.assert_called_once()

    def test_matching_chapter_timeout_is_reported_as_question_read_failure(self):
        self.reader.read.return_value = self.metadata
        with self.assertRaisesRegex(flow.FlowError, '章节已打开，但题目或选项暂未识别') as raised:
            flow.wait_exam_ready(self.reader, self.name, self.cfg, lambda: False, lambda _: None)
        self.assertIn(self.name, str(raised.exception))
        self.assertIn('3 个节点', str(raised.exception))

    def test_wrong_chapter_is_not_scrolled_or_accepted(self):
        self.reader.read.return_value = [item('第十八章单元测试'), item('题目数'), item('题目', q=question())]
        with patch.object(core, 'wheel') as wheel:
            with self.assertRaisesRegex(flow.FlowError, '章节标题不一致'):
                flow.wait_exam_ready(self.reader, self.name, self.cfg, lambda: False, lambda _: None)
        wheel.assert_not_called()

    def test_stop_interrupts_chapter_loading(self):
        with self.assertRaises(flow.FlowStopped):
            flow.wait_exam_ready(self.reader, self.name, self.cfg, lambda: True, lambda _: None)

    def test_spacing_and_zero_width_chars_do_not_change_chapter_identity(self):
        data = [item('第 十七 章\u200b 单元 测试'), item('题目', q=question())]
        self.reader.read.return_value = data
        self.assertEqual(flow.wait_exam_ready(self.reader, self.name, self.cfg,
                                             lambda: False, lambda _: None), data)


class RecognitionTests(unittest.TestCase):
    def test_score_popup_requires_score_text_and_return_button(self):
        self.assertFalse(flow.is_result_popup([item('本章测试你的得分为12')]))
        self.assertTrue(flow.is_result_popup([item('返回作业考试'), item('练一练')]))
        self.assertFalse(flow.is_result_popup([item('返回列表'), item('练一练')]))
        self.assertTrue(flow.is_result_popup([item('本章测试你的得分为'), item('12'),
                                              item('返回 作业 考试')]))

    def test_generic_confirm_button_without_submission_prompt_is_ignored(self):
        self.assertIsNone(flow.confirmation_button([item('确定'), item('请修改课程名称')]))

    def test_failed_option_click_is_not_counted_as_answered(self):
        cfg = copy.deepcopy(core.DEFAULT_CONFIG)
        cfg.update(dry_run=False, verify_before_click=False)
        solver = SimpleNamespace(solve=lambda q: ('A', 'cache'), stats={})
        with patch.object(core, 'click_item', return_value=False), \
                patch.object(core, 'on_screen', return_value=True), \
                patch.object(core, 'in_dead_zone', return_value=False):
            answered, stopped = core.answer_page(Mock(), Mock(), solver, cfg,
                                                [question()], log=lambda _: None)
        self.assertEqual(answered, 0)
        self.assertFalse(stopped)

    def test_single_choice_has_only_one_post_click_wait(self):
        cfg = copy.deepcopy(core.DEFAULT_CONFIG)
        cfg.update(dry_run=False, verify_before_click=False, interval_ms=180)
        solver = SimpleNamespace(solve=lambda q: ('A', 'cache'), stats={})
        with patch.object(core, 'click_item', return_value=True), \
                patch.object(core, 'on_screen', return_value=True), \
                patch.object(core, 'in_dead_zone', return_value=False), \
                patch.object(core, 'sleep_interruptible', return_value=True) as wait:
            self.assertEqual(core.answer_page(Mock(), Mock(), solver, cfg,
                                             [question()], log=lambda _: None), (1, False))
        self.assertEqual(wait.call_count, 1)
        self.assertEqual(wait.call_args.args[0], 0.18)

    def test_each_start_button_is_bound_to_its_own_row(self):
        course = Course(in_list=True)
        rows = flow.assignment_rows(course.read())
        self.assertEqual([row['name'] for row in rows], course.pending)
        self.assertEqual([row['button']['y'] for row in rows], [180, 400])

    def test_disabled_and_hidden_start_buttons_are_ignored(self):
        course = Course(in_list=True)
        data = course.read()
        data[3]['enabled'] = False
        data[-1]['h'] = 0
        self.assertEqual(flow.assignment_rows(data), [])

    def test_screenshot_style_last_judgment_question_is_recognized(self):
        data = [item('第三章单元测试', x=175, y=60), item('提交作业', x=1500, y=60),
                item('5【判断题】（2分）', x=435, y=500),
                item('军事上的落后一旦形成，对国家安全的影响将是致命的。（）', x=435, y=550, w=800),
                item('A. 对', x=505, y=620), item('B. 错', x=505, y=700),
                item('上一题', x=790, y=800), item('保存', x=925, y=800)]
        questions = core.group_questions(data)
        self.assertEqual(len(questions), 1)
        self.assertEqual(questions[0]['type'], 'judge')
        self.assertIsNone(core.find_next_button(data))
        self.assertEqual(core.find_submit_button(data)['text'], '提交作业')
        self.assertEqual(flow.chapter_title(data), '第三章单元测试')

    def test_full_question_text_used_for_page_change(self):
        first, second = question(), question()
        first['stem'] = '很长的相同题干' * 20 + '甲'
        second['stem'] = '很长的相同题干' * 20 + '乙'
        self.assertNotEqual(flow.question_signature([first]), flow.question_signature([second]))

    def test_reordered_options_change_signature(self):
        first, second = question(), question()
        second['options'][0]['label'], second['options'][1]['label'] = '选项乙', '选项甲'
        self.assertNotEqual(flow.question_signature([first]), flow.question_signature([second]))

    def test_solver_cache_does_not_reuse_letters_for_reordered_options(self):
        cfg = copy.deepcopy(core.DEFAULT_CONFIG)
        cfg['bank_path'] = 'nonexistent-test-bank.json'
        cfg['ai'].update(enabled=True, mode='self', api_key='fake-key')
        solver = core.Solver(cfg, log=lambda _: None)
        first, second = question(), question()
        second['options'][0]['label'], second['options'][1]['label'] = '选项乙', '选项甲'
        with patch.object(solver, '_ask_ai_voted', side_effect=[('A', {'A': 1}), ('B', {'B': 1})]) as ask, \
                patch.object(solver, '_log'):
            self.assertEqual(solver.solve(first)[0], 'A')
            self.assertEqual(solver.solve(first)[1], 'cache')
            self.assertEqual(solver.solve(second)[0], 'B')
            self.assertEqual(ask.call_count, 2)


if __name__ == '__main__':
    unittest.main(verbosity=2)
