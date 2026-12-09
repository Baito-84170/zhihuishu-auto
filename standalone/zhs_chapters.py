"""章节作业连续运行：只通过现有 UIA/鼠标接口操作，不注入网页。"""
import copy
import re
import time
import unicodedata

import zhs_standalone as core


CHAPTER_RE = re.compile(r'^第[零〇一二两三四五六七八九十百千万\d]+章.{0,35}(?:测试|作业)$')
SUCCESS_RE = re.compile(r'提交成功|作业已提交|已成功提交|提交完成|本次得分|作业得分|提交时间')
INCOMPLETE_RE = re.compile(r'(?:还有|存在).*(?:未答|未作答|未完成)|(?:未作答|未答题)\s*[：:]?\s*[1-9]\d*')
CONFIRM_RE = re.compile(r'(?:确定|确认|是否).{0,12}(?:提交|交卷)|提交后.{0,20}(?:修改|更改)|交卷后')
START_TEXT = ('开始答题', '继续答题', '去答题')
EMPTY_RE = re.compile(r'暂无(?:作业|数据|内容)|没有未提交|无未提交作业|全部已提交')
SCORE_RE = re.compile(r'本章测试.{0,10}得分|本章(?:测验|作业).{0,10}得分')
RESULT_RETURN_TEXT = ('返回作业考试', '返回作业/考试', '返回作业', '返回作业列表', '返回列表')
RETURN_TEXT = RESULT_RETURN_TEXT + ('作业列表', '返回', '完成')
CONFIRM_TEXT = ('确定', '确认', '确认提交', '确定提交', '提交', '好的')
FAST_RETURN_TEXT = ('返回作业考试', '返回作业/考试')


class FlowError(RuntimeError):
    pass


class FlowStopped(FlowError):
    pass


def _visible(items):
    return [it for it in items if not core.is_offscreen(it)
            and it.get('w', 0) > 0 and it.get('h', 0) > 0]


def _read(reader, stop, include_overlays=False):
    if stop():
        raise FlowStopped('收到停止请求')
    if include_overlays:
        probe = probe_result_popup(reader)
        if probe:
            return probe
    items = _visible(reader.read())
    if include_overlays:
        # 提交确认框和成绩弹窗可能挂在 Document 外部的独立容器里。
        read_window = getattr(reader, 'read_window', None)
        if callable(read_window):
            seen = {(it['text'], it['x'], it['y'], it['w'], it['h']) for it in items}
            for it in _visible(read_window(max_nodes=4000)):
                key = (it['text'], it['x'], it['y'], it['w'], it['h'])
                if key not in seen:
                    items.append(it)
                    seen.add(key)
    if core.has_captcha(items):
        raise FlowError('出现验证码，请手动完成后重新开始')
    return items


def probe_result_popup(reader):
    """先按明确按钮名查询；图片按钮再用双模板识别，不靠固定坐标猜。"""
    named = getattr(reader, 'find_named_controls', None)
    if callable(named):
        items = named(FAST_RETURN_TEXT)
        if button(items, FAST_RETURN_TEXT):
            return _visible(items)
    # 视觉路径仅在题目浏览器确实处于前台时执行，防止识别到其他窗口。
    foreground = getattr(reader, 'foreground_is_ours', None)
    if not callable(foreground) or not foreground():
        return []
    try:
        from zhs_popup_vision import find_result_return
        image = core.grab_screen()
        if image is None:
            return []
        rect = reader.win.BoundingRectangle
        bounds = (max(0, rect.left), max(0, rect.top), min(image.width, rect.right), min(image.height, rect.bottom))
        if bounds[2] <= bounds[0] or bounds[3] <= bounds[1]:
            return []
        target = find_result_return(image.crop(bounds))
        if target:
            for key in ('x', 'cx'):
                target[key] += bounds[0]
            for key in ('y', 'cy'):
                target[key] += bounds[1]
            return [target]
    except Exception:
        pass
    return []


def _pause(seconds, stop):
    if not core.sleep_interruptible(seconds, stop):
        raise FlowStopped('收到停止请求')


def wait_page(reader, predicate, cfg, stop, timeout=None, include_overlays=False):
    """页面一就绪就继续；超时只停止，不将加载失败视为最后一题。"""
    settings = cfg.get('chapters') or {}
    deadline = time.monotonic() + float(timeout or settings.get('page_timeout', 12))
    interval = max(0.05, float(settings.get('poll_interval', 0.25)))
    while True:
        items = _read(reader, stop, include_overlays)
        if predicate(items):
            return items
        remain = deadline - time.monotonic()
        if remain <= 0:
            return None
        _pause(min(interval, remain), stop)


def button(items, texts):
    wanted = {re.sub(r'\s+', '', text) for text in texts}
    candidates = [it for it in _visible(items)
                  if re.sub(r'\s+', '', it['text']) in wanted and it.get('enabled', True)]
    candidates.sort(key=lambda it: (it.get('cls') != 'ButtonControl', it['y'], it['x']))
    return candidates[0] if candidates else None


def is_result_popup(items):
    """得分说明加明确的返回按钮，允许题目页仍留在弹窗背后。"""
    return bool(button(items, FAST_RETURN_TEXT) or (button(items, RESULT_RETURN_TEXT) and any(
        SCORE_RE.search(it['text']) or SUCCESS_RE.search(it['text']) for it in _visible(items))))


def confirmation_button(items):
    if any(CONFIRM_RE.search(it['text']) for it in _visible(items)):
        return button(items, CONFIRM_TEXT)
    return None


def chapter_title(items):
    titles = [it for it in _visible(items) if CHAPTER_RE.fullmatch(clean_title(it['text']))]
    titles.sort(key=lambda it: (it['y'], it['x']))
    return clean_title(titles[0]['text']) if titles else ''


def clean_title(text):
    return re.sub(r'[\s\u200b\u200c\u200d\ufeff]+', '', unicodedata.normalize('NFKC', text))


def invalidate_page(reader, expected=''):
    invalidate = getattr(reader, 'invalidate_document', None)
    if callable(invalidate):
        invalidate(expected)
    else:
        reader.doc = None


def wait_exam_ready(reader, expected, cfg, stop, log, previous_signature=None):
    """标题就绪与题目就绪分别判断；定期重新绑定 Document，避免卡在旧页。"""
    settings = cfg.get('chapters') or {}
    timeout = float(settings.get('chapter_open_timeout', 30) if previous_signature is None
                    else settings.get('page_timeout', 12))
    deadline = time.monotonic() + timeout
    last_rebind = -float('inf')
    matched = False
    announced = False
    scrolled = False
    last = []
    while True:
        now = time.monotonic()
        if now - last_rebind >= 0.5:
            invalidate_page(reader, expected)
            last_rebind = now
        last = _read(reader, stop)
        title = chapter_title(last)
        if title == expected:
            matched = True
            questions = core.group_questions(last)
            if questions and (previous_signature is None or question_signature(questions) != previous_signature):
                return last
            if not questions and not announced:
                log(f'已打开「{expected}」，等待题目和选项，不重复点击开始答题')
                announced = True
            # 标题和题目数量已加载、但选项仍在视口外时，只向下滚动一次。
            metadata_ready = any('题目数' in it['text'] or '总题数' in it['text'] for it in last)
            if not questions and metadata_ready and not scrolled:
                scrolled = True
                if reader.activate():
                    rect = reader.win.BoundingRectangle
                    x = rect.left + rect.width() * 3 // 4
                    y = rect.top + rect.height() * 2 // 3
                    if core.on_screen(x, y):
                        core.wheel(-3, x, y)
                        log('已向下滚动到题目区域，继续识别')
                        invalidate_page(reader, expected)
        remain = deadline - time.monotonic()
        if remain <= 0:
            break
        _pause(min(max(0.05, float(settings.get('poll_interval', 0.08))), remain), stop)
    actual = chapter_title(last) or '未读到章节标题'
    options = sum(bool(core.OPT_RE.match(it['text'])) for it in last)
    summary = f'期望「{expected}」，实际「{actual}」，读取 {len(last)} 个节点、{options} 个字母选项'
    log('页面识别诊断：' + summary)
    if previous_signature is not None:
        raise FlowError('点击下一题后题目未变化或尚未就绪；' + summary)
    if matched:
        raise FlowError('章节已打开，但题目或选项暂未识别；' + summary)
    raise FlowError('章节标题不一致或尚未就绪；' + summary)


def open_assignment(reader, clicker, row, cfg, stop, log):
    """点击后先留出导航缓冲，再丢弃旧页面并等待题目就绪。"""
    _click(reader, clicker, row['button'], stop, log)
    delay = max(1.0, float((cfg.get('chapters') or {}).get('chapter_open_delay', 1.2)))
    log(f'等待作业页面加载 {delay:g} 秒，然后开始识别')
    _pause(delay, stop)
    return wait_exam_ready(reader, row['name'], cfg, stop, log)


def assignment_rows(items):
    """以标题所在行绑定右侧开始按钮，避免点到另一章的同名按钮。"""
    titles = {}
    for it in _visible(items):
        name = clean_title(it['text'])
        if CHAPTER_RE.fullmatch(name) and (name not in titles or it['y'] < titles[name]['y']):
            titles[name] = it
    ordered = sorted(titles.items(), key=lambda pair: (pair[1]['y'], pair[1]['x']))
    starts = [it for it in _visible(items) if it['text'].strip() in START_TEXT
              and it.get('enabled', True)]
    rows = []
    for index, (name, title) in enumerate(ordered):
        bottom = ordered[index + 1][1]['y'] if index + 1 < len(ordered) else title['y'] + 450
        matches = [it for it in starts if title['y'] - 20 <= it['cy'] < bottom
                   and it['cx'] > title['x']]
        if matches:
            rows.append({'name': name, 'button': min(matches, key=lambda it: abs(it['cy'] - title['cy']))})
    return rows


def is_assignment_list(items):
    texts = {it['text'].strip() for it in _visible(items)}
    return '未提交' in texts and ('已提交' in texts or bool(assignment_rows(items)))


def question_signature(questions):
    # 保留完整题干和选项，不能仅比较题干前 80 字。
    return tuple((q.get('type'), q.get('stem', q['key']),
                  tuple((o['letter'], o['label']) for o in q['options'])) for q in questions)


def _click(reader, clicker, target, stop, log):
    if stop():
        raise FlowStopped('收到停止请求')
    if target.get('cls') == 'VisualResultReturn':
        log(f'→ 图片匹配返回作业考试 ({target["cx"]},{target["cy"]})，匹配度 {target["visual_score"]}')
    if not core.click_item(reader, clicker, target, log):
        raise FlowError(f'未能点击「{target["text"]}」')


def _grab(reader, cfg, solver, log):
    """交卷后抄标准答案。失败一律吞掉，绝不影响主流程。"""
    if solver is None or not (cfg.get('chapters') or {}).get('grab_answers', True):
        return 0
    try:
        return core.collect_answers_from_page(reader, solver, cfg, log=log)
    except Exception:
        return 0


def finish_assignment(reader, clicker, cfg, stop, log, name='', solver=None):
    """保存最后一题，只在看到成功结果或未提交列表后确认提交成功。

    solver 传进来时，会在确认成功后就地收集标准答案写进题库 ——
    这一页通常写着「正确答案：X」，抄下来下次同题直接命中。
    """
    if cfg.get('dry_run'):
        log('（干跑：不保存、不提交）')
        return False
    try:
        items = _read(reader, stop, include_overlays=True)
        if is_result_popup(items):
            log('✅ 已显示成绩结果，不再重复保存或提交')
            _grab(reader, cfg, solver, log)
            return True
        pending_confirm = confirmation_button(items)
        if not pending_confirm and not core.looks_like_exam(items):
            raise FlowError('当前页面不是作业题目页')
        save = None if pending_confirm else button(items, ('保存', '保存答案'))
        if save:
            log('→ 保存最后一题')
            _click(reader, clicker, save, stop, log)
            _pause(0.25, stop)
            items = wait_page(reader, lambda data: not any('保存中' in it['text'] for it in data)
                              and bool(core.find_submit_button(data)), cfg, stop)
            if items is None:
                raise FlowError('保存后页面未就绪')
        submit = None if pending_confirm else core.find_submit_button(items)
        if not pending_confirm and (not submit or not submit.get('enabled', True)):
            raise FlowError('未找到可用的提交作业按钮')
        if not pending_confirm:
            log('→ 提交作业')
            _click(reader, clicker, submit, stop, log)
        confirmed = False

        def result(data):
            nonlocal confirmed
            texts = [it['text'].strip() for it in data]
            if any(INCOMPLETE_RE.search(text) for text in texts):
                raise FlowError('网站提示有未完成的题目，停止自动提交')
            if is_result_popup(data):
                return True
            confirm = confirmation_button(data)
            if confirm:
                # 弹窗后面可能仍有列表标签，须先处理弹窗，不能据此判为提交成功。
                if not confirmed and (submit is None or (confirm['cx'], confirm['cy']) != (submit['cx'], submit['cy'])):
                    log('→ 确认提交')
                    _click(reader, clicker, confirm, stop, log)
                    confirmed = True
                return False
            if is_assignment_list(data):
                if name and any(row['name'] == name for row in assignment_rows(data)):
                    return False
                return True
            # 原题页可能有“提交时间”说明，须同时确认提交按钮已经消失。
            if not core.find_submit_button(data) and any(SUCCESS_RE.search(text) for text in texts):
                return True
            return False

        if wait_page(reader, result, cfg, stop, include_overlays=True) is None:
            raise FlowError('未看到提交成功的结果，停止；不会重复点击提交')
        log('✅ 已确认作业提交成功')
        _grab(reader, cfg, solver, log)
        return True
    except FlowStopped:
        raise
    except FlowError as error:
        log(f'✗ {error}')
        return False


def return_to_assignments(reader, clicker, cfg, stop, log, solver=None):
    for attempt in range(5):
        items = _read(reader, stop, include_overlays=True)
        result_popup = is_result_popup(items)
        if result_popup:
            # 成绩弹窗就在眼前，趁关掉之前把标准答案抄下来
            _grab(reader, cfg, solver, log)
        if not result_popup and is_assignment_list(items):
            return items
        if attempt == 4:
            break
        target = button(items, RESULT_RETURN_TEXT if result_popup else RETURN_TEXT)
        if target:
            log('← 点击「' + target['text'].strip() + '」返回作业列表')
            _click(reader, clicker, target, stop, log)
        else:
            log('← 返回作业列表')
            if not reader.activate():
                raise FlowError('不能激活题目浏览器，未发送后退快捷键')
            core.pyautogui.hotkey('alt', 'left')
        invalidate_page(reader)
        items = wait_page(reader, lambda data: not is_result_popup(data) and is_assignment_list(data),
                          cfg, stop, timeout=3, include_overlays=True)
        if items is not None:
            return items
    raise FlowError('未返回作业列表，请回到“未提交”列表后再开始')


def next_assignment(reader, clicker, cfg, done, stop, log):
    items = _read(reader, stop)
    pending_tab = button(items, ('未提交',))
    if not pending_tab:
        raise FlowError('找不到“未提交”标签，停止')
    _click(reader, clicker, pending_tab, stop, log)
    _pause(0.25, stop)
    if wait_page(reader, lambda data: is_assignment_list(data) and (
            bool(assignment_rows(data)) or any(EMPTY_RE.search(it['text']) for it in data)),
            cfg, stop) is None:
        raise FlowError('未提交列表未就绪，不能确认是否还有后续章节')
    last_view, unchanged = None, 0
    at_top = False
    for _ in range(int(cfg['chapters'].get('list_scroll_limit', 60))):
        items = _read(reader, stop)
        if not is_assignment_list(items):
            raise FlowError('未识别到“未提交”作业列表')
        for row in assignment_rows(items) if at_top else []:
            target = row['button']
            if (row['name'] not in done and core.on_screen(target['cx'], target['cy'])
                    and not core.in_dead_zone(target['cy'])):
                return row
        view = tuple((it['text'], it['y']) for it in items)
        unchanged = unchanged + 1 if view == last_view else 0
        last_view = view
        if unchanged >= 2:
            if not at_top:
                at_top = True
                last_view, unchanged = None, 0
                continue
            page = button(items, ('下一页',))
            if page:
                _click(reader, clicker, page, stop, log)
                if wait_page(reader, lambda data: tuple((it['text'], it['y']) for it in data) != view,
                             cfg, stop) is None:
                    raise FlowError('作业列表下一页未加载')
                last_view, unchanged = None, 0
                continue
            return None
        if not reader.activate():
            raise FlowError('不能激活浏览器，未滚动作业列表')
        rect = reader.win.BoundingRectangle
        anchor = (rect.left + rect.width() // 2, rect.top + rect.height() // 2)
        if not core.on_screen(*anchor) or not core.wheel(-4 if at_top else 25, *anchor):
            raise FlowError('作业列表滚动失败')
        _pause(0.25, stop)
    raise FlowError('作业列表扫描达到上限，停止以避免循环')


def run_chapters(cfg, should_stop=None, log=print):
    stop = should_stop or (lambda: False)
    cfg = copy.deepcopy(cfg)
    settings = {**core.DEFAULT_CONFIG['chapters'], **(cfg.get('chapters') or {})}
    cfg['chapters'] = settings
    cfg['interval_ms'] = max(0, int(settings['interval_ms']))
    cfg['fast_click'] = bool(settings.get('fast_click', True))
    stats = {'chapters': 0, 'questions': 0, 'resumed': 0, 'stopped': False, 'complete': False}
    reader = core.ScreenReader(cfg['browser_keyword'])
    connect = getattr(reader, 'connect_window', reader.connect)
    if not connect():
        log('✗ 未连接到题目浏览器')
        return stats
    try:
        if not cfg.get('dry_run') and not reader.activate():
            raise FlowError('无法激活题目浏览器')
        items = _read(reader, stop, include_overlays=True)
        if cfg.get('dry_run'):
            rows = assignment_rows(items)
            if is_result_popup(items):
                log('干跑：已显示成绩弹窗；正式运行将点击返回作业考试，不重复答题')
            elif confirmation_button(items):
                log('干跑：已显示提交确认框；正式运行将点击确定并等待成绩结果')
            elif is_assignment_list(items):
                for row in rows:
                    log('将处理：' + row['name'])
                log(f'干跑：本页识别到 {len(rows)} 章；不切页、不点击、不提交')
            else:
                log(f'干跑：当前章节 {chapter_title(items) or "标题未识别"}；'
                    f'本屏识别到 {len(core.group_questions(items))} 题，不点击、不提交')
            return stats
        if not (is_assignment_list(items) or core.looks_like_exam(items)
                or is_result_popup(items) or confirmation_button(items)):
            raise FlowError('请先打开章节作业题目页、提交弹窗，或“未提交”作业列表')
        if not reader.activate():
            raise FlowError('无法激活题目浏览器')
        clicker = core.Clicker(cfg)
        solver = core.Solver(cfg, log=log)
        done = set()
        if is_result_popup(items) or confirmation_button(items):
            name = chapter_title(items)
            already_submitted = is_result_popup(items)
            if not already_submitted and not finish_assignment(reader, clicker, cfg, stop, log, name, solver=solver):
                raise FlowError('提交确认未完成，停止后续章节')
            if name:
                done.add(name)
            if already_submitted:
                stats['resumed'] = 1
                log('↻ 从成绩弹窗恢复，直接返回作业列表')
            else:
                stats['chapters'] += 1
            return_to_assignments(reader, clicker, cfg, stop, log, solver=solver)
        if not core.preflight_quota(cfg, log):
            return stats
        for _ in range(max(0, int(settings['max_chapters']) - stats['chapters'])):
            items = _read(reader, stop)
            expected = ''
            if is_assignment_list(items):
                row = next_assignment(reader, clicker, cfg, done, stop, log)
                if row is None:
                    stats['complete'] = True
                    log('✅ 未提交列表中已无可继续处理的章节作业')
                    break
                expected = row['name']
                log('→ 打开 ' + expected)
                items = open_assignment(reader, clicker, row, cfg, stop, log)
            name = chapter_title(items)
            if not name or name in done:
                raise FlowError('章节标题未识别或重复出现，停止以避免重复提交')
            if not core.group_questions(items):
                items = wait_exam_ready(reader, name, cfg, stop, log)
            log('── 章节作业：' + name + ' ──')
            for _ in range(int(settings['max_pages'])):
                questions = core.group_questions(items)
                if not questions:
                    raise FlowError('未识别到题目，停止，不将空白页当作答完')
                signature = question_signature(questions)
                answered, stopped = core.answer_page(reader, clicker, solver, cfg, questions, stop, log)
                if stopped:
                    raise FlowStopped('答题已停止')
                if answered != len(questions):
                    raise FlowError('有题目未成功作答，停止自动翻页和提交')
                stats['questions'] += answered
                items = _read(reader, stop)
                if chapter_title(items) != name:
                    raise FlowError('答题过程中章节发生变化，停止')
                if question_signature(core.group_questions(items)) != signature:
                    raise FlowError('作答后题目意外变化，停止以避免漏答')
                following = core.find_next_button(items)
                if not following:
                    # 再确认一次页面稳定，排除加载时按钮暂时消失。
                    _pause(0.25, stop)
                    items = _read(reader, stop)
                    following = core.find_next_button(items)
                    if not following:
                        if not core.group_questions(items) or chapter_title(items) != name:
                            raise FlowError('末题页面未就绪，未提交')
                        if question_signature(core.group_questions(items)) != signature:
                            raise FlowError('确认末题时题目发生变化，未提交')
                        if not finish_assignment(reader, clicker, cfg, stop, log, name, solver=solver):
                            raise FlowError('提交未完成，停止后续章节')
                        break
                _click(reader, clicker, following, stop, log)
                items = wait_exam_ready(reader, name, cfg, stop, log, previous_signature=signature)
            else:
                raise FlowError('本章题目页数达到上限，未提交')
            stats['chapters'] += 1
            done.add(name)
            return_to_assignments(reader, clicker, cfg, stop, log, solver=solver)
        else:
            log('⚠ 已达到本次章节数上限')
    except FlowStopped as error:
        stats['stopped'] = True
        log(f'⏹ {error}')
    except FlowError as error:
        stats['error'] = str(error)
        log(f'✗ {error}')
    log(f'合计：已提交 {stats["chapters"]} 章，作答 {stats["questions"]} 题')
    return stats
