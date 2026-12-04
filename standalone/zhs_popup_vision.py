"""成绩图片按钮匹配：仅匹配用户提供的返回/练习按钮对，不使用固定屏幕坐标。"""
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageStat, ImageFilter


@lru_cache(maxsize=2)
def _template(name):
    return Image.open(Path(__file__).resolve().parent / 'assets' / name).convert('RGB')


def _purple_boxes(image):
    factor = 3
    small = image.resize((max(1, image.width // factor), max(1, image.height // factor)))
    width, height = small.size
    mask = bytearray(width * height)
    pixels = small.get_flattened_data() if hasattr(small, 'get_flattened_data') else small.getdata()
    for index, (r, g, b) in enumerate(pixels):
        mask[index] = 90 < r < 220 and 80 < g < 210 and b > 195 and b - r > 25 and b - g > 35
    boxes = []
    for index in range(len(mask)):
        if not mask[index]:
            continue
        mask[index] = 0
        queue = [index]
        left = right = index % width
        top = bottom = index // width
        count = 0
        while queue:
            current = queue.pop()
            x, y = current % width, current // width
            left, right, top, bottom = min(left, x), max(right, x), min(top, y), max(bottom, y)
            count += 1
            for neighbor in (current - 1 if x else -1, current + 1 if x + 1 < width else -1,
                             current - width, current + width):
                if 0 <= neighbor < len(mask) and mask[neighbor]:
                    mask[neighbor] = 0
                    queue.append(neighbor)
        w, h = (right - left + 1) * factor, (bottom - top + 1) * factor
        if 45 <= w <= 500 and 10 <= h <= 100 and 2.5 <= w / h <= 8 and count >= 20:
            boxes.append((left * factor, top * factor, (right + 1) * factor, (bottom + 1) * factor))
    return boxes


def _match(image, box, template):
    left, top, right, bottom = box
    # 彩色连通区域可能在渐变右端中断；允许小幅度补边后比较整段文字。
    best = None
    inner = (10, 3, template.width - 10, template.height - 3)
    expected = template.convert('L').crop(inner).point(lambda value: 255 if value > 235 else 0)
    expanded = expected.filter(ImageFilter.MaxFilter(3))
    expected_count = sum(expected.histogram()[1:])
    for height in range(max(10, bottom - top - 3), bottom - top + 7, 2):
        scale = height / template.height
        width = round(template.width * scale)
        for dx in (-4, -1, 2):
            for dy in (-3, 0, 3):
                rect = (left + dx, top + dy, left + dx + width, top + dy + height)
                if min(rect[:2]) < 0 or rect[2] > image.width or rect[3] > image.height:
                    continue
                crop = image.crop(rect).resize(template.size)
                letters = crop.convert('L').crop(inner).point(lambda value: 255 if value > 235 else 0)
                letter_count = sum(letters.histogram()[1:])
                if not letter_count or not expected_count:
                    continue
                # 颜色/形状相似不够，双向比较白色字形，防止把“练一练”当作返回。
                covered_expected = sum(ImageChops.multiply(expected, letters.filter(ImageFilter.MaxFilter(3))).histogram()[1:])
                covered_letters = sum(ImageChops.multiply(letters, expanded).histogram()[1:])
                coverage = min(covered_expected / expected_count, covered_letters / letter_count)
                if coverage < 0.76:
                    continue
                error = sum(ImageStat.Stat(ImageChops.difference(crop, template)).mean) / 3
                error += (1 - coverage) * 15
                if best is None or error < best[0]:
                    best = (error, rect, scale)
    return best


def find_result_return(image):
    """同时核对两个按钮图案、比例、横向距离；只返回左侧“返回”按钮。"""
    image = image.convert('RGB')
    boxes = _purple_boxes(image)
    returns, practices = [], []
    for box in boxes:
        for name, matches in (('result-return.png', returns), ('result-practice.png', practices)):
            result = _match(image, box, _template(name))
            if result and result[0] < 18:
                matches.append(result)
    for error, rect, scale in sorted(returns):
        for other_error, other_rect, other_scale in practices:
            if (abs(scale - other_scale) < 0.16 * scale
                    and abs(rect[1] - other_rect[1]) < 8 * scale
                    and abs((other_rect[0] - rect[0]) - 370 * scale) < 30 * scale):
                return {'text': '返回作业考试', 'x': rect[0], 'y': rect[1],
                        'w': rect[2] - rect[0], 'h': rect[3] - rect[1],
                        'cx': (rect[0] + rect[2]) // 2, 'cy': (rect[1] + rect[3]) // 2,
                        'enabled': True, 'cls': 'VisualResultReturn',
                        'visual_score': round(1 - (error + other_error) / 510, 3)}
    return None
