"""离线对比修改前代码；不会移动鼠标、访问课程或调用 AI。"""
import copy
import importlib.util
from pathlib import Path
import statistics
import time
from types import SimpleNamespace
from unittest.mock import Mock, patch

import zhs_standalone as current


ROOT = Path(__file__).resolve().parent


def load_baseline():
    path = ROOT / 'backup-before-chapter-flow' / 'zhs_standalone.py'
    spec = importlib.util.spec_from_file_location('chapter_baseline', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fixed_wait(module, interval):
    cfg = copy.deepcopy(module.DEFAULT_CONFIG)
    cfg.update(dry_run=False, verify_before_click=False, interval_ms=interval)
    q = {'key': 'benchmark', 'stem': '离线测试题', 'type': 'single',
         'options': [{'letter': 'A', 'label': '测试选项', 'cx': 500, 'cy': 300}]}
    solver = SimpleNamespace(solve=lambda q: ('A', 'cache'), stats={})
    scheduled = []
    with patch.object(module, 'click_item', return_value=True), \
            patch.object(module, 'on_screen', return_value=True), \
            patch.object(module, 'in_dead_zone', return_value=False), \
            patch.object(module, 'sleep_interruptible', side_effect=lambda seconds, stop: scheduled.append(seconds) or True):
        answered, _ = module.answer_page(Mock(), Mock(), solver, cfg, [q] * 20, log=lambda _: None)
    assert answered == 20
    return sum(scheduled) / answered


class Node:
    Name = '离线节点'
    ControlTypeName = 'TextControl'
    IsEnabled = True
    BoundingRectangle = SimpleNamespace(left=0, top=0, width=lambda: 100, height=lambda: 20)

    def __init__(self, children=()):
        self.children = children

    def GetChildren(self):
        return self.children


def traversal(module, root):
    reader = module.ScreenReader()
    times = []
    for _ in range(9):
        start = time.perf_counter()
        data = reader._dump(root)
        times.append(time.perf_counter() - start)
    assert len(data) == 8000
    return statistics.median(times), data


def main():
    baseline = load_baseline()
    before = fixed_wait(baseline, baseline.DEFAULT_CONFIG['interval_ms'])
    same_settings = fixed_wait(current, baseline.DEFAULT_CONFIG['interval_ms'])
    after = fixed_wait(current, current.DEFAULT_CONFIG['chapters']['interval_ms'])
    root = Node([Node() for _ in range(7999)])
    old_time, old_data = traversal(baseline, root)
    new_time, new_data = traversal(current, root)
    assert old_data == new_data
    report = (
        '# 章节作业性能验证\n\n'
        '基准为本次修改前的本地备份。测试只运行算法和模拟输入，不连接课程或 AI。\n\n'
        '| 项目 | 修改前 | 修改后 | 变化 |\n'
        '| --- | --- | --- | --- |\n'
        f'| 同为 800ms 设置的每道单选固定等待 | {before:.2f}s | {same_settings:.2f}s | 减少 {(1 - same_settings / before) * 100:.1f}% |\n'
        f'| 章节模式每道单选固定等待 | {before:.2f}s | {after:.2f}s | 减少 {(1 - after / before) * 100:.1f}% |\n'
        f'| 8000 节点模拟页面树遍历中位数 | {old_time * 1000:.2f}ms | {new_time * 1000:.2f}ms | 吞吐量 {old_time / new_time:.2f} 倍 |\n\n'
        '固定等待通过执行真实 answer_page、拦截 sleep 累加得到；不包含 AI 响应、鼠标移动和网站加载。\n'
        '树遍历使用同一棵模拟树，运行 9 次取中位数，并核对输出完全一致；真实 UIA 的跨进程读取成本未计入。\n'
        '章节切页采用有超时的页面状态等待，页面就绪即可继续，替代固定等待 1.6 秒。\n'
        '这些局部指标不能推出整门课程总耗时必然减半；全流程速度还取决于 AI 和网络。\n'
    )
    (ROOT / '性能验证.md').write_text(report, encoding='utf-8')
    print(report)


if __name__ == '__main__':
    main()
