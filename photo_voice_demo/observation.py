from collections import Counter
from math import hypot

from maix import image, nn


YOLO_MODEL = "/root/models/yolo11n.mud"
HAND_MODEL = "/root/models/hand_landmarks.mud"
LEARN_MODEL = "/root/models/mobilenet_v2_no_top.mud"
OBJECT_NAMES = {
    "person": "人", "bottle": "瓶子", "cup": "杯子", "wine glass": "高脚杯",
    "laptop": "笔记本电脑", "tv": "显示屏", "mouse": "鼠标", "keyboard": "键盘",
    "cell phone": "手机", "remote": "遥控器", "book": "书", "clock": "钟",
    "scissors": "剪刀", "backpack": "背包", "handbag": "手提包", "chair": "椅子",
    "potted plant": "盆栽", "bowl": "碗", "banana": "香蕉", "apple": "苹果",
    "fork": "叉子", "knife": "刀", "spoon": "勺子", "vase": "花瓶",
    "umbrella": "雨伞", "suitcase": "行李箱", "teddy bear": "玩偶", "toothbrush": "牙刷",
}


def jpeg_bytes(frame):
    jpg = frame.to_jpeg(90)
    data = jpg.to_bytes()
    if not data.startswith(b"\xff\xd8") or not data.endswith(b"\xff\xd9"):
        raise RuntimeError("拍摄图像未生成完整 JPEG")
    return data


def decode_photo(data):
    return image.from_bytes(640, 480, image.Format.FMT_JPEG, data).to_format(image.Format.FMT_RGB888)


class DeskObserver:
    def __init__(self):
        self.detector = nn.YOLO11(YOLO_MODEL, dual_buff=False)
        self.hands = nn.HandLandmarks(HAND_MODEL)
        self.baseline = None
        self.candidate = None
        self.stable_count = 0

    def observe(self, frame):
        if list(self.hands.detect(frame, conf_th=0.60)):
            self.candidate = None
            self.stable_count = 0
            return None
        current = [(self.detector.labels[obj.class_id], obj.x + obj.w / 2, obj.y + obj.h / 2)
                   for obj in self.detector.detect(frame, conf_th=0.50)
                   if self.detector.labels[obj.class_id] != "person"]
        return self.update(current)

    def update(self, current):
        if self.candidate is None or changes(self.candidate, current, distance=36):
            self.candidate, self.stable_count = current, 1
            return None
        self.stable_count += 1
        if self.stable_count < 3:
            return None
        if self.baseline is None:
            self.baseline = current
            return None
        changed = changes(self.baseline, current)
        if changed:
            self.baseline = current
            return changed
        return None


def changes(previous, current, distance=64):
    before = Counter(label for label, _, _ in previous)
    after = Counter(label for label, _, _ in current)
    result = {}
    for label in sorted(before.keys() | after.keys()):
        if after[label] > before[label]:
            result[label] = f"增加{after[label] - before[label]}件"
        elif before[label] > after[label]:
            result[label] = f"少了{before[label] - after[label]}件"
        else:
            old_positions = [(x, y) for name, x, y in previous if name == label]
            for name, x, y in current:
                if name != label:
                    continue
                nearest = min(old_positions, key=lambda position: hypot(x - position[0], y - position[1]))
                old_positions.remove(nearest)
                if hypot(x - nearest[0], y - nearest[1]) > distance:
                    result[label] = "位置变化"
    return result


def center_object(frame):
    size = min(frame.width(), frame.height()) // 2
    return frame.crop((frame.width() - size) // 2, (frame.height() - size) // 2, size, size)


class ObjectLearner:
    def __init__(self):
        self.model = None
        self.samples = ()
        self.names = []

    def match(self, db, frame):
        samples = tuple(tuple(row) for row in db.execute(
            "SELECT id,capture_id,name FROM object_samples ORDER BY id"))
        if not samples:
            return None
        if samples != self.samples:
            if self.model is None:
                self.model = nn.SelfLearnClassifier(LEARN_MODEL, dual_buff=False)
            self.model.clear()
            self.names.clear()
            for _, capture_id, name in samples:
                data = db.execute("SELECT jpeg FROM captures WHERE id=?", (capture_id,)).fetchone()[0]
                self.model.add_class(center_object(decode_photo(data)))
                self.names.append(name)
            self.samples = samples
        results = sorted(self.model.classify(center_object(frame)), key=lambda result: result[1])
        if not results:
            return None
        index, distance = results[0]
        name = self.names[index]
        other = next((value for index, value in results if self.names[index] != name), float("inf"))
        # MaixPy's model returns feature distances, with 0 for an exact match.
        if distance <= 32 and other - distance >= 5:
            return name
        return None
